"""Run lingoffice on several files with a real model and print the pass/fail numbers (a real-model check).

  python tools/check_run.py --provider openai --to fr samples/*.docx samples/*.pptx samples/*.xlsx
  python tools/check_run.py --provider openai-compatible --base-url http://127.0.0.1:11434/v1 --model qwen2.5:3b --to en f.docx

For each file: paragraphs translated, paragraphs that needed formatting markers, paragraphs whose inline formatting was
lost (fallback), requests, tokens, cost, and whether LibreOffice opens the result (if installed). Every request and
answer is logged to <outdir>/requests.jsonl (no key is ever logged) so a person can spot-check the translation.
Pass: marker loss < 2 % of paragraphs in total, every file opens, nothing left untranslated.
"""
import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'tests'))

from lingoffice import core, providers  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='+', help='files; file.pptx:fr sets the target language for one file')
    ap.add_argument('--to', required=True)
    ap.add_argument('--provider', default='openai')
    ap.add_argument('--model')
    ap.add_argument('--base-url')
    ap.add_argument('--key-env')
    ap.add_argument('--json-mode', choices=['on', 'off'])
    ap.add_argument('--min-interval', type=float, default=0)
    ap.add_argument('--batch-chars', type=int, default=4000)
    ap.add_argument('--timeout', type=float, default=300)
    ap.add_argument('--outdir', default='lingoffice-check-out')
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    log = open(os.path.join(a.outdir, 'requests.jsonl'), 'a', encoding='utf-8')

    def logged(url, headers, body):
        t0 = time.time()
        r = providers.http_json(url, headers, body, timeout=a.timeout)
        log.write(json.dumps({'url': url, 'request': body, 'answer': r, 'seconds': round(time.time() - t0, 1)},
                             ensure_ascii=False) + '\n')
        log.flush()
        return r

    rows, outs = [], []
    for spec in a.files:
        m = re.match(r'^(.+\.(?:docx|pptx|xlsx)):([A-Za-z-]{2,8})$', spec)  # file.pptx:fr overrides --to
        f, to = (m.group(1), m.group(2)) if m else (spec, a.to)
        p = providers.make(a.provider, model=a.model, base_url=a.base_url, key_env=a.key_env, transport=logged,
                           json_mode=None if a.json_mode is None else a.json_mode == 'on', min_interval=a.min_interval)
        p.on_retry = lambda n, w, e: print(f'  retry {n} in {w:.0f}s: {str(e)[:150]}', file=sys.stderr)
        root, ext = os.path.splitext(os.path.basename(f))
        out = os.path.join(a.outdir, f'{root}.{to}{ext}')
        t0 = time.time()
        print(f'{f} ...', file=sys.stderr)
        try:
            info = core.translate_file(f, out, to, p, batch_chars=a.batch_chars,
                                       progress=lambda d, t, s: print(f'  {d}/{t} chars, {s["requests"]} requests',
                                                                      file=sys.stderr))
        except providers.ProviderError as e:
            print(f'\nSTOPPED on {f}: {e}\n(check the key, the model name and your credit; run the same command again '
                  'to resume)', file=sys.stderr)
            return 2
        info['file'] = os.path.basename(f)
        info['wall_seconds'] = round(time.time() - t0)
        rows.append(info)
        outs.append(out)
    opens = {}
    try:
        from helpers import libreoffice_pdf
        opens = libreoffice_pdf(outs) or {}
    except Exception as e:  # LibreOffice is optional here
        print('LibreOffice check skipped:', e, file=sys.stderr)
    tot = {k: sum(r[k] for r in rows) for k in ('translatable', 'marker_paragraphs', 'fallback', 'untranslated',
                                                  'requests', 'tokens_in', 'tokens_out', 'first_try_marker_breaks',
                                                  'item_retries')}
    print(f'\n| File | Paragraphs | Needed markers | Formatting lost | Untranslated | Requests | Tokens in/out | Opens |')
    print('|---|---|---|---|---|---|---|---|')
    for r, o in zip(rows, outs):
        op = 'n/a' if not opens else ('yes' if opens.get(o, 0) > 1000 else '**NO**')
        r['opens'] = op
        print(f"| {r['file']} | {r['translatable']} | {r['marker_paragraphs']} | {r['fallback']} | {r['untranslated']} | "
              f"{r['requests']} | {r['tokens_in']:,}/{r['tokens_out']:,} | {op} |")
    loss = 100 * tot['fallback'] / max(1, tot['translatable'])
    loss_m = 100 * tot['fallback'] / max(1, tot['marker_paragraphs'])
    print(f"\nTotal: {tot['translatable']} paragraphs, {tot['marker_paragraphs']} needed markers, "
          f"{tot['first_try_marker_breaks']} broke on the first try ({tot['item_retries']} single retries), "
          f"{tot['fallback']} lost inline formatting = {loss:.2f} % of paragraphs ({loss_m:.0f} % of marker paragraphs), "
          f"{tot['untranslated']} untranslated, {tot['requests']} requests, {tot['tokens_in']:,}+{tot['tokens_out']:,} tokens")
    ok = loss < 2 and tot['untranslated'] == 0 and (not opens or all(v > 1000 for v in opens.values()))
    print('PASS' if ok else 'FAIL', '(marker loss < 2 %, nothing untranslated, every file opens)')
    print(f'Outputs and request log in {a.outdir}/ — now ask a native speaker to read 10 paragraphs per file.')
    with open(os.path.join(a.outdir, 'summary.json'), 'w') as f:
        json.dump({'rows': rows, 'total': tot, 'loss_pct': loss, 'pass': ok}, f, indent=1)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
