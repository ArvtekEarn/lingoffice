# lingoffice on Nebius Token Factory: benchmark

> **Sample only: produced offline with the fake backend (ROT13 instead of a translation).** The numbers show the format, not model quality. Real results come from the manual `nebius-real-run` workflow.

Runs: 36 · mode: fake · dates: 2026-12-20 to 2026-12-20 · 1 page = 1,500 source characters

Columns: **Formatting kept** = translated paragraphs whose inline formatting (bold, links, fields) survived · **Untranslated** = left untranslated by lingoffice + came back unchanged or still in the source language (stopword heuristic) · **XML nodes changed** = element count difference between source and output over the translated parts (should be 0) · **Tokens** from the API usage field · **Cost/page** from `tools/nebius_prices.json` (n/a until the prices are filled in).

## By model

| Model | Runs | Paragraphs | Formatting kept | Untranslated | XML nodes changed | Tokens in / out | Requests | Time (s) | Cost/page (USD) |
|---|---|---|---|---|---|---|---|---|---|
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | 9 | 505 | 100.0 % | 0 + 0 | 0 | 6,330 / 6,341 | 23 | 0.1 | n/a |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | 9 | 505 | 100.0 % | 0 + 0 | 0 | 6,221 / 6,263 | 20 | 0.1 | n/a |
| `zai-org/GLM-5.3-Flash` | 9 | 505 | 100.0 % | 0 + 0 | 0 | 6,301 / 6,283 | 24 | 0.1 | n/a |
| `nvidia/Nemotron-3_5-Lightning` | 9 | 505 | 100.0 % | 0 + 0 | 0 | 6,488 / 6,458 | 34 | 0.1 | n/a |

## By model and language pair

| Model | Pair | Runs | Paragraphs | Formatting kept | Untranslated | XML nodes changed | Tokens in / out | Requests | Time (s) | Cost/page (USD) |
|---|---|---|---|---|---|---|---|---|---|---|
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | EN→DE | 3 | 39 | 100.0 % | 0 + 0 | 0 | 463 / 459 | 4 | 0.0 | n/a |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | EN→FR | 3 | 39 | 100.0 % | 0 + 0 | 0 | 448 / 457 | 3 | 0.0 | n/a |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | FR→EN | 1 | 31 | 100.0 % | 0 + 0 | 0 | 977 / 988 | 2 | 0.0 | n/a |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | IT→EN | 1 | 83 | 100.0 % | 0 + 0 | 0 | 749 / 739 | 4 | 0.0 | n/a |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | NL→EN | 1 | 313 | 100.0 % | 0 + 0 | 0 | 3,693 / 3,698 | 10 | 0.1 | n/a |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | EN→DE | 3 | 39 | 100.0 % | 0 + 0 | 0 | 470 / 483 | 4 | 0.0 | n/a |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | EN→FR | 3 | 39 | 100.0 % | 0 + 0 | 0 | 448 / 457 | 3 | 0.0 | n/a |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | FR→EN | 1 | 31 | 100.0 % | 0 + 0 | 0 | 938 / 934 | 1 | 0.0 | n/a |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | IT→EN | 1 | 83 | 100.0 % | 0 + 0 | 0 | 687 / 694 | 3 | 0.0 | n/a |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | NL→EN | 1 | 313 | 100.0 % | 0 + 0 | 0 | 3,678 / 3,695 | 9 | 0.1 | n/a |
| `zai-org/GLM-5.3-Flash` | EN→DE | 3 | 39 | 100.0 % | 0 + 0 | 0 | 464 / 471 | 4 | 0.0 | n/a |
| `zai-org/GLM-5.3-Flash` | EN→FR | 3 | 39 | 100.0 % | 0 + 0 | 0 | 448 / 458 | 3 | 0.0 | n/a |
| `zai-org/GLM-5.3-Flash` | FR→EN | 1 | 31 | 100.0 % | 0 + 0 | 0 | 972 / 957 | 2 | 0.0 | n/a |
| `zai-org/GLM-5.3-Flash` | IT→EN | 1 | 83 | 100.0 % | 0 + 0 | 0 | 679 / 680 | 2 | 0.0 | n/a |
| `zai-org/GLM-5.3-Flash` | NL→EN | 1 | 313 | 100.0 % | 0 + 0 | 0 | 3,738 / 3,717 | 13 | 0.1 | n/a |
| `nvidia/Nemotron-3_5-Lightning` | EN→DE | 3 | 39 | 100.0 % | 0 + 0 | 0 | 501 / 508 | 5 | 0.0 | n/a |
| `nvidia/Nemotron-3_5-Lightning` | EN→FR | 3 | 39 | 100.0 % | 0 + 0 | 0 | 500 / 504 | 6 | 0.0 | n/a |
| `nvidia/Nemotron-3_5-Lightning` | FR→EN | 1 | 31 | 100.0 % | 0 + 0 | 0 | 976 / 963 | 3 | 0.0 | n/a |
| `nvidia/Nemotron-3_5-Lightning` | IT→EN | 1 | 83 | 100.0 % | 0 + 0 | 0 | 705 / 703 | 4 | 0.0 | n/a |
| `nvidia/Nemotron-3_5-Lightning` | NL→EN | 1 | 313 | 100.0 % | 0 + 0 | 0 | 3,806 / 3,780 | 16 | 0.1 | n/a |

## Every run

| Model | Pair | File | Paragraphs | Formatting kept | Untranslated | XML nodes changed | Tokens in / out | Time (s) | Cost/page (USD) | Note |
|---|---|---|---|---|---|---|---|---|---|---|
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | EN→DE | synthetic.docx | 18 | 100.0 % | 0 + 0 | 0 | 248 / 251 | 0.0 | n/a | |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | EN→DE | synthetic.pptx | 13 | 100.0 % | 0 + 0 | 0 | 150 / 140 | 0.0 | n/a | |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | EN→DE | synthetic.xlsx | 8 | 100.0 % | 0 + 0 | 0 | 65 / 68 | 0.0 | n/a | |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | EN→FR | synthetic.docx | 18 | 100.0 % | 0 + 0 | 0 | 248 / 251 | 0.0 | n/a | |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | EN→FR | synthetic.pptx | 13 | 100.0 % | 0 + 0 | 0 | 135 / 138 | 0.0 | n/a | |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | EN→FR | synthetic.xlsx | 8 | 100.0 % | 0 + 0 | 0 | 65 / 68 | 0.0 | n/a | |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | FR→EN | fr.docx | 31 | 100.0 % | 0 + 0 | 0 | 977 / 988 | 0.0 | n/a | |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | IT→EN | it.docx | 83 | 100.0 % | 0 + 0 | 0 | 749 / 739 | 0.0 | n/a | |
| `Qwen/Qwen3-30B-A3B-Instruct-2507` | NL→EN | nl.docx | 313 | 100.0 % | 0 + 0 | 0 | 3,693 / 3,698 | 0.1 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | EN→DE | synthetic.docx | 18 | 100.0 % | 0 + 0 | 0 | 270 / 277 | 0.0 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | EN→DE | synthetic.pptx | 13 | 100.0 % | 0 + 0 | 0 | 135 / 138 | 0.0 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | EN→DE | synthetic.xlsx | 8 | 100.0 % | 0 + 0 | 0 | 65 / 68 | 0.0 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | EN→FR | synthetic.docx | 18 | 100.0 % | 0 + 0 | 0 | 248 / 251 | 0.0 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | EN→FR | synthetic.pptx | 13 | 100.0 % | 0 + 0 | 0 | 135 / 138 | 0.0 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | EN→FR | synthetic.xlsx | 8 | 100.0 % | 0 + 0 | 0 | 65 / 68 | 0.0 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | FR→EN | fr.docx | 31 | 100.0 % | 0 + 0 | 0 | 938 / 934 | 0.0 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | IT→EN | it.docx | 83 | 100.0 % | 0 + 0 | 0 | 687 / 694 | 0.0 | n/a | |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | NL→EN | nl.docx | 313 | 100.0 % | 0 + 0 | 0 | 3,678 / 3,695 | 0.1 | n/a | |
| `zai-org/GLM-5.3-Flash` | EN→DE | synthetic.docx | 18 | 100.0 % | 0 + 0 | 0 | 248 / 251 | 0.0 | n/a | |
| `zai-org/GLM-5.3-Flash` | EN→DE | synthetic.pptx | 13 | 100.0 % | 0 + 0 | 0 | 151 / 152 | 0.0 | n/a | |
| `zai-org/GLM-5.3-Flash` | EN→DE | synthetic.xlsx | 8 | 100.0 % | 0 + 0 | 0 | 65 / 68 | 0.0 | n/a | |
| `zai-org/GLM-5.3-Flash` | EN→FR | synthetic.docx | 18 | 100.0 % | 0 + 0 | 0 | 248 / 251 | 0.0 | n/a | |
| `zai-org/GLM-5.3-Flash` | EN→FR | synthetic.pptx | 13 | 100.0 % | 0 + 0 | 0 | 135 / 142 | 0.0 | n/a | |
| `zai-org/GLM-5.3-Flash` | EN→FR | synthetic.xlsx | 8 | 100.0 % | 0 + 0 | 0 | 65 / 65 | 0.0 | n/a | |
| `zai-org/GLM-5.3-Flash` | FR→EN | fr.docx | 31 | 100.0 % | 0 + 0 | 0 | 972 / 957 | 0.0 | n/a | |
| `zai-org/GLM-5.3-Flash` | IT→EN | it.docx | 83 | 100.0 % | 0 + 0 | 0 | 679 / 680 | 0.0 | n/a | |
| `zai-org/GLM-5.3-Flash` | NL→EN | nl.docx | 313 | 100.0 % | 0 + 0 | 0 | 3,738 / 3,717 | 0.1 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | EN→DE | synthetic.docx | 18 | 100.0 % | 0 + 0 | 0 | 301 / 302 | 0.0 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | EN→DE | synthetic.pptx | 13 | 100.0 % | 0 + 0 | 0 | 135 / 138 | 0.0 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | EN→DE | synthetic.xlsx | 8 | 100.0 % | 0 + 0 | 0 | 65 / 68 | 0.0 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | EN→FR | synthetic.docx | 18 | 100.0 % | 0 + 0 | 0 | 263 / 260 | 0.0 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | EN→FR | synthetic.pptx | 13 | 100.0 % | 0 + 0 | 0 | 155 / 162 | 0.0 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | EN→FR | synthetic.xlsx | 8 | 100.0 % | 0 + 0 | 0 | 82 / 82 | 0.0 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | FR→EN | fr.docx | 31 | 100.0 % | 0 + 0 | 0 | 976 / 963 | 0.0 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | IT→EN | it.docx | 83 | 100.0 % | 0 + 0 | 0 | 705 / 703 | 0.0 | n/a | |
| `nvidia/Nemotron-3_5-Lightning` | NL→EN | nl.docx | 313 | 100.0 % | 0 + 0 | 0 | 3,806 / 3,780 | 0.1 | n/a | |

Test files: openly licensed EU public-sector documents, see `tests/fixtures/SOURCES.md`. Raw runs: `runs.jsonl` (one JSON object per run). Script: `tools/bench_nebius.py`.
