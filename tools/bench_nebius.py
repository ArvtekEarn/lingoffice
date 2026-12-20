"""Benchmark open models on Nebius Token Factory with lingoffice: models x language pairs x test files.

  python tools/bench_nebius.py --fake                          # offline: fake backend, no key, sample BENCHMARK.md
  NEBIUS_API_KEY=... python tools/bench_nebius.py              # real run, default models and pairs
  python tools/bench_nebius.py --list-models                   # what the endpoint serves, then exit
  python tools/bench_nebius.py --models Qwen/Qwen3-30B-A3B-Instruct-2507 --pairs en-de,fr-en --limit 1
  python tools/bench_nebius.py --table-only bench-out/runs.jsonl --table BENCHMARK.md   # rebuild the table

Before running, the endpoint's model list is read (GET /models) and requested models it does not serve are skipped.
For each run (one model, one pair, one file) it measures:
  - formatting kept: share of translated paragraphs whose inline formatting survived (no marker fallback)
  - untranslated: paragraphs lingoffice could not translate, plus paragraphs that came back identical to the source
    or still look like the source language (stopword heuristic, standard library only)
  - XML structure nodes changed: element counts of every translated part, source vs output (should be 0)
  - tokens in/out from the API's usage field, request count, wall time
  - estimated cost per page (1 page = 1,500 source characters) from tools/nebius_prices.json, which you fill from
    the Token Factory price list; an empty price gives "n/a"
Writes <outdir>/runs.jsonl (one JSON line per run, appended), the translated files in <outdir>/files/, and the
Markdown table (default <outdir>/BENCHMARK.md). The key is read from NEBIUS_API_KEY by the provider and is never
written to any file or printed.
"""
import argparse
import collections
import datetime
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from lingoffice import core, document, fake, providers  # noqa: E402

FIX = os.path.join(ROOT, 'tests', 'fixtures')

# Token Factory serverless models named in Nebius's Nov/Dec 2026 deprecation notices; unverified until --list-models
DEFAULT_MODELS = [
    'Qwen/Qwen3-30B-A3B-Instruct-2507',
    'deepseek-ai/DeepSeek-V4.1-Flash-1017',
    'zai-org/GLM-5.3-Flash',
    'nvidia/Nemotron-3_5-Lightning',
]
DEFAULT_PAIRS = ['en-de', 'en-fr', 'fr-en', 'it-en', 'nl-en']

# Openly licensed test files per source language (tests/fixtures/SOURCES.md). 'remote:' files are downloaded once
# (SHA-256 checked) unless --no-download. Order = priority when --limit cuts the list.
FILES = {
    'en': ['remote:en.pptx', 'synthetic.docx', 'synthetic.pptx', 'synthetic.xlsx'],
    'fr': ['real/fr.docx'],
    'it': ['real/it.docx'],
    'nl': ['real/nl.docx'],
    'de': ['real/de.docx', 'real/de.xlsx'],
}
PAGE_CHARS = 1500
TEXT_TAG = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t'

# ~40 frequent function words per language: enough to tell EN/DE/FR/IT/NL apart on a paragraph
STOPWORDS = {
    'en': 'the of and to in is that for it with as was on be by this are from at or an which have not has but were '
          'their they its can will been more if all would there these into also our than other such',
    'de': 'der die und in den von zu das mit sich des auf für ist im dem nicht ein eine als auch es an werden aus er '
          'hat dass sie nach wird bei einer um am sind noch wie einem über einen so zum oder',
    'fr': 'le la les de des et en un une du est que pour dans qui par sur au pas plus ce avec sont il ne se ou aux '
          'son sa ses cette être été nous vous leur mais elle ont',
    'it': 'il di che la e in un per non una sono del della le si con da dei delle al alla gli lo nel nella anche come '
          'più ma ha questo questa essere stato degli sul tra o',
    'nl': 'de het een en van in is dat op te zijn voor met die niet aan er als bij ook om door maar dan nog wordt '
          'naar uit over deze tot kan hebben worden geen wel zo',
}
STOPWORDS = {k: frozenset(v.split()) for k, v in STOPWORDS.items()}
WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def detect_lang(text):
    """Best guess among en/de/fr/it/nl from stopwords, or None when too short or unclear."""
    words = [w.lower() for w in WORD.findall(text)]
    if len(words) < 4:
        return None
    scores = {lang: sum(w in sw for w in words) for lang, sw in STOPWORDS.items()}
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    (best, s1), (_l2, s2) = ranked[0], ranked[1]
    if s1 < 2 or s1 < 1.5 * s2 or s1 < 0.12 * len(words):
        return None
    return best


def _norm(s):
    return ' '.join(WORD.findall(s.lower()))


def still_source(src_text, out_text, src_lang, dst_lang):
    """True if a translated paragraph looks untranslated: unchanged text, or still detected as the source language.
    Paragraphs whose source is already in the target language (mixed files) or that have < 3 words are ignored."""
    if len(WORD.findall(src_text)) < 3:
        return False
    if detect_lang(src_text) == dst_lang:
        return False
    if _norm(src_text) == _norm(out_text):
        return True
    got = detect_lang(out_text)
    return got is not None and got == src_lang and got != dst_lang


def node_counts(path, parts):
    c = collections.Counter()
    with zipfile.ZipFile(path) as z:
        for name in parts:
            for el in ET.fromstring(z.read(name)).iter():
                if el.tag != TEXT_TAG:
                    c[el.tag] += 1
    return c


def structure_changed(src, dst, parts):
    """Number of XML element (structure) nodes that differ between source and output, over the translated parts."""
    a, b = node_counts(src, parts), node_counts(dst, parts)
    return sum(abs(a[k] - b[k]) for k in set(a) | set(b))


def paragraphs(path):
    d = document.Document(path)
    try:
        return list(d.parts), [(p.translatable, p.text()) for _n, p in d.paragraphs()]
    finally:
        d.close()


def text_metrics(src, dst, src_lang, dst_lang):
    parts, a = paragraphs(src)
    _parts, b = paragraphs(dst)
    if len(a) != len(b):
        raise ValueError(f'paragraph count changed: {len(a)} -> {len(b)}')
    looks = sum(1 for (tr, t1), (_tr, t2) in zip(a, b) if tr and still_source(t1, t2, src_lang, dst_lang))
    return {'looks_untranslated': looks, 'structure_nodes_changed': structure_changed(src, dst, parts)}


def load_prices(path):
    """{model: (input $/1M, output $/1M)} for models with both prices filled in."""
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    out = {}
    for model, p in (data.get('models') or {}).items():
        pin, pout = (p or {}).get('input_per_1m'), (p or {}).get('output_per_1m')
        if isinstance(pin, (int, float)) and isinstance(pout, (int, float)):
            out[model] = (float(pin), float(pout))
    return out


def cost_per_page(tokens_in, tokens_out, chars, price):
    """USD per page of PAGE_CHARS source characters, or None without a price."""
    if not price or not chars:
        return None
    usd = (tokens_in * price[0] + tokens_out * price[1]) / 1e6
    return usd / (chars / PAGE_CHARS)


def parse_pairs(s):
    pairs = []
    for p in (x.strip().lower() for x in s.split(',') if x.strip()):
        m = re.match(r'^([a-z]{2})-([a-z]{2})$', p)
        if not m or m.group(1) == m.group(2):
            raise ValueError(f'bad pair {p!r} (expected like en-de)')
        if m.group(1) not in FILES:
            raise ValueError(f'no test files in {m.group(1)!r}; source languages with files: {", ".join(sorted(FILES))}')
        pairs.append((m.group(1), m.group(2)))
    return pairs


def resolve_files(lang, limit=0, download=True):
    out = []
    for f in FILES[lang]:
        if f.startswith('remote:'):
            if not download:
                continue
            sys.path.insert(0, os.path.join(ROOT, 'tests'))
            from helpers import remote  # noqa: E402 (tests/helpers.py: download + SHA-256 check)
            p = remote(f[len('remote:'):])
            if not p:
                print(f'  {f}: download failed, skipped', file=sys.stderr)
                continue
            out.append(p)
        else:
            out.append(os.path.join(FIX, f))
        if limit and len(out) >= limit:
            break
    return out


class BenchFake(fake.FakeTransport):
    """Fake backend that serves the requested model names on GET /models (plus one more)."""

    def __init__(self, served, **kw):
        super().__init__(**kw)
        self.served = list(served)

    def __call__(self, url, headers, body):
        if body is None:
            self.calls.append((url, dict(headers), body))
            return {'object': 'list', 'data': [{'id': m, 'object': 'model'} for m in self.served]}
        return super().__call__(url, headers, body)


def make_provider(model, a, transport):
    kw = {'model': model, 'transport': transport, 'sleep': (lambda s: None) if a.fake else time.sleep,
          'min_interval': a.min_interval, 'timeout': a.timeout}
    if a.fake:
        kw['api_key'] = 'fake-key'
    if a.region:
        kw['region'] = a.region
    p = providers.make('nebius', **kw)
    p.on_retry = lambda n, w, e: print(f'    retry {n} in {w:.0f}s: {str(e)[:150]}', file=sys.stderr)
    return p


def slug(s):
    return re.sub(r'[^A-Za-z0-9._-]+', '_', s)


def run_one(model, src_lang, dst_lang, path, a, transport, prices):
    base, ext = os.path.splitext(os.path.basename(path))
    out_dir = os.path.join(a.outdir, 'files', slug(model), f'{src_lang}-{dst_lang}')
    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, f'{base}.{dst_lang}{ext}')
    row = {'date': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
           'mode': 'fake' if a.fake else 'real', 'model': model, 'pair': f'{src_lang}-{dst_lang}',
           'file': os.path.basename(path), 'output': os.path.relpath(dst, a.outdir)}
    t0 = time.time()
    try:
        p = make_provider(model, a, transport)
        info = core.translate_file(path, dst, dst_lang, p, source_lang=src_lang, batch_chars=a.batch_chars,
                                   cache_path=dst + '.partial.json')
    except (providers.ProviderError, ValueError, OSError) as e:
        row.update({'error': str(e)[:300], 'wall_seconds': round(time.time() - t0, 1)})
        return row
    row['wall_seconds'] = round(time.time() - t0, 1)
    row.update({k: info.get(k, 0) for k in ('translatable', 'chars', 'requests', 'tokens_in', 'tokens_out', 'ok',
                                            'reordered', 'fallback', 'untranslated', 'marker_paragraphs',
                                            'first_try_marker_breaks', 'item_retries')})
    row['api_seconds'] = round(info.get('seconds', 0.0), 1)
    translated = row['translatable'] - row['untranslated']
    row['formatting_kept_pct'] = round(100 * (row['ok'] + row['reordered']) / translated, 1) if translated else None
    row.update(text_metrics(path, dst, src_lang, dst_lang))
    cpp = cost_per_page(row['tokens_in'], row['tokens_out'], row['chars'], prices.get(model))
    row['usd_per_page'] = None if cpp is None else round(cpp, 6)
    return row


# ---------------------------------------------------------------- table writer

def _pct(n, d):
    return f'{100 * n / d:.1f} %' if d else 'n/a'


def _money(v):
    if v is None:
        return 'n/a'
    return f'${v:.4f}' if v >= 0.0001 else f'${v:.6f}'


def aggregate(rows):
    """Sum the runs of one group; cost per page only if every run had a price."""
    ok = [r for r in rows if 'error' not in r]
    s = {k: sum(r.get(k, 0) for r in ok) for k in ('translatable', 'chars', 'requests', 'tokens_in', 'tokens_out',
                                                    'ok', 'reordered', 'fallback', 'untranslated',
                                                    'looks_untranslated', 'structure_nodes_changed',
                                                    'wall_seconds')}
    s['runs'], s['errors'] = len(rows), len(rows) - len(ok)
    s['kept'] = s['ok'] + s['reordered']
    translated = s['translatable'] - s['untranslated']
    s['kept_str'] = _pct(s['kept'], translated)
    if ok and all(r.get('usd_per_page') is not None for r in ok) and s['chars']:
        usd = sum(r['usd_per_page'] * r['chars'] / PAGE_CHARS for r in ok)
        s['usd_per_page'] = usd / (s['chars'] / PAGE_CHARS)
    else:
        s['usd_per_page'] = None
    return s


def write_table(rows, path=None, title='lingoffice on Nebius Token Factory: benchmark'):
    """Markdown report from run rows (as in runs.jsonl). Returns the text; writes it to path if given."""
    modes = sorted({r.get('mode', '?') for r in rows})
    dates = sorted(r['date'][:10] for r in rows if r.get('date'))
    L = [f'# {title}', '']
    if 'fake' in modes:
        L += ['> **Sample only: produced offline with the fake backend (ROT13 instead of a translation).** '
              'The numbers show the format, not model quality. Real results come from the manual '
              '`nebius-real-run` workflow.', '']
    L += [f'Runs: {len(rows)} · mode: {", ".join(modes) or "n/a"} · dates: '
          f'{(dates[0] + " to " + dates[-1]) if dates else "n/a"} · 1 page = {PAGE_CHARS:,} source characters', '',
          'Columns: **Formatting kept** = translated paragraphs whose inline formatting (bold, links, fields) '
          'survived · **Untranslated** = left untranslated by lingoffice + came back unchanged or still in the '
          'source language (stopword heuristic) · **XML nodes changed** = element count difference between source '
          'and output over the translated parts (should be 0) · **Tokens** from the API usage field · '
          '**Cost/page** from `tools/nebius_prices.json` (n/a until the prices are filled in).', '']

    def table(groups, key_names):
        head = key_names + ['Runs', 'Paragraphs', 'Formatting kept', 'Untranslated', 'XML nodes changed',
                            'Tokens in / out', 'Requests', 'Time (s)', 'Cost/page (USD)']
        out = ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
        for keys, rs in groups:
            s = aggregate(rs)
            err = f' ({s["errors"]} failed)' if s['errors'] else ''
            out.append('| ' + ' | '.join(list(keys) + [
                f'{s["runs"]}{err}', f'{s["translatable"]:,}', s['kept_str'],
                f'{s["untranslated"]} + {s["looks_untranslated"]}', str(s['structure_nodes_changed']),
                f'{s["tokens_in"]:,} / {s["tokens_out"]:,}', str(s['requests']), f'{s["wall_seconds"]:.1f}',
                _money(s['usd_per_page'])]) + ' |')
        return out

    def grouped(keyf):
        g = collections.OrderedDict()
        for r in rows:
            g.setdefault(keyf(r), []).append(r)
        return list(g.items())

    L += ['## By model', ''] + table(grouped(lambda r: (f'`{r["model"]}`',)), ['Model']) + ['']
    L += ['## By model and language pair', '']
    L += table(grouped(lambda r: (f'`{r["model"]}`', r['pair'].upper().replace('-', '→'))), ['Model', 'Pair']) + ['']
    L += ['## Every run', '', '| Model | Pair | File | Paragraphs | Formatting kept | Untranslated | XML nodes changed '
          '| Tokens in / out | Time (s) | Cost/page (USD) | Note |', '|' + '---|' * 11]
    for r in rows:
        pair = r['pair'].upper().replace('-', '→')
        if 'error' in r:
            L.append(f'| `{r["model"]}` | {pair} | {r["file"]} | | | | | | {r.get("wall_seconds", 0):.0f} | | '
                     f'failed: {r["error"][:120].replace("|", "/")} |')
            continue
        kept = 'n/a' if r.get('formatting_kept_pct') is None else f'{r["formatting_kept_pct"]:.1f} %'
        L.append(f'| `{r["model"]}` | {pair} | {r["file"]} | {r["translatable"]} | {kept} | '
                 f'{r["untranslated"]} + {r["looks_untranslated"]} | {r["structure_nodes_changed"]} | '
                 f'{r["tokens_in"]:,} / {r["tokens_out"]:,} | {r["wall_seconds"]:.1f} | {_money(r.get("usd_per_page"))} | |')
    L += ['', 'Test files: openly licensed EU public-sector documents, see `tests/fixtures/SOURCES.md`. '
          'Raw runs: `runs.jsonl` (one JSON object per run). Script: `tools/bench_nebius.py`.', '']
    text = '\n'.join(L)
    if path:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
    return text


def read_jsonl(path):
    with open(path, encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


# ---------------------------------------------------------------- main

def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--models', default='', help='comma-separated model ids (default: %s)' % ', '.join(DEFAULT_MODELS))
    ap.add_argument('--pairs', default='', help='comma-separated pairs like en-de,fr-en (default: %s)'
                                                % ','.join(DEFAULT_PAIRS))
    ap.add_argument('--limit', type=int, default=0, help='at most this many files per pair (0 = all)')
    ap.add_argument('--outdir', default='bench-out')
    ap.add_argument('--table', help='Markdown output (default: <outdir>/BENCHMARK.md)')
    ap.add_argument('--prices', default=os.path.join(HERE, 'nebius_prices.json'))
    ap.add_argument('--region', help='Token Factory region, e.g. eu-north1')
    ap.add_argument('--batch-chars', type=int, default=4000)
    ap.add_argument('--min-interval', type=float, default=0)
    ap.add_argument('--timeout', type=float, default=300)
    ap.add_argument('--no-download', action='store_true', help='skip test files that must be downloaded (en.pptx)')
    ap.add_argument('--list-models', action='store_true', help='print the models the endpoint serves and exit')
    ap.add_argument('--fake', action='store_true', help='offline fake backend, no key, no network')
    ap.add_argument('--fake-break-rate', type=float, default=0.15,
                    help='--fake only: how often the fake model damages formatting markers')
    ap.add_argument('--table-only', metavar='RUNS_JSONL', help='only rebuild the table from an existing runs.jsonl')
    return ap


def main(argv=None, transport=None):
    a = build_parser().parse_args(argv)
    if a.table_only:
        text = write_table(read_jsonl(a.table_only), a.table or os.path.join(os.path.dirname(a.table_only),
                                                                           'BENCHMARK.md'))
        print(text)
        return 0
    try:
        models = [m.strip() for m in a.models.split(',') if m.strip()] or list(DEFAULT_MODELS)
        pairs = parse_pairs(a.pairs or ','.join(DEFAULT_PAIRS))
    except ValueError as e:
        print(f'bench_nebius: {e}', file=sys.stderr)
        return 2
    if transport is None and a.fake:
        transport = BenchFake(models)

    try:
        served = set(make_provider(models[0], a, transport).list_models())
    except (providers.ProviderError, OSError) as e:
        print(f'bench_nebius: could not list models: {e}', file=sys.stderr)
        return 2
    if a.list_models:
        for m in sorted(served):
            print(m)
        return 0
    skipped = [m for m in models if m not in served]
    for m in skipped:
        print(f'skipping {m}: not served by this endpoint (see --list-models)', file=sys.stderr)
    models = [m for m in models if m in served]
    if not models:
        print('bench_nebius: none of the requested models is served; nothing to do', file=sys.stderr)
        return 2

    prices = load_prices(a.prices)
    os.makedirs(a.outdir, exist_ok=True)
    jsonl = os.path.join(a.outdir, 'runs.jsonl')
    files = {s: resolve_files(s, a.limit, download=not (a.no_download or a.fake)) for s in {p[0] for p in pairs}}
    rows = []
    with open(jsonl, 'a', encoding='utf-8') as log:
        for mi, model in enumerate(models):
            t = transport
            if a.fake:  # a different fake "model" each time so the sample table is not flat
                t = BenchFake(models, break_rate=a.fake_break_rate * (mi + 1) / len(models), seed=mi + 1)
            for src, dst in pairs:
                for f in files[src]:
                    print(f'{model} {src}->{dst} {os.path.basename(f)} ...', file=sys.stderr)
                    row = run_one(model, src, dst, f, a, t, prices)
                    if 'error' in row:
                        print(f'  failed: {row["error"]}', file=sys.stderr)
                    rows.append(row)
                    log.write(json.dumps(row, ensure_ascii=False) + '\n')
                    log.flush()
    table = a.table or os.path.join(a.outdir, 'BENCHMARK.md')
    write_table(rows, table)
    errors = sum('error' in r for r in rows)
    print(f'{len(rows)} runs ({errors} failed), {len(skipped)} models skipped. Raw: {jsonl}  Table: {table}')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
