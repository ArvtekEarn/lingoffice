# Real demo on Nebius Token Factory: exact commands

What this is: the commands that produce the real results (benchmark table + layout-check before/after slides) once
the repository secret `NEBIUS_API_KEY` exists. Until then, `python demo/run_demo.py` and
`python tools/bench_nebius.py --fake --check-layout` show the same flow offline.

Prerequisite (done once, by the account owner): Token Factory API key → GitHub repo ArvtekEarn/lingoffice →
Settings → Secrets and variables → Actions → New repository secret, name `NEBIUS_API_KEY`. Never in a file or chat.

The model names below come from Nebius notices and are **unverified**: the first run lists what the endpoint really
serves (`results/run-<n>/models.txt`); requested models it doesn't serve are skipped, and a vision model it doesn't
serve stops the layout check with a clear message.

## A. Start it by pushing a branch (agents: no Actions rights needed)

The workflow `.github/workflows/nebius-real-run.yml` runs on every push to a branch named `nebius-run/<anything>`.
The branch must contain the benchmark code, so start from `nebius-integration` (or `main` once merged).

### 1. Smoke test: list the models, one small run (≈ 1–2 min, a few cents at most)

```
git fetch origin
git checkout -b nebius-run/smoke-1 origin/nebius-integration
printf '{"models": "Qwen/Qwen3-30B-A3B-Instruct-2507", "pairs": "fr-en", "limit": 1}\n' > run.json
git add run.json && git commit -m "nebius run: smoke test"
git push origin nebius-run/smoke-1
```

### 2. Full benchmark + layout check + slide demo for the video

Put the served model ids from `models.txt` of step 1 in `models`, and the served vision model in `layout_model`.

```
git checkout -b nebius-run/full-1 origin/nebius-integration
cat > run.json <<'EOF'
{"models": "Qwen/Qwen3-30B-A3B-Instruct-2507,deepseek-ai/DeepSeek-V4.1-Flash-1017,zai-org/GLM-5.3-Flash,nvidia/Nemotron-3_5-Lightning",
 "pairs": "en-de,en-fr,fr-en,it-en,nl-en", "limit": 2,
 "check_layout": true, "layout_model": "nvidia/Nemotron-3.5-Super-VL", "demo": true}
EOF
git add run.json && git commit -m "nebius run: full benchmark with layout check and demo deck"
git push origin nebius-run/full-1
```

`run.json` keys, all optional: `models` (comma list or JSON list; empty = defaults in `tools/bench_nebius.py`),
`pairs` (e.g. `"en-de,fr-en"`; empty = the five defaults), `limit` (files per pair, default 1, 0 = all),
`check_layout` (true = layout issues before/after on .pptx/.docx, installs LibreOffice), `layout_model`
(vision model; empty = lingoffice's default), `demo` (true = translate `demo/deck.en.pptx` to German with
`--check-layout` and keep the rendered slides). No `run.json` = defaults, limit 1, no layout check. Invalid values
stop the run before any API call.

### 3. Read the results (2–15 min later)

The workflow commits them back to the same branch (only after the key-leak check passed):

```
git fetch origin nebius-run/full-1
git ls-tree -r --name-only origin/nebius-run/full-1 results/
git show origin/nebius-run/full-1:results/run-<n>/BENCHMARK.md
```

`results/run-<n>/`: `BENCHMARK.md` (tables, incl. "Layout check"), `runs.jsonl`, `models.txt`, `layout/*.layout.json`,
and with `demo`: `demo/original-<k>.png`, `demo/before-<k>.png`, `demo/after-<k>.png`, `demo/deck.de.pptx`,
`demo/layout-report.json`, `demo/summary.txt`.
No new commit after ~20 min = the run failed before the end (missing secret, invalid `run.json`, key found in an
output): the CI status of the push shows on the branch (public repo: `GET /repos/ArvtekEarn/lingoffice/actions/runs?branch=nebius-run/full-1`
works without a token). To run again, push another commit to the branch or a new `nebius-run/...` branch.

## B. Start it by hand (account owner)

GitHub → ArvtekEarn/lingoffice → Actions → **nebius real run** → Run workflow → branch `nebius-integration`, fill
models / pairs / limit, tick "check_layout" and "demo" → Run. Results: the run's artifact `nebius-real-run-<n>`
(not committed back).

## C. On a computer with the key (no GitHub)

```
pip install .
export NEBIUS_API_KEY=...        # typed in the terminal, never saved in a file
lingoffice --provider nebius --list-models
lingoffice demo/deck.en.pptx --to de --from en --provider nebius --check-layout --layout-dpi 110 --layout-images demo/out --layout-report demo/out/layout-report.json --out demo/out/deck.de.pptx
python tools/bench_nebius.py --pairs en-de,fr-en --limit 1 --check-layout --outdir bench-out
```

The layout check needs LibreOffice and poppler (`apt install libreoffice-impress libreoffice-writer poppler-utils`,
or `brew install --cask libreoffice && brew install poppler`).
