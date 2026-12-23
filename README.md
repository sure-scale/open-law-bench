# Open Legal Agent Bench

An independent, auditable, open-source community fork of Harvey AI's **Legal Agent Benchmark** (`harveyai/harvey-labs`, MIT License), incorporating repaired evaluation/extraction infrastructure, primary-source-verified task and rubric fixes, and the two public MIT-licensed sample tasks from `harveyai/legalagentbenchmark-2.0`.

> **Attribution & Non-Affiliation:** Built on [`harveyai/harvey-labs`](https://github.com/harveyai/harvey-labs) (`v1.5.0`, Copyright (c) 2026 Harvey AI, MIT License) and the two public sample tasks from [`harveyai/legalagentbenchmark-2.0`](https://huggingface.co/datasets/harveyai/legalagentbenchmark-2.0) (Copyright (c) 2026 Harvey AI, MIT License). Open Legal Agent Bench is an **independent community-maintained fork** and is not affiliated with, sponsored by, or endorsed by Harvey AI or the official private LAB 2.0 leaderboard. See [LICENSE](LICENSE) and [tasks/lab2-samples/ATTRIBUTION.md](tasks/lab2-samples/ATTRIBUTION.md).

## Why This Fork Exists

Upstream `harveyai/harvey-labs` is an invaluable open legal benchmark, but many community bugfixes, extraction repairs, and rubric audits remained unmerged alongside `v1.5.0`. This fork integrates sound, verified fixes while preserving full upstream commit authorship, keeping harness/grader changes strictly separated from dataset changes, and maintaining an audited `verified-v1` subset.

- **`v0.1.0-harness`** — Harness, grader, extraction, security, and reporting repairs (zero edits under `tasks/`).
- **`v0.2.0-verified`** — Primary-source-audited task/rubric fixes, the 2 public MIT-licensed LAB 2.0 sample tasks, and the `tasks/verified-v1.json` manifest (22 tasks across 17 practice areas).

## Key Harness, Grader & Reporting Improvements

- **Word, Excel & email extraction fidelity:** Preserves leading `Title`, `Subtitle`, `Author`, `Date`, and `Abstract` paragraphs (including stacked repeats), tracked changes missing `w:id`/`w:author`, and materialized Word `w:numPr` auto-numbering (PR #264, Issue #258, Issue #210) in both the host grader (`scoring.py`) and the in-sandbox parser (`parse_doc.py`). Appends Word header, footer, and VML watermark text (PR #212). Recovers uncached `.xlsx` formula values/expressions and cell notes via shared `extract_xlsx_text`. Reads multipart `.eml` files via Python stdlib `email` (rendering headers, body, nested `message/rfc822` forwards, and an `[Attachments]` manifest without base64 noise on the 33 multipart LAB 2.0 emails while keeping all 5,783 single-part LAB 1.0 emails byte-identical). Repaired all 9 malformed Office XML files across the full 54,305-file corpus (7 from PR #203 plus 2 in `draft-asset-purchase-agreement/scenario-01`).
- **Security:** Blocks host-side grader symlink traversal escaping `output/` across all 5 discovery/read/preview sites (PR #247).
- **Deliverable matching & provenance:** Reserves exact filename matches before fallback matching (PR #237), preserves nested output-relative POSIX paths (PR #88), records `deliverable_matches` provenance in `scores.json` (PR #211), surfaces per-model exact-vs-fuzzy deliverable match shares in `compare.py` leaderboards and per-run HTML reports, and routes LLM deliverable matching through the configured `judge.adapter` with `remaining_files` enforcement (PR #116).
- **Judge cost, tie-breaking & adapter robustness:** Cuts judge API cost with Anthropic ephemeral prompt caching on the shared task + deliverable prefix, warm-first scheduling per deliverable set, and once-per-run deliverable extraction (verdict inputs unchanged). Adds an opt-in `--tiebreaker MODEL` judge in `run_eval` and `sweep` that grades only disputed criteria in dual-judge runs and records a 2-of-3 majority summary in `scores_dual.json` without altering dual fields. Runs `Judge` through any `ModelAdapter` with thread-safe `JudgeUsage` (PR #263), reports `cached_input_tokens` across adapters (PR #262), accepts `provider/model` judge IDs and strips `additionalProperties` for Gemini schemas (PR #100 / Issue #104), fixes brace-in-string JSON parsing via `raw_decode` (PR #137 / Issue #136), and retries responses lacking a valid `pass`/`fail` verdict (PR #230).
- **Harness, sandbox & custom models:** Counts only normalized task documents in `documents_read` (PR #221), rejects empty `old_string` in `edit` (PR #233), records Gemini/Mistral/OpenAI-compatible context overflows (PR #232), hardens `write` path/extension/chunk handling (PR #87), supports `LAB_CONTAINER_RUNTIME=docker` alongside `podman` (PR #229), supports `LAB_SANDBOX_REMOTE_IMAGE` (e.g. `local` to skip pulling and build from `lab_core/sandbox/Dockerfile`), bind-mounts `parse_doc.py` read-only onto `/usr/local/bin/parse-doc:ro`, supports custom/local models (`sweep --custom-model PROVIDER/MODEL[:EFFORT]`, `compare --allow-unknown-models`, `LAB_MODEL_PRICING`), and ships `lab-*` CLI entry points (`lab-run`, `lab-eval`, `lab-report`, `lab-compare`, `lab-sweep`, `lab-tasks`, `lab-describe`, `lab-lint-rubrics`).
- **Reporting, QA & sweep accuracy:** Reports Near-Pass Rates (`≤1` and `≤2` missed criteria) and explicit macro vs. micro aggregation labels on leaderboard tables and chart axes. Ships `lab-lint-rubrics` (`lab_core.utils.lint_rubrics`) for strict rubric structure validation (`C-NNN` IDs, unique IDs, `PASS if`/`FAIL` clauses) on `verified-v1` and warning-only triage across the full corpus. Quarantines irreconcilable tasks in `tasks/quarantined-v1.json` (skipped in multi-task sweeps unless `--include-quarantined`). Validates judge identity, tie-breaker identity, and `n_grading_errors == 0` in `sweep --eval-only` (Issue #246), adds a unified `--verified` leaderboard dashboard (`results/comparisons/_verified/comparison.html`), passes scoped comparisons and propagates failures (PR #214 / Issue #141), distinguishes unscored tasks (`—`) from measured `0.00` scores in `task_heatmap` (Issue #260), fixes global rubric Pareto y-axis (`criterion_pass_rate`, PR #89) and all-pass labels (PR #227), preserves sub-cent costs (PR #223) and unrounded ranking precision (PR #226), distinguishes custom dual-judge panels (PR #224), hides agreement bars for single-judge rows (PR #225), and excludes `output/`/`workspace/` from score discovery (PR #228).

## Benchmark & Score Comparability

Scores from **Open Legal Agent Bench**, upstream **Harvey LAB (`v1.5.0`)**, and **Artificial Analysis Harvey LAB-AA (`v1.0` / `v1.1`)** are **not directly interchangeable**:

| Benchmark | Task Scope | Grading & Aggregation | Key Differences |
| --- | --- | --- | --- |
| **Open Legal Agent Bench (this fork)** | Public 2,012-task corpus + 22-task `verified-v1` subset (incl. 2 public LAB 2.0 samples); `quarantined-v1.json` skipped in multi-task sweeps | Single-judge or dual-judge (optional `--tiebreaker`); macro all-pass headline, micro criterion pass rate, Near-Pass (`≤1`, `≤2` misses) | Repaired `.docx`/`.xlsx`/`.eml` extraction (`w:numPr`, uncached formulas, multipart mail), symlink safety, exact-first deliverable matching with provenance, audited task/rubric fixes |
| **Upstream Harvey LAB (`v1.5.0`)** | Public LAB 1.0 corpus (unpatched tasks & extraction) | Single-judge or dual-judge; all-pass headline | Lacks this fork's extraction, symlink, deliverable-matching, verdict-validation, and primary-source rubric repairs |
| **Artificial Analysis LAB-AA (`v1.0` / `v1.1`)** | Harvey's private 120-task v1.1.0 subset across 24 areas | 3-judge panel with fractional criterion credit; **v1.1** adds a two-stage lister→skeptic Hallucination-Gated All-Pass headline | Exact filenames required (no fuzzy matching), full task instructions in judge context, Stirrup harness (no skills, compaction, temp `0.6` for reasoning models); AA also notes v1.1 is not comparable to v1.0 or Harvey's numbers |

Even within this fork, scores produced across commits that modify `CHANGELOG.md` (harness, extraction, grading, or listed tasks) are not directly comparable. Check `git log --oneline <commit-A>..<commit-B> -- CHANGELOG.md` before comparing runs.

## Task Corpus: `verified-v1` vs. Full Corpus & LAB 2.0 Samples

| Subset | Tasks | Status |
| --- | ---: | --- |
| **`tasks/verified-v1.json`** (`--verified`) | **22** across 17 practice areas | Audited against primary matter documents and governing legal authority, including the 2 MIT-licensed LAB 2.0 sample tasks. |
| **Full `tasks/` corpus** | **2,012** across 28 top-level areas | Retained for backward compatibility; unaudited remainder is reviewed incrementally. |

**LAB 2.0 Coverage (Transparent Scope):**
- Included (MIT-licensed, converted to `lab-core` schema, all 121 documents XML- and extraction-verified):
  - `lab2-samples/litigation-sample` — *Draft Witness Interview Outline* (67 matter docs, 68 criteria)
  - `lab2-samples/transactional-sample` — *Draft Disclosure Schedules* (54 matter docs, 44 criteria)
- **Not included (private to Harvey AI):** The remaining 98 LAB 2.0 tasks, lawyer-calibrated Generative Reward Models (GRMs) used for pairwise Elo scoring, and the Parallel Lookback snapshotted web-search tool.

**Known Quarantined Upstream Task (`tasks/quarantined-v1.json`):**
- `employment-labor/identify-issues-in-warn-act-notice` (Issue #255) is **excluded from `verified-v1.json`** and listed in `tasks/quarantined-v1.json` (skipped automatically in multi-task sweeps unless `--include-quarantined` is passed; direct task selection runs with a warning): forensic git-history inspection confirmed its Greenbriar Healthcare documents never existed upstream and `documents/` commingles two unrelated manufacturing companies (with an empty Ridgeline headcount roster). See [HANDOFF.md](HANDOFF.md) for full details.

## Quickstart

### Prerequisites
- Python 3.12 or 3.13 and [`uv`](https://docs.astral.sh/uv/)
- `pandoc` 3.5+ (`brew install pandoc` on macOS, or `sudo sh lab_core/sandbox/install_pandoc.sh` on Linux)
- `podman` (default) or Docker (`export LAB_CONTAINER_RUNTIME=docker`). Set `LAB_SANDBOX_REMOTE_IMAGE=local` to skip pulling the upstream GHCR image and build directly from `lab_core/sandbox/Dockerfile`; either way, `lab_core/sandbox/parsers/parse_doc.py` is bind-mounted read-only at `/usr/local/bin/parse-doc`.

### Setup & Explore Tasks

```bash
uv sync --locked
```

*(Upstream `harveyai/harvey-labs` also publishes an unmodified `lab-core` wheel at `https://github.com/harveyai/harvey-labs/releases/download/v1.5.0/lab_core-1.5.0-py3-none-any.whl`; use `uv sync --locked` from this checkout to get this fork's repaired harness and grader.)*

```bash
# List the 22 primary-source-verified tasks (including LAB 2.0 samples)
uv run --no-sync python -m lab_core.utils.list_tasks --verified

# List only the 2 LAB 2.0 public sample tasks
uv run --no-sync python -m lab_core.utils.list_tasks --area lab2-samples

# Inspect a task's instructions, document count, and rubric summary
uv run --no-sync python -m lab_core.utils.describe_task lab2-samples/litigation-sample
```

### Run, Evaluate, Sweep, and Compare

```bash
# Run a single task (requires provider API key in environment or .env)
# Console entry points (lab-run, lab-eval, lab-sweep, lab-compare, lab-tasks,
# lab-describe, lab-report, lab-lint-rubrics) are also installed in the venv.
uv run --no-sync lab-run \
  --model anthropic/claude-haiku-4-5-20251001 \
  --task lab2-samples/transactional-sample \
  --max-turns 40

# Score a completed run (single judge, dual-judge pair, or opt-in --tiebreaker)
uv run --no-sync lab-eval \
  --run-id <run-id> \
  --task lab2-samples/transactional-sample \
  --judges anthropic/claude-sonnet-4-6 openai/gpt-5.5 \
  --tiebreaker google/gemini-3.1-pro-preview

# Preview or run a sweep over verified-v1 (including custom/local models)
uv run --no-sync lab-sweep --verified --models sonnet --dry-run
uv run --no-sync lab-sweep --verified --custom-model openrouter/moonshotai/kimi-k2.6 --dry-run

# Generate a unified verified-v1 leaderboard or a scoped comparison dashboard
uv run --no-sync lab-compare --verified
uv run --no-sync lab-compare --area lab2-samples --allow-unknown-models

# Lint rubric structure (strict on verified-v1; warning-only triage across full corpus)
uv run --no-sync lab-lint-rubrics --verified
uv run --no-sync lab-lint-rubrics --all
```

### Verification Checks

```bash
uv run --no-sync ruff check .
uv run --no-sync ty check
uv run --no-sync pytest tests/ -q
uv build --wheel && uv run --no-sync python scripts/check_wheel.py dist/lab_core-*.whl
```

## Documentation

- [docs/pr-triage.md](docs/pr-triage.md) — Triage table covering all 59 upstream open PRs (`MERGE`, `ADAPT`, `DEFER`, `SKIP`) and Phase 2 verification notes.
- [CHANGELOG.md](CHANGELOG.md) — Score-impact changelog across `harness`, `grading`, `dataset`, `adapter`, and `reporting`.
- [CONTRIBUTING.md](CONTRIBUTING.md) — Evidence-backed review bar, neutrality rules, Office document integrity checks, and test gates.
- [HANDOFF.md](HANDOFF.md) — Release snapshot, tags, contributor credits, open-issue status, and publish checklist.
- [docs/architecture.md](docs/architecture.md), [docs/eval-strategies.md](docs/eval-strategies.md), [docs/tutorial.md](docs/tutorial.md) — Core architecture and usage guides.
