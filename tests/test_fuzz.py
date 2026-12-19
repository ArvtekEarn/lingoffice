"""Marker-break fuzz: damage the model's markers the way small models do and check nothing is lost or corrupted."""
import os
import random
import re
import shutil
import tempfile
import unittest

from helpers import LAYOUT_TEXT, document, fake, libreoffice_pdf, node_counts, para_texts, sample_files
from test_roundtrip import run
from lingoffice import model

MARKUP = re.compile(r'</?g\d+>|<x\d+\s*/>|<br\s*/?>')


class ParaFuzz(unittest.TestCase):
    def test_apply_never_breaks(self):
        rng = random.Random(7)
        n = applied = fell_back = 0
        for f in sample_files():
            d = document.Document(f)
            paras = [p for _n, p in d.paragraphs() if p.has_markers]
            for p in paras:
                for _ in range(30):
                    out = fake.damage(fake.fake_translate(p.source), rng)
                    ok = p.check(out)
                    status = p.apply(out)
                    n += 1
                    applied += status != 'fallback'
                    fell_back += status == 'fallback'
                    self.assertEqual(ok, status != 'fallback')
                    texts = [s.new for g in p.groups for s in g.slots]
                    self.assertTrue(all(t is not None for t in texts))
                    joined = ''.join(texts)
                    self.assertIsNone(MARKUP.search(joined), (p.source, out, joined))
                    plain = MARKUP.sub('', out).replace(' ', '')
                    self.assertEqual(sorted(joined.replace(' ', '')), sorted(plain)) if status != 'fallback' else None
                    if status == 'fallback':
                        # all words survive in the first group
                        flat = MARKUP.sub(lambda m: ' ' if m.group(0).startswith('<br') else '', out)
                        self.assertEqual(joined.split(), flat.split())
            d.close()
        self.assertGreater(n, 500)
        self.assertGreater(fell_back, 0)
        self.assertGreater(applied, 0)

    def test_reorder_moves_runs(self):
        import xml.etree.ElementTree as ET
        W = model.W
        xml = (f'<w:p xmlns:w="{W}"><w:r><w:t xml:space="preserve">the </w:t></w:r>'
               f'<w:r><w:rPr><w:b/></w:rPr><w:t>red</w:t></w:r><w:r><w:t xml:space="preserve"> car</w:t></w:r></w:p>')
        root = ET.fromstring(xml)
        paras = model.extract(root, model.Word())
        p = paras[0]
        self.assertEqual(p.source, '<g1>the </g1><g2>red</g2><g3> car</g3>')
        self.assertEqual(p.apply('<g1>la voiture </g1><g2>rouge</g2><g3></g3>'), 'ok')
        model.commit(paras)
        p2 = model.extract(root, model.Word())[0]
        self.assertEqual(p2.text(), 'la voiture rouge')
        # now a real reorder
        root = ET.fromstring(xml)
        paras = model.extract(root, model.Word())
        self.assertEqual(paras[0].apply('<g1>la </g1><g3>voiture </g3><g2>rouge</g2>'), 'reordered')
        model.commit(paras)
        runs = root.findall(f'{{{W}}}r')
        self.assertEqual([''.join(t.text or '' for t in r.iter(f'{{{W}}}t')) for r in runs], ['la ', 'voiture ', 'rouge'])
        self.assertIsNotNone(runs[2].find(f'{{{W}}}rPr/{{{W}}}b'))  # bold moved with its word

    def test_adjacent_atoms_are_one_marker(self):
        d = document.Document(os.path.join(os.path.dirname(__file__), 'fixtures', 'synthetic.docx'))
        src = {p.text(): p.source for n, p in d.paragraphs() if n == 'word/header1.xml'}
        d.close()
        # PAGE field = 5 elements (begin, code, separate, result, end): one marker; NUMPAGES at the end: none
        self.assertEqual(list(src.values()), ['Confidential, page <x1/> of '])

    def test_spaces_at_tag_edges_restored(self):
        import xml.etree.ElementTree as ET
        W = model.W
        root = ET.fromstring(f'<w:p xmlns:w="{W}"><w:r><w:t xml:space="preserve">This is </w:t></w:r>'
                             f'<w:r><w:rPr><w:b/></w:rPr><w:t>important</w:t></w:r>'
                             f'<w:r><w:t xml:space="preserve"> and true.</w:t></w:r></w:p>')
        paras = model.extract(root, model.Word())
        # what qwen2.5:1.5b answered on 19 Dec: spaces dropped at the tag edges
        self.assertEqual(paras[0].apply('<g1>Ceci est</g1><g2>important</g2><g3>et vrai.</g3>'), 'ok')
        model.commit(paras)
        self.assertEqual(model.extract(root, model.Word())[0].text(), 'Ceci est important et vrai.')
        root2 = ET.fromstring(ET.tostring(root))
        p = model.extract(root2, model.Word())[0]
        p.apply('<g1>这是</g1><g2>重要</g2><g3>的。</g3>', keep_spaces=False)
        self.assertEqual(''.join(s.new for g in p.groups for s in g.slots), '这是重要的。')

    def test_unsafe_source_with_markup_like_text(self):
        import xml.etree.ElementTree as ET
        W = model.W
        root = ET.fromstring(f'<w:p xmlns:w="{W}"><w:r><w:t>Use the &lt;g1&gt; tag</w:t></w:r>'
                             f'<w:r><w:rPr><w:b/></w:rPr><w:t> here</w:t></w:r></w:p>')
        p = model.extract(root, model.Word())[0]
        self.assertTrue(p.unsafe)
        self.assertFalse(p.has_markers)
        self.assertEqual(p.apply('Utilisez la balise <g1> ici'), 'ok')
        self.assertEqual(p.groups[0].slots[0].new, 'Utilisez la balise <g1> ici')


class FileFuzz(unittest.TestCase):
    """Whole files with a backend that breaks markers on 60 % of answers, retries included."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='lingoffice-fuzz-')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_files_survive_broken_markers(self):
        outs = []
        total_fb = total_marker = 0
        for f in sample_files():
            d = document.Document(f)
            parts = list(d.parts)
            d.close()
            dst = os.path.join(self.tmp, 'fz-' + os.path.basename(f))
            info, _ = run(f, dst, break_rate=0.6, seed=3)
            outs.append(dst)
            total_fb += info['marker_fallbacks']
            total_marker += info['marker_paragraphs']
            with self.subTest(f=os.path.basename(f)):
                self.assertEqual(info['untranslated'], 0)
                self.assertEqual(node_counts(f, parts, LAYOUT_TEXT), node_counts(dst, parts, LAYOUT_TEXT))
                for (_n, tr, t1), (_n2, _t, t2) in zip(para_texts(f), para_texts(dst)):
                    self.assertIsNone(MARKUP.search(t2) if not MARKUP.search(t1) else None)
                    if tr:
                        self.assertTrue(t2.strip(), t1)
        self.assertGreater(total_marker, 0)
        res = libreoffice_pdf(outs)
        if res is not None:
            for f, size in res.items():
                self.assertGreater(size, 1000, f)


if __name__ == '__main__':
    unittest.main()
