"""--check-layout: vision replies parsing, snippet -> box mapping, character budgets, the repair loop (fake renderer and
fake models), the 2-round cap, key handling, and one real LibreOffice render when soffice is installed."""
import contextlib
import glob
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

from helpers import FIX, ROOT, fake
from lingoffice import cli, core, layout, providers
from lingoffice.document import Document

DECK = os.path.join(ROOT, 'demo', 'deck.en.pptx')
SYN_DOCX = os.path.join(FIX, 'synthetic.docx')
KEY = 'sk-test-LAYOUT-KEY-MUST-NEVER-BE-WRITTEN-987'
PNG = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
       b'\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82')


class FakeRenderer:
    """One tiny PNG per slide (.pptx) or one page (.docx); no LibreOffice."""

    def __init__(self):
        self.renders = 0

    def render(self, path, workdir):
        self.renders += 1
        if path.endswith('.pptx'):
            with zipfile.ZipFile(path) as z:
                n = len(layout.slide_order(z))
        else:
            n = 1
        out = []
        for i in range(n):
            p = os.path.join(workdir, f'fake{self.renders}-{i + 1}.png')
            with open(p, 'wb') as f:
                f.write(PNG)
            out.append(p)
        return out


def reply(*issues):
    return json.dumps({'issues': [{'page': p, 'kind': k, 'text_snippet': s} for p, k, s in issues]})


def parts(path):
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='lingoffice-layout-')
        os.environ['LINGOFFICE_TEST_KEY'] = KEY

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def prov(self, transport, model='m'):
        return providers.make('nebius', transport=transport, key_env='LINGOFFICE_TEST_KEY', model=model,
                              sleep=lambda s: None)

    def translated(self, src, transport, name='out'):
        out = os.path.join(self.tmp, name + os.path.splitext(src)[1])
        core.translate_file(src, out, 'de', self.prov(transport), cache_path=os.path.join(self.tmp, 'c.json'))
        return out


class ParseIssues(unittest.TestCase):
    def test_fenced_chatter_list_and_kinds(self):
        got, ok = layout.parse_issues('Sure! Here you go:\n```json\n{"issues": [{"page": 9, "kind": "Overflow", '
                                      '"text_snippet": " Werden Sie Teil "}, {"kind": "weird", "text": "x y z"}]}\n```'
                                      '\nHope this helps.', 2)
        self.assertTrue(ok)
        self.assertEqual(got, [{'page': 2, 'kind': 'overflow', 'text_snippet': 'Werden Sie Teil'},
                               {'page': 2, 'kind': 'other', 'text_snippet': 'x y z'}])
        got, ok = layout.parse_issues('[{"kind": "cut", "text_snippet": "abc def"}]', 1)
        self.assertEqual((got[0]['kind'], ok), ('cut', True))

    def test_garbage_and_empty(self):
        for text in ('', 'I cannot see any image.', '{"issues": "none"}', '{"broken": [', None, '```json\n```'):
            self.assertEqual(layout.parse_issues(text, 1), ([], False), text)
        self.assertEqual(layout.parse_issues('{"issues": []}', 1), ([], True))
        got, ok = layout.parse_issues('{"issues": [1, "x", {"kind": "untranslated", "text_snippet": 42}]}', 3)
        self.assertEqual(got, [{'page': 3, 'kind': 'untranslated', 'text_snippet': '42'}])


class Mapping(Base):
    def test_snippet_to_box_on_its_slide(self):
        doc = Document(DECK)
        try:
            boxes = layout.boxes_of(doc)
            self.assertEqual(sorted({b.page for b in boxes}), [1, 2, 3, 4, 5])
            b = layout.locate({'page': 4, 'kind': 'overflow', 'text_snippet': 'join the saturday  VOLUNTEER'}, boxes)
            self.assertEqual((b.page, b.text()), (4, 'Join the Saturday volunteer team'))
            # small typos from the vision model still match
            b = layout.locate({'page': 2, 'kind': 'overflow', 'text_snippet': 'Volunter hour'}, boxes)
            self.assertEqual(b.text(), 'Volunteer hours')
            # wrong page number: found on another slide
            b = layout.locate({'page': 1, 'kind': 'overflow', 'text_snippet': 'Repair lessons for beginners'}, boxes)
            self.assertEqual(b.page, 3)
            self.assertIsNone(layout.locate({'page': 2, 'kind': 'overflow', 'text_snippet': 'zebra quantum xylophone'},
                                            boxes))
            self.assertIsNone(layout.locate({'page': 2, 'kind': 'overflow', 'text_snippet': ' '}, boxes))
        finally:
            doc.close()

    def test_docx_paragraphs_are_boxes(self):
        doc = Document(SYN_DOCX)
        try:
            boxes = layout.boxes_of(doc)
            b = layout.locate({'page': 1, 'kind': 'overflow', 'text_snippet': 'visit our website to read'}, boxes)
            self.assertIn('visit our website', b.text())
            self.assertIsNone(b.geom)
        finally:
            doc.close()

    def test_hidden_slides_skipped(self):
        src = os.path.join(self.tmp, 'h.pptx')
        with zipfile.ZipFile(DECK) as zi, zipfile.ZipFile(src, 'w') as zo:
            for it in zi.infolist():
                data = zi.read(it.filename)
                if it.filename == 'ppt/slides/slide2.xml':
                    data = data.replace(b'<p:sld ', b'<p:sld show="0" ', 1)
                zo.writestr(it, data)
        with zipfile.ZipFile(src) as z:
            order = layout.slide_order(z)
        self.assertEqual(len(order), 4)
        self.assertNotIn('ppt/slides/slide2.xml', order)


class Budget(Base):
    def test_char_budget_formula(self):
        # 300 pt wide, 40 pt high, 20 pt font: 300/(0.5*20)=30 chars a line, 40/(1.2*20)=1 line
        self.assertEqual(layout.char_budget((300, 40, 20)), 30)
        self.assertEqual(layout.char_budget((300, 100, 20)), 120)          # 4 lines
        self.assertEqual(layout.char_budget((300, 100, 20), n_paras=3), 90)  # two paragraph breaks = one line
        self.assertEqual(layout.char_budget((5, 5, 40)), 1)

    def test_geometry_from_pptx_xml(self):
        doc = Document(DECK)
        try:
            b = [x for x in layout.boxes_of(doc) if x.text() == 'Book a repair slot online'][0]
            w, h, font = b.geom
            # 5.5 x 0.8 inch box, default insets 0.1/0.05 inch, 24 pt
            self.assertAlmostEqual(w, 5.3 * 72, places=1)
            self.assertAlmostEqual(h, 0.7 * 72, places=1)
            self.assertEqual(font, 24)
            self.assertEqual(layout.char_budget(b.geom), 31)
        finally:
            doc.close()

    def test_geometry_insets_autofit_and_missing(self):
        import xml.etree.ElementTree as ET
        P, A = layout.P_NS, layout.A
        sp = ET.fromstring(
            f'<p:sp xmlns:p="{P}" xmlns:a="{A}"><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="1270000" cy="635000"/>'
            '</a:xfrm></p:spPr><p:txBody><a:bodyPr lIns="0" rIns="0" tIns="0" bIns="0"><a:normAutofit fontScale="50000"/>'
            '</a:bodyPr><a:p><a:r><a:rPr sz="2000"/><a:t>x</a:t></a:r><a:r><a:rPr sz="1000"/><a:t>y</a:t></a:r></a:p>'
            '</p:txBody></p:sp>')
        self.assertEqual(layout.pptx_geometry(sp), (100.0, 50.0, 10.0))
        sp = ET.fromstring(f'<p:sp xmlns:p="{P}" xmlns:a="{A}"><p:spPr/><p:txBody><a:bodyPr/><a:p/></p:txBody></p:sp>')
        self.assertIsNone(layout.pptx_geometry(sp))  # placeholder sized by its layout: ratio fallback

    def test_budget_fallback_and_shrink(self):
        class B:
            def __init__(self, n, geom=None):
                self.n, self.geom, self.paras = n, geom, []

            def plain_len(self):
                return self.n
        self.assertEqual(layout.budget_for(B(130), B(100)), (110, 'ratio'))            # source + 10 %
        self.assertEqual(layout.budget_for(B(100), B(100)), (85, 'ratio+shrink'))      # would allow more: shrink
        self.assertEqual(layout.budget_for(B(50, (300, 40, 20)), None), (30, 'geometry'))
        self.assertEqual(layout.budget_for(B(20, (300, 40, 20)), None), (17, 'geometry+shrink'))


class Loop(Base):
    def run_check(self, src, answers, rounds=2, translate=None, shorten=None):
        tr = fake.FakeLayoutTransport(answers, translate=translate, shorten=shorten)
        out = self.translated(src, tr)
        before = parts(out)
        r = FakeRenderer()
        tr.check = -1
        rep = layout.check_layout(src, out, 'de', self.prov(tr), self.prov(tr, layout.DEFAULT_VL_MODEL),
                                  rounds=rounds, renderer=r)
        return tr, r, rep, before, parts(out), out

    def test_overflow_on_one_slide_only_that_box_changes(self):
        target = fake.rot13('Join the Saturday volunteer team')

        def answers(check, page):
            return reply((4, 'overflow', target[:22])) if check == 0 and page == 4 else '{"issues": []}'
        tr, r, rep, before, after, out = self.run_check(DECK, answers)
        self.assertEqual((rep['before']['overflow'], rep['after']['total'], rep['rounds_run']), (1, 0, 1))
        self.assertEqual(r.renders, 3)  # original, translation, after round 1
        self.assertEqual(len(tr.vision_calls), 10)
        self.assertTrue(all(n == 2 for _c, _p, n in tr.vision_calls))  # original + translation images
        self.assertEqual(tr.text_calls.count('shorten'), 1)
        changed = [n for n in before if before[n] != after[n]]
        self.assertEqual(changed, ['ppt/slides/slide4.xml'])
        # inside the slide, only that box's text differs
        da, db = Document(out), None
        try:
            new_texts = [b.text() for b in layout.boxes_of(da) if b.page == 4]
        finally:
            da.close()
        old = os.path.join(self.tmp, 'old.pptx')
        with zipfile.ZipFile(old, 'w') as z:
            for n, d in before.items():
                z.writestr(n, d)
        db = Document(old)
        try:
            old_texts = [b.text() for b in layout.boxes_of(db) if b.page == 4]
        finally:
            db.close()
        diff = [(a, b) for a, b in zip(old_texts, new_texts) if a != b]
        self.assertEqual(len(diff), 1)
        self.assertEqual(diff[0][0], target)
        rw = rep['rewrites'][0]
        self.assertEqual((rw['budget'], rw['budget_from']), (31, 'geometry'))
        self.assertLessEqual(len(diff[0][1]), 31)
        self.assertEqual(rw['after'], diff[0][1])

    def test_untranslated_paragraph_docx(self):
        seen = set()
        left = 'Membership grew by twelve percent'

        def translate(v):
            if v.startswith(left) and v not in seen:
                seen.add(v)
                return v  # the model "forgets" this one
            return '[de] ' + v

        def answers(check, page):
            return reply((1, 'untranslated', 'membership grew by twelve')) if check == 0 else '{"issues": []}'
        tr, r, rep, before, after, out = self.run_check(SYN_DOCX, answers, translate=translate)
        self.assertEqual((rep['before']['untranslated'], rep['after']['total']), (1, 0))
        self.assertEqual(tr.text_calls.count('translate'), 2)  # the document, then the flagged paragraph
        self.assertEqual([n for n in before if before[n] != after[n]], ['word/document.xml'])
        doc = Document(out)
        try:
            texts = [p.text() for _n, p in doc.paragraphs() if p.translatable]
        finally:
            doc.close()
        self.assertTrue(any(t.startswith('[de] ' + left) for t in texts))
        self.assertFalse(any(t.startswith(left) for t in texts))
        self.assertIsNone(rep['rewrites'][0]['budget'])

    def test_garbage_reply_and_unmapped_snippet(self):
        def answers(check, page):
            if page == 2:
                return 'As an AI I cannot judge layouts. {{{{'
            if page == 3 and check == 0:
                return reply((3, 'overflow', 'nothing like this is on the slide at all'))
            return ''
        tr, r, rep, before, after, out = self.run_check(DECK, answers)
        self.assertEqual(rep['unreadable_replies'], 4)  # pages 1, 2, 4, 5 of the first check
        self.assertEqual(len(rep['unmapped']), 1)
        self.assertEqual(rep['rounds_run'], 0)
        self.assertEqual(before, after)

    def test_no_issues_file_untouched(self):
        tr, r, rep, before, after, out = self.run_check(DECK, lambda c, p: '{"issues": []}')
        self.assertEqual((rep['before']['total'], rep['after']['total'], rep['rounds_run']), (0, 0, 0))
        self.assertEqual(r.renders, 2)
        self.assertEqual(before, after)
        self.assertEqual(tr.text_calls.count('shorten'), 0)

    def test_two_round_cap(self):
        target = fake.rot13('Every repair was done by members teaching members.')

        def answers(check, page):  # the model keeps complaining, whatever we do
            return reply((2, 'overflow', target[:20])) if page == 2 else '{"issues": []}'
        tr, r, rep, before, after, out = self.run_check(DECK, answers, shorten=lambda v, n: v[:-3])
        self.assertEqual(rep['rounds_run'], 2)
        self.assertEqual(len(rep['checks']), 3)
        self.assertEqual(r.renders, 4)
        self.assertEqual(len(tr.vision_calls), 15)
        self.assertEqual(tr.text_calls.count('shorten'), 2)
        self.assertEqual(rep['after']['overflow'], 1)
        tr2, r2, rep2, *_ = self.run_check(DECK, answers, rounds=7)  # clamped
        self.assertEqual(rep2['rounds_run'], 2)
        tr3, r3, rep3, b3, a3, _ = self.run_check(DECK, answers, rounds=0)  # report only
        self.assertEqual((rep3['rounds_run'], r3.renders), (0, 2))
        self.assertEqual(b3, a3)

    def test_longer_answer_is_not_applied(self):
        target = fake.rot13('Book a repair slot online')
        answers = lambda c, p: reply((4, 'overflow', target)) if c == 0 and p == 4 else '{"issues": []}'  # noqa
        tr, r, rep, before, after, out = self.run_check(DECK, answers, shorten=lambda v, n: v + ' und mehr')
        self.assertEqual(before, after)
        self.assertEqual(rep['rewrites'][0]['paragraphs_changed'], 0)


class Cli(Base):
    def cli(self, argv, transport, renderer=None):
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            rc = cli.main(argv, transport=transport, renderer=renderer or FakeRenderer())
        return rc, so.getvalue(), se.getvalue()

    def test_full_cli_request_shape_and_key_never_written(self):
        target = fake.rot13('Volunteer hours')
        answers = lambda c, p: reply((2, 'overflow', target)) if c == 0 and p == 2 else '{"issues": []}'  # noqa
        tr = fake.FakeLayoutTransport(answers)
        out = os.path.join(self.tmp, 'deck.de.pptx')
        rep_path = os.path.join(self.tmp, 'layout.json')
        imgs = os.path.join(self.tmp, 'imgs')
        rc, so, se = self.cli([DECK, '--to', 'de', '--provider', 'nebius', '--key-env', 'LINGOFFICE_TEST_KEY',
                               '--out', out, '--check-layout', '--layout-report', rep_path, '--layout-images', imgs,
                               '--report', os.path.join(self.tmp, 'run.json')], tr)
        self.assertEqual(rc, 0, se)
        self.assertIn('layout: 1 issue(s) before (1 overflow', so)
        self.assertIn('0 after 1 repair round(s); 1 box(es) rewritten', so)
        with open(rep_path, encoding='utf-8') as f:
            rep = json.load(f)
        self.assertEqual(rep['vision_model'], 'nvidia/Nemotron-3.5-Super-VL')
        self.assertEqual(len(glob.glob(os.path.join(imgs, '*.png'))), 15)  # original, before, after x 5 slides
        vision = [(u, h, b) for u, h, b in tr.calls if b and isinstance(b['messages'][1]['content'], list)]
        u, h, b = vision[0]
        self.assertEqual(u, 'https://api.tokenfactory.nebius.com/v1/chat/completions')
        self.assertEqual(b['model'], 'nvidia/Nemotron-3.5-Super-VL')
        self.assertEqual(h['Authorization'], 'Bearer ' + KEY)
        content = b['messages'][1]['content']
        self.assertEqual([c['type'] for c in content], ['text', 'image_url', 'image_url'])
        self.assertTrue(content[1]['image_url']['url'].startswith('data:image/png;base64,iVBORw0KGgo'))
        self.assertIn('JSON', b['messages'][0]['content'])
        # the key: only ever in the Authorization header
        blobs = [so, se, json.dumps([[u, b] for u, _h, b in tr.calls])]
        for f in glob.glob(os.path.join(self.tmp, '**', '*'), recursive=True):
            if os.path.isfile(f):
                with open(f, 'rb') as fh:
                    blobs.append(fh.read().decode('latin-1'))
        with zipfile.ZipFile(out) as z:
            blobs += [z.read(n).decode('latin-1') for n in z.namelist()]
        for blob in blobs:
            self.assertNotIn(KEY, blob)
            self.assertNotIn(KEY[8:24], blob)

    def test_layout_model_override_and_flag_checks(self):
        tr = fake.FakeLayoutTransport(lambda c, p: '{"issues": []}')
        out = os.path.join(self.tmp, 'o.pptx')
        rc, so, se = self.cli([DECK, '--to', 'fr', '--provider', 'nebius', '--key-env', 'LINGOFFICE_TEST_KEY',
                               '--out', out, '--check-layout', '--layout-model', 'some/Other-VL'], tr)
        self.assertEqual(rc, 0, se)
        self.assertEqual({b['model'] for _u, _h, b in tr.calls if isinstance(b['messages'][1]['content'], list)},
                         {'some/Other-VL'})
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main([DECK, '--to', 'fr', '--layout-report', 'x.json'], transport=tr)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main([DECK, '--to', 'fr', '--check-layout', '--layout-rounds', '3'], transport=tr)
        rc, so, se = self.cli([os.path.join(FIX, 'synthetic.xlsx'), '--to', 'fr', '--key-env', 'LINGOFFICE_TEST_KEY',
                               '--check-layout'], tr)
        self.assertEqual(rc, 2)
        self.assertIn('.pptx and .docx', se)
        rc, so, se = self.cli([DECK, '--to', 'fr', '--provider', 'anthropic', '--key-env', 'LINGOFFICE_TEST_KEY',
                               '--check-layout'], tr)
        self.assertEqual(rc, 2)
        self.assertIn('OpenAI format', se)

    def test_missing_libreoffice_fails_before_translating(self):
        old = os.environ.get('PATH', '')
        os.environ['PATH'] = self.tmp
        os.environ.pop('LINGOFFICE_SOFFICE', None)
        out = os.path.join(self.tmp, 'o.pptx')
        try:
            so, se = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
                if layout.find_soffice():
                    self.skipTest('LibreOffice found outside PATH (macOS/Windows default folder)')
                rc = cli.main([DECK, '--to', 'de', '--provider', 'nebius', '--key-env', 'LINGOFFICE_TEST_KEY',
                               '--out', out, '--check-layout'], transport=fake.FakeLayoutTransport(lambda c, p: ''))
        finally:
            os.environ['PATH'] = old
        self.assertEqual(rc, 2)
        self.assertIn('LibreOffice', se.getvalue())
        self.assertFalse(os.path.exists(out))


@unittest.skipUnless(layout.find_soffice() and layout.find_rasterizer(), 'LibreOffice and pdftoppm/PyMuPDF not installed')
class RealRender(Base):
    """Runs where LibreOffice is installed (CI on Python 3.14): real PDF render and PNGs, scripted models."""

    def test_render_and_full_loop(self):
        sys.path.insert(0, os.path.join(ROOT, 'demo'))
        try:
            import run_demo
        finally:
            sys.path.pop(0)
        run_demo.seen.clear()
        r = layout.Renderer(dpi=40)
        pngs = r.render(DECK, self.tmp)
        self.assertEqual(len(pngs), 5)
        for p in pngs:
            with open(p, 'rb') as f:
                self.assertEqual(f.read(8), b'\x89PNG\r\n\x1a\n')
        tr = fake.FakeLayoutTransport(run_demo.answers, shorten=run_demo.shorten, translate=run_demo.translate)
        out = self.translated(DECK, tr, 'deck.de')
        tr.check = -1
        rep = layout.check_layout(DECK, out, 'de', self.prov(tr), self.prov(tr, layout.DEFAULT_VL_MODEL),
                                  renderer=layout.Renderer(dpi=40))
        self.assertEqual(rep['pages'], {'original': 5, 'translation': 5})
        self.assertEqual((rep['before']['total'], rep['before']['untranslated'], rep['after']['total']), (6, 1, 0))
        self.assertEqual(sum(1 for x in rep['rewrites'] if x['paragraphs_changed']), 6)
        doc = Document(out)
        try:
            texts = {b.text() for b in layout.boxes_of(doc)}
        finally:
            doc.close()
        self.assertIn('Reparaturtermin online buchen', texts)
        self.assertIn('Neue Mitglieder', texts)
        self.assertNotIn('New members', texts)


if __name__ == '__main__':
    unittest.main()
