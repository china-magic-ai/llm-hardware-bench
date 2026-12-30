# llm-hardware-bench · Crowdsourced Local LLM Hardware Benchmark

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Pages](https://img.shields.io/badge/dashboard-online-brightgreen.svg)](https://china-magic-ai.github.io/llm-hardware-bench/)
[![Validate](https://github.com/china-magic-ai/llm-hardware-bench/actions/workflows/validate-submission.yml/badge.svg)](https://github.com/china-magic-ai/llm-hardware-bench/actions/workflows/validate-submission.yml)
[![Release](https://img.shields.io/github/v/release/china-magic-ai/llm-hardware-bench?display_name=tag)](https://github.com/china-magic-ai/llm-hardware-bench/releases/latest)
[![Stars](https://img.shields.io/github/stars/china-magic-ai/llm-hardware-bench?style=social)](https://github.com/china-magic-ai/llm-hardware-bench/stargazers)

**English** | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

> *Which local LLM actually fits my hardware, how fast does it run, and is it worth the money?*
> Measure your own machine in one command, then contribute the result to a public, comparable leaderboard.

## What it does

- **One-command local benchmark**: auto-detects CPU / GPU / VRAM / RAM / driver, measures streaming `tok/s`, TTFT and prompt-processing speed, computes cost-effectiveness against `prices.csv`, and generates `report.html` with comparison tables and growth curves.
- **Crowdsourced leaderboard**: `Issue/PR form → JSON submission → GitHub Actions validation & aggregation → GitHub Pages dashboard`, making real results comparable across the same GPU, model and quantization.
- **Three provenance tiers**: `measured` (local evidence) / `community` (self-reported) / `estimated` (extrapolated). Color-coded badges on the dashboard; `estimated` rows are hidden by default and excluded from rankings.

## Preview

**Crowdsourced leaderboard** — provenance badges, filters and same-config ranking:

![Crowdsourced leaderboard](assets/leaderboard.png)

**Local benchmark report** — run details, growth curves and cost-effectiveness ranking:

![Local benchmark report](assets/report.png)

**Benchmark Market (local console)** — similarity-ranked results, optimization hints and one-click upload:

![Benchmark Market](assets/market.png)

> Screenshots currently show the Chinese UI; the underlying metrics and workflow are language-independent.

## Benchmark Market: see what others get, upload yours in one click

Double-click `start_panel.bat` to open the local console, then switch to the **Benchmark Market** tab (or open `http://127.0.0.1:8010/#market`):

- **Similar hardware first**: reads your local GPU / VRAM / RAM / CPU and ranks results by configuration similarity, labeled `Same config` / `Similar` / `Other`. You can also switch to the full cross-hardware leaderboard.
- **Optimization hints**: compares samples on similar setups to surface software gains (same GPU + model + quantization speed gaps: KV cache precision, MTP, driver, build), hardware upgrade gains (VRAM / RAM tiers) and quantization trade-offs.
- **One-click upload**: pick a local run → strips `hostname`, absolute model paths and per-question outputs → cross-validates the numbers → opens a PR via the GitHub API (store your token in `.secrets/github_token`, gitignored). Without a token, it falls back to generating the submission file for a manual PR or Issue form.
- **Data source**: fetches `leaderboard.json` from Pages first, falling back to the local aggregated leaderboard when offline; provenance tiers match the Pages dashboard.

## Quick start (local benchmark)

Start any local OpenAI-compatible model server (llama.cpp / Ollama / vLLM / Strata, default `http://127.0.0.1:8080/v1`), then:

```bash
python scripts/run_all.py --label "after 32GB RAM upgrade"   # hardware → speed → archive → report
python scripts/run_all.py --hw-only                          # hardware only, no model needed
```

Or double-click `start_panel.bat` and open `http://127.0.0.1:8010/` to pick a model in the browser and click **Start**.
Set the `LLM_DIR` environment variable to point to your model directory (defaults to `llm/` at the repo root); see [SKILL.md](SKILL.md) (Chinese).

> **About the accuracy question set**: this repository does not bundle evaluation questions. Upstream C-Eval / CMMLU are licensed under CC BY-NC-SA 4.0 (non-commercial), so they are not distributed alongside MIT-licensed code. If you want accuracy testing, prepare `questions.json` yourself in compliance with the upstream license and use `scripts/bench_acc.py`. Speed testing and the crowdsourced dashboard work without it.

## Submit your result

**Fastest way (no Git required):** [fill in the benchmark submission form](https://github.com/china-magic-ai/llm-hardware-bench/issues/new?template=benchmark-submission.yml) — a validated PR is created automatically for maintainer review.

Or generate an evidence-backed `measured` submission from a local run:

```bash
# 1) Generate a measured submission from a real local run (hostname and other private fields stripped)
python scripts/submit_benchmark.py --from-run <run_id> --submit-by "your-handle"
# 2) Validate schema / evidence / privacy
python scripts/validate_submission.py
# 3) Open a PR, or fill in the "Submit local LLM benchmark" Issue form on GitHub
```

Once merged into `main`, GitHub Actions automatically validates and generates:

- `community/leaderboard.csv` / `community/leaderboard.json`
- `docs/index.html` (Pages dashboard with provenance / GPU / model / quantization filters and same-config ranking)

Provenance tier definitions, field schema and contribution licensing are in [CONTRIBUTING.md](CONTRIBUTING.md) (Chinese); see [community/examples/](community/examples/) for samples.

## License & contribution grant

Released under the [MIT License](LICENSE). By submitting data via Issue or PR, contributors confirm they have the right to publish it under MIT.
Please append `Signed-off-by: Name <email>` to your PR description to establish a traceable grant chain for future commercialization and due diligence.

## Contact & collaboration

Open to open-source collaboration, hardware benchmark data, AI all-in-one appliance / industry solutions, and investment conversations:

- **WeChat / WhatsApp**: `15588605664`
- **Questions, ideas & benchmark discussions**: [GitHub Discussions](https://github.com/china-magic-ai/llm-hardware-bench/discussions)

> When reaching out about business or technical cooperation, please briefly describe your use case so we can respond efficiently.
