"""lingoffice — translate a Word, PowerPoint or Excel file with your own AI key, keeping the formatting.

  lingoffice report.docx --to fr                                  # OpenAI (OPENAI_API_KEY), writes report.fr.docx
  lingoffice slides.pptx --to de --provider anthropic             # ANTHROPIC_API_KEY
  lingoffice table.xlsx  --to nl --provider gemini                # GEMINI_API_KEY
  lingoffice notes.docx  --to en --provider ollama --model qwen2.5:7b      # offline, local Ollama, no key
  lingoffice report.docx --to fr --provider nebius                  # Nebius Token Factory, key in NEBIUS_API_KEY
  lingoffice notes.docx  --to en --provider openai-compatible --base-url https://openrouter.ai/api/v1 --model ...
  lingoffice report.docx --to fr --dry-run                        # characters, requests and estimated cost, no call
  lingoffice deck.pptx   --to de --provider nebius --check-layout  # + vision check of every slide, fix overflow
"""
import argparse
import json
import os
import sys

from . import __version__, core, engine, pricing, providers
from .document import Document, UnsupportedFile


def _out_path(src, to):
    root, ext = os.path.splitext(src)
    return f'{root}.{to.lower()}{ext}'


def layout_default():
    return 'nvidia/Nemotron-3.5-Super-VL'  # same as layout.DEFAULT_VL_MODEL; layout.py is imported only when used


def build_parser():
    ap = argparse.ArgumentParser(prog='lingoffice', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', nargs='?', help='.docx, .pptx or .xlsx file')
    ap.add_argument('--to', help='target language: ISO code (fr, de, nl, en-gb...) or a name')
    ap.add_argument('--from', dest='source', default='auto', help='source language (default: auto-detect)')
    ap.add_argument('--provider', default='openai', choices=list(providers.PROVIDERS))
    ap.add_argument('--model', help='model name (default: openai gpt-6.1-terra, anthropic claude-haiku-5-5, '
                                    'gemini gemini-3.5-flash-lite)')
    ap.add_argument('--base-url', help='API base URL (required for openai-compatible, e.g. OpenRouter, Ollama)')
    ap.add_argument('--region', help='nebius only: send requests to that region\'s URL, e.g. eu-north1 '
                                     '(public endpoints don\'t guarantee a region; see the README)')
    ap.add_argument('--list-models', action='store_true', help='print the models the provider serves and exit '
                                                               '(OpenAI-compatible providers: openai, nebius, ollama...)')
    ap.add_argument('--key-env', help='name of the environment variable holding the key (default per provider: '
                                      'OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY, NEBIUS_API_KEY)')
    ap.add_argument('--json-mode', choices=['on', 'off'], help='ask for a JSON answer (default: on for openai, off otherwise)')
    ap.add_argument('--out', help='output file (default: input name + .<lang>)')
    ap.add_argument('--glossary', help='text file, one "term=translation" per line ("term=" keeps the term as is)')
    ap.add_argument('--dry-run', action='store_true', help='print size and estimated cost, call nothing')
    ap.add_argument('--min-interval', type=float, default=0, help='seconds between requests (free tiers with a rate limit)')
    ap.add_argument('--timeout', type=float, default=300, help='seconds to wait for one answer (default 300; raise it for slow local models)')
    ap.add_argument('--batch-chars', type=int, default=4000, help='characters per request (default 4000)')
    ap.add_argument('--keep-cache', action='store_true', help='keep the resume file after a complete run')
    ap.add_argument('--report', help='write the run statistics as JSON to this file')
    lg = ap.add_argument_group('layout check (.pptx, .docx; needs LibreOffice)')
    lg.add_argument('--check-layout', action='store_true',
                    help='after translating, render original and translation with LibreOffice, let a vision model '
                         'find overflowing, cut or untranslated text, rewrite only those boxes, check again')
    lg.add_argument('--layout-model', help='vision model for --check-layout (default: nebius '
                                           f'{layout_default()}; other providers: the --model)')
    lg.add_argument('--layout-rounds', type=int, default=2, choices=[0, 1, 2],
                    help='repair rounds (default 2; 0 = only report)')
    lg.add_argument('--layout-report', help='write the layout check (issues before/after, rewrites) as JSON here')
    lg.add_argument('--layout-images', help='keep the rendered pages (original, before, after) as PNGs in this folder')
    lg.add_argument('--layout-dpi', type=int, default=80, help='render resolution sent to the vision model (default 80)')
    ap.add_argument('-q', '--quiet', action='store_true')
    ap.add_argument('--version', action='version', version=f'lingoffice {__version__}')
    return ap


def main(argv=None, transport=None, renderer=None):
    ap = build_parser()
    a = ap.parse_args(argv)
    if not a.list_models and (not a.input or not a.to):
        ap.error('the input file and --to are required (or use --list-models)')
    if a.region and a.provider != 'nebius':
        ap.error('--region only applies to --provider nebius')
    say = (lambda *x: None) if a.quiet else (lambda *x: print(*x, file=sys.stderr))
    try:
        glossary = engine.load_glossary(a.glossary) if a.glossary else []
        if a.dry_run:
            doc = Document(a.input)
            info, _ = core.plan(doc, a.batch_chars)
            doc.close()
            rows, tin, tout = pricing.estimate(info['chars'], info['requests'], sum(len(x) + len(y) + 6 for x, y in glossary))
            print(f"{a.input}: {info['translatable']} paragraphs to translate ({info['unique_segments']} unique), "
                  f"{info['chars']:,} characters, {info['requests']} requests")
            print(f"  formatting markers needed in {info['with_markers']} paragraphs "
                  f"({info['mixed_format']} mix formats)")
            print(f"  estimated tokens: ~{tin:,} in, ~{tout:,} out")
            print(f"  estimated cost (prices read {pricing.PRICES_DATE}, 1 EUR = {pricing.USD_PER_EUR} USD, +/-30 %):")
            for prov, model, eur, note in rows:
                print(f"    {prov:10} {model:24} EUR {eur:8.4f}  {note}")
            if a.report:
                with open(a.report, 'w') as f:
                    json.dump(info, f, indent=1)
            return 0
        jm = None if a.json_mode is None else a.json_mode == 'on'
        extra = {'region': a.region} if a.provider == 'nebius' else {}
        prov = providers.make(a.provider, model=a.model, base_url=a.base_url, key_env=a.key_env,
                              transport=transport, json_mode=jm, min_interval=a.min_interval, timeout=a.timeout,
                              **extra)
        if a.list_models:
            if not hasattr(prov, 'list_models'):
                raise ValueError(f'--list-models works with OpenAI-compatible providers, not {a.provider}')
            for m in prov.list_models():
                print(m)
            return 0
        if transport is None and a.provider not in ('openai-compatible', 'ollama'):
            prov.key()  # fail early, before reading the whole file
        vl = None
        if a.check_layout:
            from . import layout
            from .document import kind_of
            if kind_of(a.input) not in ('pptx', 'docx'):
                raise ValueError('--check-layout works on .pptx and .docx files')
            if not hasattr(prov, '_chat_images'):
                raise ValueError('--check-layout sends images in the OpenAI format: use --provider nebius, openai, '
                                 'openai-compatible or ollama')
            renderer = renderer or layout.Renderer(dpi=a.layout_dpi)  # fails now, before translating, if missing
            vmodel = a.layout_model or (layout.DEFAULT_VL_MODEL if a.provider == 'nebius' else prov.model)
            vl = providers.make(a.provider, model=vmodel, base_url=a.base_url, key_env=a.key_env,
                                transport=transport, json_mode=jm, min_interval=a.min_interval, timeout=a.timeout,
                                **extra)
            vl.on_retry = lambda n, wait, err: say(f'  retry {n} in {wait:.0f}s ({str(err)[:120]})')
        elif a.layout_report or a.layout_images or a.layout_model:
            ap.error('--layout-* options need --check-layout')
        prov.on_retry = lambda n, wait, err: say(f'  retry {n} in {wait:.0f}s ({str(err)[:120]})')
        out = a.out or _out_path(a.input, a.to)
        if os.path.abspath(out) == os.path.abspath(a.input):
            raise ValueError('--out must differ from the input file')

        def progress(done, total, st):
            say(f'  {done:,}/{total:,} characters, {st["requests"]} requests, {st["item_retries"]} item retries')

        say(f'lingoffice {__version__}: {a.input} -> {out} ({a.provider} {prov.model}, to {engine.lang_name(a.to)})')
        info = core.translate_file(a.input, out, a.to, prov, a.source, glossary, a.batch_chars, progress=progress,
                                   keep_cache=a.keep_cache)
        cost = f", ~EUR {info['cost_eur']:.4f}" if 'cost_eur' in info else ''
        say(f"done: {info['translatable']} paragraphs, {info['requests']} requests, "
            f"{info['tokens_in']:,}+{info['tokens_out']:,} tokens{cost}, {info['from_cache']} from resume file")
        say(f"  formatting: {info['ok'] + info['reordered']} kept, {info['fallback']} paragraphs lost inline "
            f"formatting ({info['fallback_pct_of_paragraphs']} %), {info['untranslated']} left untranslated")
        if info['untranslated']:
            say(f'  run the same command again to retry them (resume file: {out}.lingoffice-partial.json)')
        if a.report:
            with open(a.report, 'w') as f:
                json.dump(info, f, indent=1)
        if vl is not None:
            from . import layout
            keep = (a.to or '').lower().split('-')[0] not in core.NO_SPACE_LANGS
            say(f'checking the layout ({a.provider} {vl.model}, rendering with LibreOffice)')
            rep = layout.check_layout(a.input, out, a.to, prov, vl, a.source, a.layout_rounds, renderer,
                                      progress=say, keep_dir=a.layout_images, keep_spaces=keep)
            b, f_ = rep['before'], rep['after']
            print(f"layout: {b['total']} issue(s) before ({b['overflow']} overflow, {b['cut']} cut, "
                  f"{b['untranslated']} untranslated, {b['other']} other), {f_['total']} after "
                  f"{rep['rounds_run']} repair round(s); {sum(1 for x in rep['rewrites'] if x['paragraphs_changed'])} "
                  f"box(es) rewritten", file=sys.stderr if a.quiet else sys.stdout)
            if a.layout_report:
                with open(a.layout_report, 'w', encoding='utf-8') as f:
                    json.dump(rep, f, indent=1, ensure_ascii=False)
        print(out)
        return 0 if not info['untranslated'] else 3
    except (UnsupportedFile, providers.ProviderError, ValueError, OSError) as e:  # LayoutError is a ValueError
        print(f'lingoffice: {e}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('\nlingoffice: interrupted; run the same command again to resume', file=sys.stderr)
        return 130
