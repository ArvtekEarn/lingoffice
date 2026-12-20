"""tools/bench_nebius.py: metrics, table writer and a full offline run with the fake backend (no key, no network)."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

from helpers import FIX, ROOT

sys.path.insert(0, os.path.join(ROOT, 'tools'))
import bench_nebius as bench  # noqa: E402

KEY = 'nb-SECRET-test-key-123456'


def read(path, mode='r'):
    with open(path, mode, **({} if 'b' in mode else {'encoding': 'utf-8'})) as f:
        return f.read()


class LangId(unittest.TestCase):
    def test_detects_five_languages(self):
        cases = {
            'en': 'The results of the survey are available on the website and they will be updated every year.',
            'de': 'Die Ergebnisse der Umfrage sind auf der Website verfügbar und werden jedes Jahr aktualisiert, '
                  'wie es im Bericht steht.',
            'fr': 'Les résultats de l\'enquête sont disponibles sur le site et ils sont mis à jour chaque année '
                  'pour les usagers.',
            'it': 'I risultati della indagine sono disponibili sul sito e sono aggiornati ogni anno per gli utenti '
                  'della regione.',
            'nl': 'De resultaten van het onderzoek zijn beschikbaar op de website en worden elk jaar bijgewerkt door '
                  'het team.',
        }
        for lang, text in cases.items():
            with self.subTest(lang=lang):
                self.assertEqual(bench.detect_lang(text), lang)

    def test_short_or_unclear_is_none(self):
        self.assertIsNone(bench.detect_lang('Tabelle 3'))
        self.assertIsNone(bench.detect_lang('Nebius Token Factory API Qwen DeepSeek GLM'))

    def test_still_source(self):
        fr = 'Les données sont publiées chaque mois par le service de la statistique.'
        en = 'The data are published every month by the statistics department of the city.'
        self.assertTrue(bench.still_source(fr, fr, 'fr', 'en'))                 # unchanged
        self.assertTrue(bench.still_source(fr, fr.replace('mois', 'année'), 'fr', 'en'))  # still French
        self.assertFalse(bench.still_source(fr, en, 'fr', 'en'))                # translated
        self.assertFalse(bench.still_source(en, en, 'nl', 'en'))                # source already in target language
        self.assertFalse(bench.still_source('Annexe 2', 'Annexe 2', 'fr', 'en'))  # too short to judge


class Structure(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='lingoffice-bench-')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_identical_is_zero_and_extra_node_counts(self):
        src = os.path.join(FIX, 'synthetic.docx')
        parts, _ = bench.paragraphs(src)
        self.assertEqual(bench.structure_changed(src, src, parts), 0)
        dst = os.path.join(self.tmp, 'changed.docx')
        with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst, 'w') as b:
            for n in a.namelist():
                data = a.read(n)
                if n == 'word/document.xml':  # one extra <w:b/> and two extra text nodes (text nodes are ignored)
                    data = data.replace(b'<w:body>', b'<w:body><w:p><w:r><w:rPr><w:b/></w:rPr><w:t>x</w:t>'
                                                     b'<w:t>y</w:t></w:r></w:p>', 1)
                b.writestr(n, data)
        self.assertEqual(bench.structure_changed(src, dst, parts), 4)  # p, r, rPr, b


class Cost(unittest.TestCase):
    def test_prices_file(self):
        p = os.path.join(tempfile.mkdtemp(), 'prices.json')
        with open(p, 'w') as f:
            json.dump({'models': {'a': {'input_per_1m': 0.1, 'output_per_1m': 0.3},
                                  'b': {'input_per_1m': None, 'output_per_1m': 0.3}, 'c': {}}}, f)
        self.assertEqual(bench.load_prices(p), {'a': (0.1, 0.3)})
        self.assertEqual(bench.load_prices('/nonexistent.json'), {})

    def test_shipped_prices_are_empty(self):
        self.assertEqual(bench.load_prices(os.path.join(ROOT, 'tools', 'nebius_prices.json')), {})

    def test_cost_per_page(self):
        # 1M tokens in at $1 + 1M out at $2 = $3, over 3,000 characters = 2 pages -> $1.50 a page
        self.assertAlmostEqual(bench.cost_per_page(1_000_000, 1_000_000, 3000, (1.0, 2.0)), 1.5)
        self.assertIsNone(bench.cost_per_page(10, 10, 3000, None))
        self.assertIsNone(bench.cost_per_page(10, 10, 0, (1.0, 2.0)))

    def test_pairs(self):
        self.assertEqual(bench.parse_pairs('EN-de, fr-en'), [('en', 'de'), ('fr', 'en')])
        for bad in ('en', 'en-en', 'xx-en', 'en_de'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bench.parse_pairs(bad)


def row(model='m/a', pair='fr-en', **kw):
    r = {'date': '2026-12-20T08:00:00+00:00', 'mode': 'real', 'model': model, 'pair': pair, 'file': 'fr.docx',
         'translatable': 10, 'chars': 3000, 'requests': 2, 'tokens_in': 1000, 'tokens_out': 1200, 'ok': 8,
         'reordered': 1, 'fallback': 1, 'untranslated': 0, 'looks_untranslated': 1, 'structure_nodes_changed': 0,
         'wall_seconds': 4.0, 'formatting_kept_pct': 90.0, 'usd_per_page': 0.001}
    r.update(kw)
    return r


class Table(unittest.TestCase):
    def test_aggregate(self):
        s = bench.aggregate([row(), row(ok=5, reordered=0, fallback=3, untranslated=2, usd_per_page=0.003)])
        self.assertEqual((s['translatable'], s['kept'], s['untranslated'], s['looks_untranslated']), (20, 14, 2, 2))
        self.assertEqual(s['kept_str'], '77.8 %')         # 14 kept of 18 translated
        self.assertAlmostEqual(s['usd_per_page'], 0.002)   # same page count each -> mean
        self.assertIsNone(bench.aggregate([row(), row(usd_per_page=None)])['usd_per_page'])

    def test_markdown(self):
        rows = [row(), row(model='m/b', pair='en-de', usd_per_page=None),
                {'date': '2026-12-20T08:00:00+00:00', 'mode': 'real', 'model': 'm/b', 'pair': 'it-en',
                 'file': 'it.docx', 'error': 'nebius: HTTP 404 | model not found', 'wall_seconds': 1.0}]
        path = os.path.join(tempfile.mkdtemp(), 'B.md')
        text = bench.write_table(rows, path)
        self.assertEqual(read(path), text)
        self.assertIn('## By model', text)
        self.assertIn('| `m/a` | 1 | 10 | 90.0 % | 0 + 1 | 0 | 1,000 / 1,200 | 2 | 4.0 | $0.0010 |', text)
        self.assertIn('| `m/b` | EN→DE | 1 | 10 |', text)
        self.assertIn('2 (1 failed)', text)
        self.assertIn('failed: nebius: HTTP 404 / model not found', text)  # pipe escaped, table intact
        self.assertIn('n/a', text)
        self.assertNotIn('Sample only', text)
        for line in text.splitlines():
            if line.startswith('| `m/'):
                self.assertEqual(line.count('|') - 1, len(line.split('|')) - 2)
        self.assertIn('Sample only', bench.write_table([row(mode='fake')]))


class BenchCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='lingoffice-bench-')
        os.environ['NEBIUS_API_KEY'] = KEY

    def tearDown(self):
        os.environ.pop('NEBIUS_API_KEY', None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_bench(self, *argv, transport=None):
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = bench.main(list(argv) + ['--outdir', self.tmp], transport=transport)
        return rc, out.getvalue(), err.getvalue()


class FullRun(BenchCase):
    def test_fake_run_writes_jsonl_table_and_files(self):
        rc, out, err = self.run_bench('--fake', '--pairs', 'en-de,fr-en,it-en', '--limit', '1')
        self.assertEqual(rc, 0, err)
        rows = bench.read_jsonl(os.path.join(self.tmp, 'runs.jsonl'))
        self.assertEqual(len(rows), len(bench.DEFAULT_MODELS) * 3)
        for r in rows:
            self.assertNotIn('error', r)
            self.assertEqual(r['structure_nodes_changed'], 0)
            self.assertEqual(r['looks_untranslated'], 0)
            self.assertGreater(r['tokens_in'], 0)
            self.assertIsNone(r['usd_per_page'])
            self.assertTrue(os.path.exists(os.path.join(self.tmp, r['output'])))
        table = read(os.path.join(self.tmp, 'BENCHMARK.md'))
        self.assertIn('Sample only', table)
        for m in bench.DEFAULT_MODELS:
            self.assertIn(f'`{m}`', table)
        # rebuilding the table from the JSONL gives the same text
        rc, out, _ = self.run_bench('--table-only', os.path.join(self.tmp, 'runs.jsonl'),
                                    '--table', os.path.join(self.tmp, 'again.md'))
        self.assertEqual(read(os.path.join(self.tmp, 'again.md')), table)

    def test_missing_models_skipped_and_key_never_written(self):
        t = bench.BenchFake(['m/served'])
        rc, out, err = self.run_bench('--models', 'm/served,m/gone', '--pairs', 'fr-en', transport=t)
        self.assertEqual(rc, 0, err)
        self.assertIn('skipping m/gone', err)
        rows = bench.read_jsonl(os.path.join(self.tmp, 'runs.jsonl'))
        self.assertEqual({r['model'] for r in rows}, {'m/served'})
        self.assertEqual(rows[0]['mode'], 'real')
        # the real key went in the Authorization header of every call (GET /models first) ...
        self.assertEqual(t.calls[0][2], None)
        self.assertTrue(all(c[1].get('Authorization') == 'Bearer ' + KEY for c in t.calls))
        # ... and appears in no output, log or file
        self.assertNotIn(KEY, out + err)
        for dirpath, _d, names in os.walk(self.tmp):
            for n in names:
                p = os.path.join(dirpath, n)
                data = read(p, 'rb')
                if n.endswith(('.docx', '.pptx', '.xlsx')):
                    with zipfile.ZipFile(p) as z:
                        data = b''.join(z.read(x) for x in z.namelist())
                self.assertNotIn(KEY.encode(), data, p)

    def test_list_models_and_nothing_served(self):
        t = bench.BenchFake(['b/x', 'a/y'])
        rc, out, _ = self.run_bench('--list-models', transport=t)
        self.assertEqual((rc, out.split()), (0, ['a/y', 'b/x']))
        rc, _, err = self.run_bench('--models', 'c/z', transport=t)
        self.assertEqual(rc, 2)
        self.assertIn('none of the requested models', err)

    def test_missing_key_is_clear(self):
        os.environ.pop('NEBIUS_API_KEY', None)
        rc, _, err = self.run_bench('--models', 'a', transport=bench.BenchFake(['a']))
        self.assertEqual(rc, 2)
        self.assertIn('NEBIUS_API_KEY', err)

    def test_provider_error_recorded_as_failed_run(self):
        class Broken(bench.BenchFake):
            def __call__(self, url, headers, body):
                if body is not None:
                    raise bench.providers.ProviderError('HTTP 404: model not found')
                return super().__call__(url, headers, body)
        rc, out, err = self.run_bench('--models', 'a', '--pairs', 'fr-en', transport=Broken(['a']))
        self.assertEqual(rc, 1)
        rows = bench.read_jsonl(os.path.join(self.tmp, 'runs.jsonl'))
        self.assertIn('model not found', rows[0]['error'])
        self.assertIn('1 failed', read(os.path.join(self.tmp, 'BENCHMARK.md')))


class LayoutMetric(BenchCase):
    """--check-layout in the benchmark: offline, placeholder pages when LibreOffice is missing (forced here)."""

    def run_layout(self, *argv, transport=None):
        orig = bench.make_renderer
        bench.make_renderer = lambda a: (bench.PlaceholderRenderer(), 'placeholder')
        try:
            return self.run_bench(*argv, transport=transport)
        finally:
            bench.make_renderer = orig

    def test_fake_check_layout_counts_before_after(self):
        rc, out, err = self.run_layout('--fake', '--check-layout', '--models', 'a/m', '--pairs', 'en-de',
                                       '--limit', '4')
        self.assertEqual(rc, 0, err)
        rows = {r['file']: r for r in bench.read_jsonl(os.path.join(self.tmp, 'runs.jsonl'))}
        self.assertEqual(rows['synthetic.xlsx']['layout_skipped'], 'no fixed pages (Excel)')
        for name in ('synthetic.docx', 'synthetic.pptx'):
            r = rows[name]
            self.assertGreater(r['layout_before']['overflow'], 0, name)
            self.assertEqual(r['layout_after']['total'], 0, name)
            self.assertGreater(r['layout_boxes_rewritten'], 0, name)
            self.assertEqual(r['layout_render'], 'placeholder')
            self.assertTrue(os.path.exists(os.path.join(self.tmp, r['output']) + '.layout.json'))
        table = read(os.path.join(self.tmp, 'BENCHMARK.md'))
        self.assertIn('## Layout check', table)
        self.assertIn('placeholder pages', table)
        self.assertIn('layout 1 → 0', table)

    def test_without_flag_no_layout_fields(self):
        rc, _, err = self.run_bench('--fake', '--models', 'a/m', '--pairs', 'fr-en')
        self.assertEqual(rc, 0, err)
        r = bench.read_jsonl(os.path.join(self.tmp, 'runs.jsonl'))[0]
        self.assertFalse([k for k in r if k.startswith('layout')])
        self.assertNotIn('## Layout check', read(os.path.join(self.tmp, 'BENCHMARK.md')))

    def test_vision_model_not_served(self):
        rc, _, err = self.run_layout('--check-layout', '--models', 'a', '--pairs', 'fr-en',
                                     transport=bench.BenchFake(['a']))
        self.assertEqual(rc, 2)
        self.assertIn('vision model', err)

    def test_real_mode_key_not_written_by_layout_check(self):
        t = bench.BenchFake(['a', 'v/vl'])
        rc, out, err = self.run_layout('--check-layout', '--layout-model', 'v/vl', '--models', 'a',
                                       '--pairs', 'en-de', '--limit', '3', transport=t)
        self.assertEqual(rc, 0, err)
        self.assertGreater(t.vision_calls, 0)
        self.assertTrue(all(c[1].get('Authorization') == 'Bearer ' + KEY for c in t.calls))
        for dirpath, _d, names in os.walk(self.tmp):
            for n in names:
                p = os.path.join(dirpath, n)
                data = read(p, 'rb')
                if n.endswith(('.docx', '.pptx', '.xlsx')):
                    with zipfile.ZipFile(p) as z:
                        data = b''.join(z.read(x) for x in z.namelist())
                self.assertNotIn(KEY.encode(), data, p)

    def test_layout_failure_is_recorded_not_fatal(self):
        class BadVision(bench.BenchFake):
            def _vision(self, user):
                raise bench.providers.ProviderError('HTTP 400: model does not accept images')
        rc, _, err = self.run_layout('--check-layout', '--layout-model', 'v', '--models', 'a', '--pairs', 'en-de',
                                     '--limit', '2', transport=BadVision(['a', 'v']))
        self.assertEqual(rc, 0, err)
        rows = bench.read_jsonl(os.path.join(self.tmp, 'runs.jsonl'))
        self.assertTrue(any('does not accept images' in r.get('layout_error', '') for r in rows))
        self.assertIn('layout check failed', read(os.path.join(self.tmp, 'BENCHMARK.md')))


class RealRunWorkflow(unittest.TestCase):
    """.github/workflows/nebius-real-run.yml: starts by hand or by a nebius-run/** push, nothing else."""

    def test_triggers_and_safety_steps(self):
        y = read(os.path.join(ROOT, '.github', 'workflows', 'nebius-real-run.yml'))
        on = y.split('\non:\n', 1)[1].split('\npermissions:', 1)[0]
        self.assertIn('workflow_dispatch:', on)
        self.assertIn("push:\n    branches: ['nebius-run/**']", on)
        self.assertNotIn('pull_request', on)
        self.assertIn('run.json', y)
        self.assertIn('The repository secret NEBIUS_API_KEY is not set', y)
        self.assertIn('id: leak', y)
        self.assertEqual(y.count("steps.leak.outcome == 'success'"), 2)  # upload and commit-back both gated
        self.assertNotIn('${{ inputs.', y.split('run: |', 1)[1].split('env:', 1)[0])


if __name__ == '__main__':
    unittest.main()
