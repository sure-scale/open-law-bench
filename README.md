# OpenLawBench

OpenLawBench is an open benchmark for testing AI agents on realistic, multi-document legal work across transactional, regulatory, and litigation practice areas.

Harvey AI generously open-sourced 2,010 legal tasks and an evaluation harness under the MIT License in [`harveyai/harvey-labs`](https://github.com/harveyai/harvey-labs) (`v1.5.0`), along with two public sample tasks from [`harveyai/legalagentbenchmark-2.0`](https://huggingface.co/datasets/harveyai/legalagentbenchmark-2.0). OpenLawBench builds on that foundation—merging and adapting 36 open community PRs (with original git authorship preserved), fixing document parsers that were dropping Word, Excel, and email text, auditing tasks against their source files and cited law, and moving leaderboards to one clean 0–100% score.

> **Credit & Independence:** OpenLawBench is maintained by [SureScale](https://github.com/sure-scale) on top of [`harveyai/harvey-labs`](https://github.com/harveyai/harvey-labs) (`v1.5.0`, Copyright (c) 2026 Harvey AI, MIT License), the two public sample tasks from [`harveyai/legalagentbenchmark-2.0`](https://huggingface.co/datasets/harveyai/legalagentbenchmark-2.0) (MIT License), and contributions from 17 upstream and community authors. It is an independent open-source project and is not affiliated with or endorsed by Harvey AI or Artificial Analysis. See [LICENSE](LICENSE) and [tasks/lab2-samples/ATTRIBUTION.md](tasks/lab2-samples/ATTRIBUTION.md).

---

## Why We Created This Fork

While running evaluations on `harvey-labs` `v1.5.0` and reviewing its open issues and 59 unmerged pull requests, we kept hitting four practical problems:

1. **Binary all-pass scoring hid real differences between models.** Tasks in this dataset average about 56 pass/fail criteria (and some have over 90). Under binary all-pass grading, a model that passed **59 out of 60** criteria scored **`0.00`**—the exact same score as an agent that crashed on turn 1. Even small judge noise (2–3% per criterion) compounded across 56 criteria ($0.97^{56} \approx 18\%$). Human lawyers make minor mistakes too, and a review memo that nails 59 of 60 points is very different from an empty file.
2. **File parsers were dropping important text before the agent or judge ever saw it.** The Word, Excel, and email readers stripped Word's automatic clause numbering (`ARTICLE I`, `Section 1.1`), dropped Word `Title`/`Subtitle` paragraphs and headers/footers, missed Excel formulas that lacked cached values, and either failed on multipart `.eml` emails or flooded context windows with raw base64 attachments.
3. **Several tasks and rubrics disagreed with their own matter files or cited outdated law.** Community contributors had already found and fixed many of these—including wrong spreadsheet totals, withdrawn EU proposals, updated merger guidelines, and one task whose referenced company files were never committed—but those fixes remained unmerged upstream.
4. **Newer legal leaderboards are closed.** Harvey's LAB 2.0 (98 of 100 tasks private) and Artificial Analysis's LAB-AA (120 private tasks) cannot be inspected line by line or run locally against your own models and prompts. We wanted an open benchmark anyone can audit and run against frontier APIs, OpenRouter, or local vLLM/SGLang servers.

---

## Everything Improved Since Harvey Labs (`v1.5.0`)

### 1. Scoring, Leaderboards, and the Decisions Register
- **One clean continuous headline score:** Each task now scores `n_passed / n_criteria` (`0.0–1.0`). Multi-task leaderboards rank models by **Macro Criterion Score** (`Score (macro)`), which averages across tasks so a 90-criterion task does not drown out a 30-criterion task. There are no post-hoc adjustments to the leaderboard score.
- **Strict completion bars kept side-by-side:** Leaderboards still show **`All-pass (macro)`** (100% of criteria passed), **`≤1 Miss`**, **`≤2 Miss`**, and **`Passed (micro)`** (total criteria passed / total graded), plus cost and latency Pareto charts (PR #89, PR #223–#227).
- **Decisions Register for missed criteria (`output/decisions_register.md`):** Legal work involves judgment calls when documents conflict or an argument cuts both ways. Agents can log deliberate legal or drafting choices in `output/decisions_register.md`, citing the specific documents or authority they weighed and why they took that path. The grader keeps this file out of deliverable matching and primary grading, so it **never** changes a `pass`/`fail` verdict or the leaderboard score. When a criterion fails, the judge checks the register in a second step and labels the miss in `scores.json` and `report.html` as **`considered_justified`**, **`considered_unjustified`**, or **`unconsidered`**—helping human reviewers separate blind spots from reasoned legal calls.
- **Optional third-judge tie-breaker (`--tiebreaker MODEL`):** On dual-judge runs, you can pass a third judge model to grade only the criteria where the two panel judges disagreed. If they already agree on every criterion, the third judge is not called.
- **Cleaner dashboards and run discovery:** Leaderboards sort on unrounded scores (PR #226), show how often each model wrote the exact expected filename versus relying on fuzzy filename matching, mark unscored tasks as `—` instead of `0.00` on heatmaps (Issue #260), and ignore stray files under `output/` or `workspace/` when scanning `results/` (PR #228).

### 2. Word, Excel, and Email Reading
- **Word auto-numbered headings and clauses (`w:numPr`):** Both the host grader and the sandbox `parse-doc` script now write Word's automatic `ARTICLE I` / `Section 1.1` / `1.1(a)` numbers into the extracted text instead of losing numbering stored in `word/numbering.xml` (Issue #210).
- **Word titles, headers, footers, watermarks, and tracked changes:** Extraction keeps leading `Title`, `Subtitle`, `Author`, `Date`, and `Abstract` paragraphs (including stacked repeats), includes headers, footers, and VML watermarks (PR #212), and reads tracked changes even when Word omits optional author or date attributes (PR #264, Issue #258).
- **Excel formulas and cell notes:** Shared `.xlsx` extraction evaluates formulas when openpyxl workbooks lack cached values and preserves cell comments/notes and `=`-prefixed text in both the grader and sandbox `parse-doc`.
- **Multipart `.eml` emails:** The harness `read` tool parses MIME headers, plain/HTML bodies, and nested `message/rfc822` forwards cleanly, listing attachments by name instead of dumping raw base64 into the prompt. All 5,783 single-part LAB 1.0 `.eml` files read identically to before.
- **Fixed all 9 broken Office files in `tasks/`:** We checked all 54,305 files in the corpus and repaired all 9 Office archives with malformed XML (7 from PR #203 and 2 in `corporate-ma/draft-asset-purchase-agreement/scenario-01`).

### 3. Audited Tasks (`verified-v1`), LAB 2.0 Samples, and Quarantine
- **22 audited tasks in `tasks/verified-v1.json` (`--verified`):** We checked 20 LAB 1.0 tasks against their source documents and governing law, fixing spreadsheet formulas and cached totals, removing stray files from unrelated matters, reconciling conflicting entity names, and updating cited law—such as noting the October 2025 withdrawal of the EU AI Liability Directive proposal (`COM(2022) 496 final`) and applying the 2023 DOJ/FTC Merger Guidelines HHI thresholds (Issues #79, #115, #129, #152, #165, #191, #209, #245, #256; PRs #98, #198–#202, #206, #231, #239).
- **2 public LAB 2.0 sample tasks included:** We converted both MIT-licensed public tasks from `harveyai/legalagentbenchmark-2.0` into `tasks/lab2-samples/` and added them to `verified-v1`:
  - `lab2-samples/litigation-sample` — *Draft Witness Interview Outline* (67 documents, 68 criteria)
  - `lab2-samples/transactional-sample` — *Draft Disclosure Schedules* (54 documents, 44 criteria)
  *(Harvey's other 98 LAB 2.0 tasks, reward models, and web-search tool are private and are not part of this repository.)*
- **Quarantine list for broken tasks (`tasks/quarantined-v1.json`):** Multi-task sweeps automatically skip tasks whose source files are broken beyond repair without inventing new matter facts—starting with `employment-labor/identify-issues-in-warn-act-notice` (Issue #255), where git history confirmed the Greenbriar Healthcare documents named in the rubric never existed. Pass `--include-quarantined` to include quarantined tasks anyway.
- **Rubric linter (`lab-lint-rubrics`):** Checks tasks for `C-NNN` IDs, unique criterion IDs, and explicit `PASS if` / `FAIL` rules. All 22 `verified-v1` tasks (1,217 criteria) pass cleanly.

### 4. Faster, More Reliable Grading and File Safety
- **Prompt caching and single-pass file conversion:** The grader converts each deliverable to text once per run, marks the shared task-and-deliverable prefix for prompt caching, and grades one criterion per deliverable set first so parallel calls hit the warm cache.
- **Any model adapter can act as judge:** `Judge` runs through any `ModelAdapter` with thread-safe token and cached-token tracking (PR #262, PR #263), accepts `provider/model` names, strips `additionalProperties` for Gemini structured output (PR #100 / Issue #104), parses JSON safely when reasoning contains braces (PR #137 / Issue #136), retries missing verdicts (PR #230), and re-scores incomplete or mismatched judge files during `sweep --eval-only` (Issue #246).
- **Safer deliverable matching:** The grader blocks symlinks that escape `output/` across every file-discovery and preview path (PR #247), reserves exact filename matches before trying fuzzy matches (PR #237), preserves nested relative paths (PR #88), routes LLM filename fallback through the active judge adapter (PR #116), and records how each deliverable was matched in `scores.json` (PR #211).

### 5. Custom/Local Models, Docker Support, Harness Fixes, and CLI
- **Custom and local models:** Benchmark OpenRouter models or local vLLM, SGLang, and llama.cpp endpoints (`chat-completions/<model>`) using `lab-sweep --custom-model PROVIDER/MODEL[:EFFORT]`, `lab-compare --allow-unknown-models` (or `LAB_ALLOW_UNKNOWN_MODELS=1`), and `LAB_MODEL_PRICING`.
- **Docker and local sandbox builds:** Use Docker (`export LAB_CONTAINER_RUNTIME=docker`) or Podman (PR #229), set `LAB_SANDBOX_REMOTE_IMAGE=local` to build locally from `lab_core/sandbox/Dockerfile`, and get the updated `parse_doc.py` automatically via a read-only bind mount at `/usr/local/bin/parse-doc`.
- **Harness bug fixes:** Fixed `documents_read` counting across relative path forms (PR #221), rejected empty `old_string` edits (PR #233), hardened `write` path handling (PR #87), and recorded context-window overflows across providers (PR #232).
- **Installed `lab-*` commands:** Run `lab-run`, `lab-eval`, `lab-report`, `lab-compare`, `lab-sweep`, `lab-tasks`, `lab-describe`, and `lab-lint-rubrics` directly via `uv run`.

---

## Comparing Scores Across Benchmarks

Scores from **OpenLawBench**, upstream **Harvey Labs (`v1.5.0`)**, and **Artificial Analysis LAB-AA** measure different things and should not be mixed in the same table:

| Benchmark | Tasks | Headline Metric | Main Differences |
| --- | --- | --- | --- |
| **OpenLawBench (`sure-scale/open-law-bench`)** | 2,012 public tasks + 22-task audited `verified-v1` subset (incl. 2 public LAB 2.0 samples) | **Macro Criterion Score (0–100%)**, with `All-Pass`, `≤1 Miss`, `≤2 Miss`, and `Passed (micro)` alongside | One clean continuous score; fixed `.docx`/`.xlsx`/`.eml` parsers; audited `verified-v1` tasks; quarantined broken tasks; optional `--tiebreaker` and failure-only Decisions Register audit |
| **Upstream Harvey Labs (`v1.5.0`)** | 2,010 public LAB 1.0 tasks | **Binary All-Pass** (`1.0` only if every criterion passes, else `0.0`) | 59/60 scores `0.0`; unpatched document parsers, deliverable matching, and task rubrics |
| **Artificial Analysis LAB-AA (`v1.0` / `v1.1`)** | 120 private tasks across 24 areas | 3-judge panel; **v1.1** uses a two-stage **Hallucination-Gated All-Pass** headline | Private task set; requires exact deliverable filenames; passes full task instructions to judges; uses the Stirrup harness without file skills |

Within OpenLawBench, check `CHANGELOG.md` before comparing runs from different commits:

```bash
git log --oneline <commit-A>..<commit-B> -- CHANGELOG.md
```

---

## Quickstart

### Prerequisites
- Python 3.12 or 3.13 and [`uv`](https://docs.astral.sh/uv/)
- `pandoc` 3.5+ (`brew install pandoc` on macOS, or `sudo sh lab_core/sandbox/install_pandoc.sh` on Linux)
- Podman (default) or Docker (`export LAB_CONTAINER_RUNTIME=docker`). Set `LAB_SANDBOX_REMOTE_IMAGE=local` if you want to build the container locally from `lab_core/sandbox/Dockerfile` instead of pulling the prebuilt image.

### Install & Browse Tasks

```bash
git clone https://github.com/sure-scale/open-law-bench.git
cd open-law-bench
uv sync --locked
```

*(If you run your own harness and only need the Python package, you can install the release wheel directly with `uv pip install https://github.com/sure-scale/open-law-bench/releases/download/v1.6.0/lab_core-1.6.0-py3-none-any.whl` and point `LAB_ROOT` at a checkout containing `tasks/`.)*

```bash
# List the 22 audited verified-v1 tasks (includes the 2 public LAB 2.0 samples)
uv run --no-sync lab-tasks --verified

# List only the 2 LAB 2.0 sample tasks
uv run --no-sync lab-tasks --area lab2-samples

# View a task's prompt, document list, and rubric summary
uv run --no-sync lab-describe lab2-samples/litigation-sample
```

### Run, Grade, Sweep, and Compare

```bash
# Run an agent on one task (reads API keys from your environment or .env)
uv run --no-sync lab-run \
  --model anthropic/claude-haiku-4-5-20251001 \
  --task lab2-samples/transactional-sample \
  --max-turns 40

# Grade a completed run (single judge, dual judges, or dual + tie-breaker)
uv run --no-sync lab-eval \
  --run-id <run-id> \
  --task lab2-samples/transactional-sample \
  --judges anthropic/claude-sonnet-4-6 openai/gpt-5.5 \
  --tiebreaker google/gemini-3.1-pro-preview

# Preview a sweep over verified-v1 (built-in or custom/OpenRouter/local models)
uv run --no-sync lab-sweep --verified --models sonnet --dry-run
uv run --no-sync lab-sweep --verified --custom-model openrouter/moonshotai/kimi-k2.6 --dry-run

# Build the verified-v1 leaderboard or an area comparison report
uv run --no-sync lab-compare --verified
uv run --no-sync lab-compare --area lab2-samples --allow-unknown-models

# Check rubric formatting (strict on verified-v1; warning summary across all 2,012 tasks)
uv run --no-sync lab-lint-rubrics --verified
uv run --no-sync lab-lint-rubrics --all
```

### Run the Offline Test Suite

```bash
uv run --no-sync ruff check .
uv run --no-sync ty check
uv run --no-sync pytest tests/ -q
uv build --wheel && uv run --no-sync python scripts/check_wheel.py dist/lab_core-*.whl
```

---

## Documentation

- [CHANGELOG.md](CHANGELOG.md) — Changes that affect agent behavior, grading, tasks, or reports.
- [CONTRIBUTING.md](CONTRIBUTING.md) — How to verify task fixes, write clear rubrics, check Office files, and run tests.
- [docs/pr-triage.md](docs/pr-triage.md) — Review notes for all 59 open PRs from `harveyai/harvey-labs`.
- [HANDOFF.md](HANDOFF.md) — Release notes, tags, contributor credits, and remaining open issues for `verified-v2`.
- [docs/architecture.md](docs/architecture.md), [docs/eval-strategies.md](docs/eval-strategies.md), [docs/tutorial.md](docs/tutorial.md) — How the harness, sandbox, and rubric grader fit together.
