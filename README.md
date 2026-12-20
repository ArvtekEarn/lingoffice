# lingoffice — translate Word, PowerPoint and Excel files, formatting kept

[![tests](https://github.com/ArvtekEarn/lingoffice/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/ArvtekEarn/lingoffice/actions/workflows/ci.yml)

**Give it a `.docx`, `.pptx` or `.xlsx`, get the same file back in another language**: same styles, tables, headers,
footers, footnotes, text boxes, speaker notes, links and formulas.
**Your own key** (OpenAI, Anthropic, Gemini, OpenRouter, any OpenAI-compatible API) **or fully offline with Ollama.**
No account, no upload to us, no subscription. One command, Python standard library only.

![A French Word document and the same document translated to English by lingoffice with a local 1.5B Ollama model: headings, table, footnotes and links in place](docs/before-after.png)

*Left: a French government Word file ([source](tests/fixtures/SOURCES.md)). Right: `lingoffice fr.docx --to en
--provider ollama --model qwen2.5:1.5b`, offline on a laptop CPU (31/31 paragraphs, 9 min); both pages rendered to
HTML for the picture. A 7B+ model translates better; the layout stays either way.*

**Status:** Ollama tested; OpenAI/Anthropic/Gemini implemented, real-key test pending.

> **Want a desktop app** (drag and drop, whole folders, a bilingual review file you can correct and apply back)?
> **[Join the waitlist: 👍 this issue](https://github.com/ArvtekEarn/lingoffice/issues/1).**

## Install

```
pip install git+https://github.com/ArvtekEarn/lingoffice
```

Python 3.9+ (CI tests 3.10 and 3.14), no dependencies. Not on PyPI yet.

## Use

```
lingoffice report.docx --to fr --provider ollama --model qwen2.5:7b   # offline, Ollama on localhost:11434, no key
export OPENAI_API_KEY=...                                             # or ANTHROPIC_API_KEY / GEMINI_API_KEY
lingoffice report.docx --to fr                                        # writes report.fr.docx
lingoffice slides.pptx --to de --provider anthropic
lingoffice budget.xlsx --to nl --provider gemini
lingoffice notes.docx --to en --provider openai-compatible --base-url https://openrouter.ai/api/v1 --model ...
lingoffice report.docx --to fr --dry-run                              # size and cost estimate, no call made
```

## Provider status

| Provider | Status |
|---|---|
| **Ollama** (local, offline) | **Tested** with real runs (qwen2.5 1.5B: 31/31 paragraphs of a French Word file, output opens in LibreOffice) |
| OpenAI, Anthropic, Google Gemini | Implemented and unit-tested against the documented API shapes; **real-key test pending** |
| **Nebius Token Factory** (open models: Qwen, DeepSeek, GLM, Kimi, NVIDIA Nemotron) | Built-in preset (`--provider nebius`), unit-tested against the documented API; real-key test pending |
| OpenAI-compatible (OpenRouter, Mistral, LM Studio, llama.cpp server) | Same code path as Ollama; real test pending per service |

If you run it with one of the "pending" providers, an issue saying "worked / didn't" helps a lot.

## Nebius Token Factory (open models)

```
export NEBIUS_API_KEY=...                                  # from tokenfactory.nebius.com, read from the environment only
lingoffice --provider nebius --list-models                 # what the serverless endpoints serve today
lingoffice report.docx --to fr --provider nebius           # default model: Qwen/Qwen3-30B-A3B-Instruct-2507
lingoffice report.docx --to de --provider nebius --model zai-org/GLM-5.4 --region eu-north1
```

Calls `https://api.tokenfactory.nebius.com/v1` directly (OpenAI-compatible). `--region` sends requests to that
region's own URL (`https://api.tokenfactory.<region>.nebius.com/v1`). Nebius says public serverless endpoints can move
between regions without notice; only a dedicated endpoint guarantees where requests are processed
([docs](https://docs.tokenfactory.nebius.com/public-serverless)). Model ids change: Nebius retires serverless models
every few months, so check `--list-models` and pass `--model`.

## Layout check (`--check-layout`, .pptx and .docx)

German and French run 15–30 % longer than English, so translated slides overflow their boxes. With `--check-layout`,
after translating, lingoffice:

1. renders the original and the translation to images with **LibreOffice** (headless) and `pdftoppm` (poppler;
   PyMuPDF works too);
2. sends each pair of pages or slides to a vision model (default on Nebius: `nvidia/Nemotron-3.5-Super-VL`), which
   lists text that overflows, is cut off, or is still untranslated;
3. finds the text box each flagged snippet comes from, computes how many characters fit (from the box size and font
   size in the PowerPoint XML; for Word, from the original's length), and asks the text model for a shorter version
   (or a translation, if it was left untranslated);
4. rewrites **only those boxes**, renders again and checks again (at most 2 rounds), then prints the issue counts
   before and after.

```
lingoffice deck.pptx --to de --provider nebius --check-layout
lingoffice deck.pptx --to fr --provider nebius --check-layout --layout-model <vision model> \
                     --layout-report layout.json --layout-images pages/
```

Needs LibreOffice (`soffice`; or set `LINGOFFICE_SOFFICE` to its path) and poppler (`apt install poppler-utils`,
`brew install poppler`). lingoffice checks for them before translating. Images go in the OpenAI format, so the
vision model must be on `nebius`, `openai`, `openai-compatible` or `ollama`. `--layout-rounds 0` only reports.
Excel is not checked (sheets have no fixed pages).

Status: tested offline with real LibreOffice rendering and scripted model answers (`demo/run_demo.py`, pictures
below); not yet run against the real Nemotron model.

| Before (German, overflowing) | After the layout check |
|---|---|
| ![before](demo/slide4-before.de.png) | ![after](demo/slide4-after.de.png) |

## What it translates

- **Word:** body, tables, headers, footers, footnotes, endnotes, text boxes.
- **PowerPoint:** slides, tables, grouped shapes, speaker notes.
- **Excel:** cell text (rich text kept). Numbers, formulas, cached results and sheet names are never touched.
- **Left as they are:** field codes (page numbers, TOC: press F9 in Word to refresh), numbers-only text, deleted
  tracked changes, comments, charts and SmartArt, PDF (convert to .docx first).

## How the formatting survives

Word splits text into many "runs" (spell-check, revisions). lingoffice merges runs that look the same, so most
paragraphs go to the model as plain text. Only a paragraph that really mixes formats (a bold word, a link inside a
sentence) gets light markers `<g1>…</g1>`; footnote marks, pictures and fields become `<x1/>`. If the model breaks the
markers, that paragraph is asked again alone; if it is still broken, the translated paragraph takes the formatting of
its first part. **Text is never lost**, and everything that is not text is written back byte for byte.

- Batches by size (4,000 characters per request), identical paragraphs sent once.
- Retries with backoff on rate limits and network errors; **resume**: run the same command again after a stop.
- **Glossary:** `--glossary terms.txt`, one `term=translation` per line; `term=` keeps a term untranslated.
- **Cost first:** `--dry-run` prints characters, requests and an estimated cost per provider; after a run, the real
  token count and cost.
- Keys are read from environment variables only, never from files, never stored.

## Options

```
--to LANG            target language: fr, de, nl, en-gb, pt-br... or a name
--from LANG          source language (default: auto-detect)
--provider P         openai (default) | anthropic | gemini | ollama | openai-compatible
--model M            default: gpt-6.1-terra, claude-haiku-5-5, gemini-3.5-flash-lite, qwen2.5:7b (ollama)
--base-url URL       for openai-compatible (or a non-default Ollama address)
--key-env NAME       environment variable holding the key
--out FILE           default: input name + .LANG
--glossary FILE      term=translation per line
--batch-chars N      characters per request (default 4000)
--min-interval S     seconds between requests (free tiers with a rate limit)
--timeout S          seconds to wait for one answer (default 300; raise for slow local models)
--report FILE        run statistics as JSON
--dry-run            estimate only
```

Exit codes: 0 done, 2 error (bad file, missing key, provider refused), 3 finished with some paragraphs left
untranslated (run again to retry them), 130 interrupted (run again to resume).

## Local models

Small local models (1–3B) translate roughly and break inline formatting more often (lingoffice then keeps the text
and simplifies the formatting of that paragraph). 7B or bigger is a good start (qwen2.5:7b, llama3.1:8b, mistral).

## Benchmark

`tools/bench_nebius.py` runs open models on Nebius Token Factory over the openly licensed test files
(`tests/fixtures/SOURCES.md`): models × language pairs (default EN→DE, EN→FR, FR→EN, IT→EN, NL→EN) × files. Per run:
share of paragraphs with formatting kept, untranslated paragraphs (left untranslated, unchanged, or still in the source
language by a stopword check), XML structure nodes changed (should be 0), tokens in/out from the API, time, and cost
per page (1,500 source characters) once you fill the prices in `tools/nebius_prices.json`.

```
python tools/bench_nebius.py --fake                         # offline sample: fake backend, no key, no network
export NEBIUS_API_KEY=...
python tools/bench_nebius.py --list-models                  # requested models the endpoint doesn't serve are skipped
python tools/bench_nebius.py --models Qwen/Qwen3-30B-A3B-Instruct-2507 --pairs en-de,fr-en --limit 1
python tools/bench_nebius.py --check-layout --pairs en-de --limit 3   # + layout issues before/after (LibreOffice)
```

Output: `bench-out/runs.jsonl` (one JSON line per run), `bench-out/BENCHMARK.md` (tables by model, by model and pair,
every run) and the translated files. In this repository the real run is the manual GitHub Actions workflow
**nebius real run** (Actions tab → Run workflow, or push a branch `nebius-run/<name>` with an optional `run.json`;
needs the repository secret `NEBIUS_API_KEY`); it uploads the results as an artifact, commits them back to a
`nebius-run/**` branch under `results/run-<n>/`, and fails if the key appears in any output. See `demo/run_real.md`. **Results come later**: no real-key run yet.
`docs/BENCHMARK-sample.md` shows the table format from a fake run (not model quality).

## Tests

```
python -m unittest discover -s tests
```

No key, no network except one 3.4 MB open-licence test file. A fake backend answers like the real APIs (ROT13
instead of a translation, so every character can be checked). Round trip on real open-licence files (FR/DE/IT/NL
Word, EN PowerPoint, DE Excel) and synthetic files: every formatting node count unchanged, every other part
byte-identical, and LibreOffice opens every output (if installed; CI installs it). A fuzz test damages the markers the
way small models do on 60–80 % of answers. The layout check is tested with a fake renderer and canned vision-model
answers (overflow, untranslated text, garbage replies, no issues, the 2-round cap), plus one real LibreOffice render
of `demo/deck.en.pptx` when LibreOffice is installed.

## Licence

MIT © 2026 ArvtekEarn. Test files: see [tests/fixtures/SOURCES.md](tests/fixtures/SOURCES.md) (open licences).
