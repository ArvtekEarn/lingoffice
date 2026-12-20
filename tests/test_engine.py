"""Batching, retries, resume, glossary, providers' request shapes, key handling, CLI."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from helpers import FIX, fake
from lingoffice import cli, core, engine, providers

SYN = os.path.join(FIX, 'synthetic.docx')
REAL = os.path.join(FIX, 'real', 'nl.docx')
KEY = 'sk-test-THIS-MUST-NEVER-BE-WRITTEN-123'


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='lingoffice-eng-')
        os.environ['LINGOFFICE_TEST_KEY'] = KEY

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def prov(self, name='openai', transport=None, **kw):
        return providers.make(name, transport=transport or fake.FakeTransport(), key_env='LINGOFFICE_TEST_KEY',
                              model=kw.pop('model', 'm'), sleep=lambda s: None,
                              base_url='http://fake/v1' if name == 'openai-compatible' else None, **kw)


class Batching(Base):
    def test_batches_respect_budget(self):
        segs = ['x' * 900] * 10 + ['y' * 5000]
        bs = list(engine.batches(segs, 4000))
        self.assertEqual(sum(len(b) for b in bs), 11)
        for b in bs:
            self.assertTrue(len(b) == 1 or sum(map(len, b)) <= 4000)
        self.assertTrue(all(len(b) <= 40 for b in engine.batches(['a'] * 100, 4000)))

    def test_many_requests_and_dedupe(self):
        t = fake.FakeTransport()
        info = core.translate_file(REAL, os.path.join(self.tmp, 'o.docx'), 'en', self.prov(transport=t), batch_chars=800)
        self.assertGreater(info['requests'], 10)
        self.assertLess(info['unique_segments'], info['translatable'])  # repeated cells sent once
        sent = [json.loads(b['messages'][1]['content']) for _u, _h, b in t.calls]
        self.assertEqual(sum(len(x) for x in sent), info['unique_segments'])


class Retries(Base):
    def test_backoff_on_429(self):
        t = fake.FakeTransport(fail_first=3)
        waits = []
        p = self.prov(transport=t)
        p.on_retry = lambda n, w, e: waits.append(n)
        info = core.translate_file(SYN, os.path.join(self.tmp, 'o.docx'), 'fr', p)
        self.assertEqual(waits, [1, 2, 3])
        self.assertEqual(info['untranslated'], 0)

    def test_gives_up_cleanly(self):
        p = self.prov(transport=fake.FakeTransport(fail_first=100), max_retries=2)
        with self.assertRaises(providers.ProviderError):
            core.translate_file(SYN, os.path.join(self.tmp, 'o.docx'), 'fr', p)

    def test_missing_items_are_asked_again(self):
        out = os.path.join(self.tmp, 'o.docx')
        t = fake.FakeTransport(drop_keys=0.6, seed=5)
        info = core.translate_file(SYN, out, 'fr', self.prov(transport=t))
        self.assertGreater(info['item_retries'], 0)
        self.assertGreater(info['untranslated'], 0)          # some items never came back: reported, cache kept
        self.assertTrue(os.path.exists(out + '.lingoffice-partial.json'))
        info = core.translate_file(SYN, out, 'fr', self.prov(transport=fake.FakeTransport()))
        self.assertEqual(info['untranslated'], 0)            # the rerun finishes them, the rest from the cache
        self.assertGreater(info['from_cache'], 0)

    def test_short_answer_retried(self):
        class Short(fake.FakeTransport):
            def __call__(self, url, headers, body):
                r = super().__call__(url, headers, body)
                if len(self.calls) == 1:
                    txt = json.loads(r['choices'][0]['message']['content'].strip('`json\n'))
                    txt = {k: v[:3] for k, v in txt.items()}
                    r['choices'][0]['message']['content'] = json.dumps(txt)
                return r
        info = core.translate_file(SYN, os.path.join(self.tmp, 'o.docx'), 'fr', self.prov(transport=Short()))
        self.assertGreater(info['item_retries'], 0)
        self.assertEqual(info['short_flags'], 0)

    def test_invented_html_removed(self):
        class Html(fake.FakeTransport):
            def __call__(self, url, headers, body):
                r = super().__call__(url, headers, body)
                txt = json.loads(r['choices'][0]['message']['content'].strip('`json\n'))
                txt = {k: v + '</br></br>' if i % 2 else '<p>' + v + '</p>' for i, (k, v) in enumerate(txt.items())}
                r['choices'][0]['message']['content'] = json.dumps(txt)
                return r
        out = os.path.join(self.tmp, 'o.docx')
        core.translate_file(SYN, out, 'fr', self.prov(transport=Html()))
        from helpers import para_texts
        texts = ' '.join(t for _, _, t in para_texts(out))
        for tag in ('</br>', '<p>', '</p>'):
            self.assertNotIn(tag, texts)


class Resume(Base):
    def test_interrupted_run_resumes(self):
        class Dies(fake.FakeTransport):
            def __call__(self, url, headers, body):
                if len(self.calls) >= 3:
                    raise providers.ProviderError('HTTP 401: key revoked')
                return super().__call__(url, headers, body)
        out = os.path.join(self.tmp, 'o.docx')
        with self.assertRaises(providers.ProviderError):
            core.translate_file(REAL, out, 'en', self.prov(transport=Dies()), batch_chars=1500)
        partial = out + '.lingoffice-partial.json'
        self.assertTrue(os.path.exists(partial))
        self.assertFalse(os.path.exists(out))
        self.assertNotIn(KEY, open(partial, encoding='utf-8').read())
        t2 = fake.FakeTransport()
        info = core.translate_file(REAL, out, 'en', self.prov(transport=t2), batch_chars=1500)
        self.assertGreater(info['from_cache'], 0)
        self.assertEqual(info['untranslated'], 0)
        self.assertFalse(os.path.exists(partial))  # removed after a complete run
        # a different target language must not reuse the cache
        c = engine.Cache(partial, 'other-salt')
        self.assertEqual(c.resumed, 0)


class Glossary(Base):
    def test_glossary_file_and_prompt(self):
        g = os.path.join(self.tmp, 'g.txt')
        with open(g, 'w', encoding='utf-8') as f:
            f.write('# terms\nassociation=ASBL\nJohn Smith=\nunused term=xyz\n')
        terms = engine.load_glossary(g)
        self.assertEqual(terms, [('association', 'ASBL'), ('John Smith', 'John Smith'), ('unused term', 'xyz')])
        t = fake.FakeTransport()
        core.translate_file(SYN, os.path.join(self.tmp, 'o.docx'), 'fr', self.prov(transport=t), glossary=terms)
        systems = [b['messages'][0]['content'] for _u, _h, b in t.calls]
        self.assertTrue(any('association => ASBL' in s for s in systems))
        self.assertTrue(any('John Smith => John Smith' in s for s in systems))
        self.assertFalse(any('unused term' in s for s in systems))
        self.assertTrue(all('into French' in s for s in systems))

    def test_bad_glossary_line(self):
        g = os.path.join(self.tmp, 'g.txt')
        open(g, 'w').write('no equals sign\n')
        with self.assertRaises(ValueError):
            engine.load_glossary(g)


class Providers(Base):
    def one_call(self, name):
        t = fake.FakeTransport()
        core.translate_file(SYN, os.path.join(self.tmp, name + '.docx'), 'de', self.prov(name, transport=t))
        return t.calls[0]

    def test_openai_shape(self):
        url, h, body = self.one_call('openai')
        self.assertEqual(url, 'https://api.openai.com/v1/chat/completions')
        self.assertEqual(h['Authorization'], 'Bearer ' + KEY)
        self.assertEqual(body['response_format'], {'type': 'json_object'})

    def test_anthropic_shape(self):
        url, h, body = self.one_call('anthropic')
        self.assertEqual(url, 'https://api.anthropic.com/v1/messages')
        self.assertEqual(h['x-api-key'], KEY)
        self.assertEqual(h['anthropic-version'], '2023-06-01')
        self.assertIn('max_tokens', body)

    def test_gemini_shape(self):
        url, h, body = self.one_call('gemini')
        self.assertEqual(url, 'https://generativelanguage.googleapis.com/v1beta/models/m:generateContent')
        self.assertEqual(h['x-goog-api-key'], KEY)
        self.assertNotIn(KEY, url)  # key in a header, never in the URL (URLs end up in logs)
        self.assertEqual(body['generationConfig']['responseMimeType'], 'application/json')

    def test_compatible_without_key(self):
        del os.environ['LINGOFFICE_TEST_KEY']
        url, h, body = self.one_call('openai-compatible')
        self.assertEqual(url, 'http://fake/v1/chat/completions')
        self.assertNotIn('Authorization', h)
        self.assertNotIn('response_format', body)

    def test_ollama_default_address_no_key(self):
        del os.environ['LINGOFFICE_TEST_KEY']
        url, h, body = self.one_call('ollama')
        self.assertEqual(url, 'http://localhost:11434/v1/chat/completions')
        self.assertNotIn('Authorization', h)
        self.assertNotIn('response_format', body)

    def test_nebius_shape(self):
        url, h, body = self.one_call('nebius')
        self.assertEqual(url, 'https://api.tokenfactory.nebius.com/v1/chat/completions')
        self.assertEqual(h['Authorization'], 'Bearer ' + KEY)
        self.assertEqual(body['model'], 'm')
        self.assertNotIn('response_format', body)  # JSON mode only on models tagged for it; opt in with --json-mode on

    def test_nebius_defaults_and_key_env(self):
        p = providers.make('nebius', transport=fake.FakeTransport())
        self.assertEqual(p.key_env, 'NEBIUS_API_KEY')
        self.assertTrue(p.model)
        os.environ.pop('NEBIUS_API_KEY', None)
        with self.assertRaises(providers.ProviderError) as cm:
            p.chat('s', '{"1": "a"}')
        self.assertIn('NEBIUS_API_KEY', str(cm.exception))

    def test_nebius_region(self):
        t = fake.FakeTransport()
        p = providers.make('nebius', transport=t, key_env='LINGOFFICE_TEST_KEY', region='eu-north1')
        p.chat('s', '{"1": "a"}')
        self.assertEqual(t.calls[0][0], 'https://api.tokenfactory.eu-north1.nebius.com/v1/chat/completions')
        for bad in ('eu north', 'x.evil.com/', 'EU-NORTH1'):
            with self.assertRaises(providers.ProviderError):
                providers.make('nebius', transport=t, region=bad)
        with self.assertRaises(providers.ProviderError):
            providers.make('nebius', transport=t, region='eu-north1', base_url='http://x/v1')

    def test_list_models(self):
        t = fake.FakeTransport()
        p = providers.make('nebius', transport=t, key_env='LINGOFFICE_TEST_KEY')
        self.assertEqual(p.list_models(), ['fake/model-a', 'fake/model-b'])
        url, h, body = t.calls[0]
        self.assertEqual(url, 'https://api.tokenfactory.nebius.com/v1/models')
        self.assertIsNone(body)
        self.assertEqual(h['Authorization'], 'Bearer ' + KEY)

    def test_missing_key_message(self):
        del os.environ['LINGOFFICE_TEST_KEY']
        with self.assertRaises(providers.ProviderError) as cm:
            self.one_call('anthropic')
        self.assertIn('LINGOFFICE_TEST_KEY', str(cm.exception))

    def test_reply_parsing(self):
        self.assertEqual(engine.parse_reply('Sure! ```json\n{"1": "a"}\n```'), {'1': 'a'})
        self.assertEqual(engine.parse_reply('Here: {"1": "a", "2": "b"} hope it helps'), {'1': 'a', '2': 'b'})
        self.assertEqual(engine.parse_reply('no json'), {})
        self.assertEqual(engine.parse_reply('["a"]'), {})
        # qwen2.5:1.5b on 19 Dec: raw tab inside a string and junk after the object; the batch was thrown away
        self.assertEqual(engine.parse_reply('{\n "1": "Nom:\tJohn",\n "2": "b"}\n  \n  <x1/> de la "}'),
                         {'1': 'Nom:\tJohn', '2': 'b'})
        # cut short by the token limit: the complete items are kept
        self.assertEqual(engine.parse_reply('{"1": "a", "2": "b \\"q\\"", "3": "c'), {'1': 'a', '2': 'b "q"'})


class Cli(Base):
    def cli(self, *args, transport=None):
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = cli.main(list(args), transport=transport)
        return rc, out.getvalue(), err.getvalue()

    def test_dry_run(self):
        rc, out, err = self.cli(REAL, '--to', 'fr', '--dry-run')
        self.assertEqual(rc, 0, err)
        self.assertIn('characters', out)
        self.assertIn('requests', out)
        self.assertIn('claude-haiku-5-5', out)
        self.assertIn('gemini-3.5-flash-lite', out)
        self.assertIn('2026-12-19', out)

    def test_full_run_default_name(self):
        src = os.path.join(self.tmp, 'brief.docx')
        shutil.copy(SYN, src)
        rc, out, err = self.cli(src, '--to', 'nl', '--key-env', 'LINGOFFICE_TEST_KEY', '--report',
                                os.path.join(self.tmp, 'r.json'), transport=fake.FakeTransport())
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.strip(), os.path.join(self.tmp, 'brief.nl.docx'))
        rep = json.load(open(os.path.join(self.tmp, 'r.json')))
        self.assertEqual(rep['untranslated'], 0)
        for f in os.listdir(self.tmp):
            self.assertNotIn(KEY.encode(), open(os.path.join(self.tmp, f), 'rb').read(), f)
        self.assertNotIn(KEY, err + out)

    def test_nebius_full_run(self):
        src = os.path.join(self.tmp, 'brief.docx')
        shutil.copy(SYN, src)
        t = fake.FakeTransport()
        rc, out, err = self.cli(src, '--to', 'fr', '--provider', 'nebius', '--region', 'eu-north1',
                                '--key-env', 'LINGOFFICE_TEST_KEY', transport=t)
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.exists(os.path.join(self.tmp, 'brief.fr.docx')))
        self.assertTrue(all(u.startswith('https://api.tokenfactory.eu-north1.nebius.com/v1/') for u, _, _ in t.calls))
        self.assertIn('nebius', err)
        self.assertNotIn(KEY, err + out)

    def test_cli_list_models_and_flag_checks(self):
        rc, out, err = self.cli('--provider', 'nebius', '--list-models', '--key-env', 'LINGOFFICE_TEST_KEY',
                                transport=fake.FakeTransport())
        self.assertEqual(rc, 0, err)
        self.assertEqual(out.split(), ['fake/model-a', 'fake/model-b'])
        rc, out, err = self.cli('--provider', 'anthropic', '--list-models', '--key-env', 'LINGOFFICE_TEST_KEY',
                                transport=fake.FakeTransport())
        self.assertEqual(rc, 2)
        for args in ((SYN,), (SYN, '--to', 'fr', '--region', 'eu-north1')):
            with self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    cli.main(list(args))
        os.environ.pop('NEBIUS_API_KEY', None)
        rc, _, err = self.cli(SYN, '--to', 'fr', '--provider', 'nebius', '--out', os.path.join(self.tmp, 'o.docx'))
        self.assertEqual(rc, 2)
        self.assertIn('NEBIUS_API_KEY', err)

    def test_errors(self):
        bad = os.path.join(self.tmp, 'x.pdf')
        open(bad, 'w').write('x')
        rc, _, err = self.cli(bad, '--to', 'fr', '--dry-run')
        self.assertEqual(rc, 2)
        self.assertIn('only .docx', err)
        fake_docx = os.path.join(self.tmp, 'x.docx')
        open(fake_docx, 'w').write('not a zip')
        rc, _, err = self.cli(fake_docx, '--to', 'fr', '--dry-run')
        self.assertEqual(rc, 2)
        os.environ.pop('OPENAI_API_KEY', None)
        rc, _, err = self.cli(SYN, '--to', 'fr', '--out', os.path.join(self.tmp, 'o.docx'))
        self.assertEqual(rc, 2)
        self.assertIn('OPENAI_API_KEY', err)


if __name__ == '__main__':
    unittest.main()
