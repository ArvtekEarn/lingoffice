"""Round trip on real open EU files and on the synthetic fixtures, through the whole pipeline with a fake backend that
answers like the real HTTP APIs (ROT13 instead of a translation, so the text can be checked exactly)."""
import os
import re
import shutil
import tempfile
import unittest

from helpers import (LAYOUT_TEXT, document, fake, ignorable_prefixes_declared, libreoffice_pdf, node_counts,
                     para_texts, sample_files, untouched_parts_equal)
from lingoffice import core, providers


def run(src, dst, provider='openai', **kw):
    os.environ.setdefault('LINGOFFICE_TEST_KEY', 'test')
    t = fake.FakeTransport(**{k: kw.pop(k) for k in ('break_rate', 'seed', 'fail_first', 'drop_keys') if k in kw})
    p = providers.make(provider, transport=t, key_env='LINGOFFICE_TEST_KEY', model='fake-model',
                       base_url='http://fake' if provider == 'openai-compatible' else None, sleep=lambda s: None)
    return core.translate_file(src, dst, 'fr', p, **kw), t


class RoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='lingoffice-test-')
        cls.files = sample_files()
        cls.out = {}
        cls.info = {}
        for f in cls.files:
            dst = os.path.join(cls.tmp, 'out-' + os.path.basename(f))
            cls.info[f], _ = run(f, dst)
            cls.out[f] = dst

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def parts(self, f):
        d = document.Document(f)
        try:
            return list(d.parts)
        finally:
            d.close()

    def test_has_all_kinds(self):
        kinds = {os.path.splitext(f)[1] for f in self.files}
        self.assertEqual(kinds, {'.docx', '.pptx', '.xlsx'})

    def test_formatting_nodes_unchanged(self):
        for f in self.files:
            with self.subTest(f=os.path.basename(f)):
                parts = self.parts(f)
                self.assertEqual(node_counts(f, parts), node_counts(self.out[f], parts))

    def test_other_parts_byte_identical(self):
        for f in self.files:
            with self.subTest(f=os.path.basename(f)):
                ok, why = untouched_parts_equal(f, self.out[f], self.parts(f))
                self.assertTrue(ok, why)

    def test_ignorable_namespaces_kept(self):
        for f in self.files:
            with self.subTest(f=os.path.basename(f)):
                ok, why = ignorable_prefixes_declared(self.out[f], self.parts(f))
                self.assertTrue(ok, why)

    def test_text_replaced_exactly(self):
        for f in self.files:
            with self.subTest(f=os.path.basename(f)):
                a, b = para_texts(f), para_texts(self.out[f])
                self.assertEqual(len(a), len(b))
                changed = 0
                for (n1, tr, t1), (n2, _tr2, t2) in zip(a, b):
                    self.assertEqual(n1, n2)
                    if tr:
                        self.assertEqual(fake.rot13(t2), t1)  # every character came back, in place
                        changed += t1 != t2
                    else:
                        self.assertEqual(t1, t2)
                self.assertGreater(changed, 0)
                info = self.info[f]
                self.assertEqual(info['fallback'], 0)
                self.assertEqual(info['untranslated'], 0)

    def test_libreoffice_opens(self):
        res = libreoffice_pdf(list(self.out.values()))
        if res is None:
            self.skipTest('LibreOffice not installed (set LINGOFFICE_SOFFICE)')
        for f, size in res.items():
            with self.subTest(f=os.path.basename(f)):
                self.assertGreater(size, 1000, 'LibreOffice could not convert the translated file')


class Structures(unittest.TestCase):
    """What exactly happens to each structure of the synthetic files."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='lingoffice-test-')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def translate(self, name, **kw):
        src = os.path.join(os.path.dirname(__file__), 'fixtures', name)
        dst = os.path.join(self.tmp, name)
        info, t = run(src, dst, **kw)
        return src, dst, info, t

    def xml(self, path, part):
        import zipfile
        with zipfile.ZipFile(path) as z:
            return z.read(part).decode('utf-8')

    def test_docx_structures(self):
        src, dst, info, _ = self.translate('synthetic.docx')
        doc = self.xml(dst, 'word/document.xml')
        self.assertIn(fake.rot13('important'), doc)
        self.assertIn(fake.rot13('visit our website'), doc)                     # hyperlink text translated...
        self.assertIn('r:id="rIdLink"', doc)                                      # ...link kept
        self.assertIn(fake.rot13('Text inside the box, '), doc)                   # text box
        self.assertEqual(doc.count(fake.rot13('with bold words')), 2)             # modern shape + VML fallback
        self.assertIn('PAGEREF link', doc)                                        # field code untouched
        self.assertIn('<w:t>1</w:t>', doc)                                        # field result untouched
        self.assertIn('>2024 – 2025: 12,5 %</w:t>', doc)                          # numbers not sent
        self.assertIn(fake.rot13('spellchecked text.'), doc)                      # split runs merged
        hdr = self.xml(dst, 'word/header1.xml')
        self.assertIn(fake.rot13('Confidential, page '), hdr)
        self.assertIn(' PAGE ', hdr)
        self.assertIn('w:instr=" NUMPAGES "', hdr)
        ftr = self.xml(dst, 'word/footer1.xml')
        self.assertIn('<w:tab />', ftr.replace('<w:tab/>', '<w:tab />'))
        fn = self.xml(dst, 'word/footnotes.xml')
        self.assertIn(fake.rot13('31 December'), fn)
        self.assertIn('<w:footnoteRef', fn)

    def test_docx_markers_only_when_needed(self):
        d = document.Document(os.path.join(os.path.dirname(__file__), 'fixtures', 'synthetic.docx'))
        by_text = {p.text(): p for _n, p in d.paragraphs() if p.translatable}
        d.close()
        self.assertFalse(by_text['This is important and this part is italic while the rest is spellchecked text.'].source
                         .startswith('This is important'))  # mixes formats: tagged
        p = by_text['Annual report of the association']
        self.assertEqual(p.source, 'Annual report of the association')  # one format: plain text
        p = by_text['First line of the address\nSecond line of the address']
        self.assertFalse(p.has_markers)
        p = by_text['Membership grew by twelve percent compared with the previous year.']
        self.assertEqual(p.source, 'Membership grew by twelve percent<x1/> compared with the previous year.')

    def test_pptx_structures(self):
        src, dst, info, _ = self.translate('synthetic.pptx')
        s1 = self.xml(dst, 'ppt/slides/slide1.xml')
        self.assertIn(fake.rot13('northern office'), s1)
        self.assertIn('<a:br', s1)
        self.assertIn('hlinkClick', s1)
        s2 = self.xml(dst, 'ppt/slides/slide2.xml')
        self.assertIn(fake.rot13('Personnel costs'), s2)                       # table cell
        self.assertIn('type="slidenum"', s2)
        notes = [n for n in self.parts_of(dst) if re.match(r'ppt/notesSlides/notesSlide\d+\.xml$', n)]
        self.assertEqual(len(notes), 2)
        self.assertIn(fake.rot13('Speaker notes'), self.xml(dst, 'ppt/notesSlides/notesSlide1.xml'))

    def parts_of(self, path):
        import zipfile
        with zipfile.ZipFile(path) as z:
            return z.namelist()

    def test_xlsx_structures(self):
        src, dst, info, _ = self.translate('synthetic.xlsx')
        s1 = self.xml(dst, 'xl/worksheets/sheet1.xml')
        self.assertIn(fake.rot13('Budget overview for the year'), s1)
        self.assertIn('SUM(B2:B3)', s1)
        self.assertIn('<v>12000</v>', s1)
        self.assertIn('<is><t>2024</t></is>', s1)  # no letters: not sent
        s2 = self.xml(dst, 'xl/worksheets/sheet2.xml')
        self.assertIn(fake.rot13('Inline string written by another tool'), s2)
        self.assertIn('<v>Total: 14100.5</v>', s2)  # cached formula result untouched
        self.assertIn('Budget!B4', s2)
        self.assertNotIn(fake.rot13('Budget'), self.xml(dst, 'xl/workbook.xml'))  # sheet names untouched

    def test_xlsx_shared_strings(self):
        src = os.path.join(os.path.dirname(__file__), 'fixtures', 'real', 'de.xlsx')
        dst = os.path.join(self.tmp, 'de.xlsx')
        info, _ = run(src, dst)
        self.assertGreater(info['translatable'], 300)
        self.assertEqual(info['fallback'], 0)
        self.assertNotEqual(self.xml(src, 'xl/sharedStrings.xml'), self.xml(dst, 'xl/sharedStrings.xml'))


if __name__ == '__main__':
    unittest.main()
