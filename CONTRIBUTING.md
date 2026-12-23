# Contributing

Thanks for helping improve **OpenLawBench** (`sure-scale/open-law-bench`, community fork of `harveyai/harvey-labs`, MIT License). Every change to tasks, rubrics, grading, or the harness is reviewed against a strict, evidence-backed neutrality bar.

## Evidence-Backed Review Bar

1. **Primary-source verification:** Every factual rubric or task edit must cite exact filenames, sections, pages, or cell coordinates inside the task's `documents/` directory. Never encode claims absent from the matter files.
2. **Primary legal authority:** Statutory, regulatory, court-rule, and institutional-rule citations must be verified for exact subsection numbering, jurisdiction, and in-force status (e.g., flag withdrawn proposals such as `COM(2022) 496 final` rather than presenting them as enacted law).
3. **Strict neutrality:** No rubric, task, system prompt, skill, or harness change may favor or penalize a specific model, vendor, or legal AI product. Custom agent architectures and task-specific workflows belong in external harnesses, not the baseline benchmark harness.
4. **Office document integrity:** Edited or added `.docx`, `.xlsx`, and `.pptx` files must pass ZIP/XML validation (`zipfile.testzip() is None` and `xml.etree.ElementTree.fromstring` on every `.xml`/`.rels` entry), `.xlsx` formulas must carry accurate recalculated cached `<v>` values, and files must extract cleanly through both `lab_core.evaluation.scoring.read_file_as_text` and `lab_core.sandbox.parsers.parse_doc`. Never place `ATTRIBUTION.md`, notes, or scratch files inside a task's `documents/` directory.
5. **Score-impact disclosure:** Add an entry at the top of `CHANGELOG.md` for any change affecting harness behavior, grading, extraction, adapters, or tasks under `tasks/`.
6. **Clean history & authorship:** Keep harness/grader/reporting changes separate from `tasks/` changes. Preserve original contributor authorship and MIT license headers on incorporated upstream or community commits.

## Ways to Contribute

1. **[Add or improve a benchmark task](#add-a-task)** - Write or refine task instructions, source documents, deliverables, and rubric criteria.
2. **[Write sharper rubrics](#write-good-rubrics)** - Make grading criteria more concrete, auditable, and free of ambiguity.
3. **[Add a model adapter](#add-a-model-adapter)** - Integrate a new LLM provider into the harness.
4. **[Run evaluations and sweeps](#run-sweeps)** - Compare models, diagnose failures, and generate evaluation reports.
5. **[Update documentation](#documentation-changes)** - Keep tutorials, architecture notes, and examples current with the code.

## Ground Rules

- Use synthetic people, companies, law firms, funds, products, addresses, and matter facts. Do not include real confidential client material.
- Keep tasks self-contained under `tasks/`.
- Keep rubrics explicit. A reviewer should understand what a pass requires by reading `match_criteria`.
- Prefer small, focused pull requests.
- Run the relevant offline tests before opening a PR.

## Repository Layout

```text
open-law-bench/
├── tasks/                 # Benchmark tasks and synthetic matter documents
├── lab_core/              # The `lab-core` package (published as a wheel per release)
│   ├── harness/           # Agent loop, tools, skills, and model adapters
│   ├── evaluation/        # Rubric scoring, judge wrapper, reports, dashboards
│   ├── sandbox/           # Podman sandbox and its container image
│   ├── utils/             # Task discovery, sweeps, playback
│   └── paths.py           # Locates tasks/, results/, and .env (LAB_ROOT)
├── docs/                  # User and maintainer documentation
├── scripts/               # Setup and maintenance scripts
├── tests/                 # Offline and live tests
└── results/               # Generated runs, ignored by git
```

All commands are modules under `lab_core/`, run as `uv run python -m lab_core.<module>`
from the repo root. Code imports the package as `lab_core`, e.g.
`from lab_core.harness.run import load_task`.

Task IDs are slash-separated paths under `tasks/`. Both flat and nested tasks are supported:

```text
tasks/corporate-ma/analyze-qoe-reconciliation/task.json
tasks/real-estate/extract-psa-key-terms/scenario-01/task.json
```

## Add A Task

Create a directory under the right practice area:

```text
tasks/<practice-area>/<task-or-workflow>/<optional-scenario>/
├── task.json
└── documents/
    ├── source-document.docx
    └── source-spreadsheet.xlsx
```

Minimal `task.json`:

```json
{
  "title": "Analyze Change of Control Provisions Across Target's Material Contracts",
  "work_type": "analyze",
  "tags": ["M&A", "due-diligence", "change-of-control"],
  "instructions": "Analyze the source documents and produce `coc-analysis-report.docx`.",
  "deliverables": {
    "coc-analysis-report.docx": "coc-analysis-report.docx"
  },
  "criteria": [
    {
      "id": "C-001",
      "title": "Identifies the key change-of-control consent issue",
      "match_criteria": "PASS if the report identifies the material contract that requires consent before closing and explains the consequence of not obtaining consent. FAIL if it omits the consent issue or describes it only generically.",
      "deliverables": ["coc-analysis-report.docx"],
      "sources": ["material-contract.docx"]
    }
  ]
}
```

Field notes:

| Field | Required | Notes |
|---|---:|---|
| `title` | Yes | Human-readable task title |
| `instructions` | Yes | Prompt sent to the agent |
| `criteria` | Yes | Inline all-pass rubric criteria |
| `deliverables` | Recommended | Maps expected output filenames |
| `work_type` | Recommended | `analyze`, `draft`, `review`, or `research` |
| `tags` | Optional | Used for discovery and visualizations |

## Write Good Rubrics

Each criterion is pass/fail. Per-task `score` is the fraction of criteria passed (`0.0–1.0`), aggregated across tasks via Macro Criterion Score (equal weight per task) alongside strict completion tiers (`≤2 Miss`, `≤1 Miss`, and `100% All-Pass`).

Good criteria are specific and auditable:

- Use standard `C-NNN` IDs (for example `C-001`, `C-002`) with no duplicate IDs inside a task.
- Phrase `match_criteria` with explicit pass and fail boundaries (`PASS if ... FAIL if ...` or `PASS if ... Otherwise FAIL.`) so judges apply a deterministic binary standard.
- Follow a clear section order where applicable: **Issues → Citations → Identification/Analysis → Facts → Distractors → Recommendations → Overall**.
- Put human legal expert effort into **unanchored analytical / issue-identification criteria** — fact extraction and citation checks have natural document anchors, whereas legal analysis criteria are where vague rubrics most often create false passes or false fails.
- Include targeted **distractor criteria** (e.g., `does NOT claim...` / `does NOT fabricate...`) where a source document invites a common false inference or conflation, providing built-in hallucination resistance without inflating rubric length.
- Name the required fact, issue, clause, calculation, deadline, or drafting move, including expected numbers, dates, parties, and thresholds when relevant.
- State common failure modes in the `FAIL if` language.
- Scope criteria to the deliverable files the judge should read.
- Avoid "nice to have" padding. Every criterion carries equal weight in the task score and strict completion tiers (`≤2 Miss`, `≤1 Miss`, `All-Pass`).

Do not add legacy `weight` fields. Criteria are equally weighted under the current scoring scheme.

## Validate A Task

```bash
uv run --no-sync python -m lab_core.utils.describe_task <practice-area>/<task-id>
uv run --no-sync python -m lab_core.utils.lint_rubrics --task <practice-area>/<task-id> --strict
uv run --no-sync python -m lab_core.utils.lint_rubrics --verified
uv run --no-sync pytest tests/test_task_integrity.py tests/test_verified_manifest.py tests/test_source_office_xml.py
```

For corpus-wide QA triage (warning-only by default, exit 0), run:

```bash
uv run --no-sync python -m lab_core.utils.lint_rubrics --all
```

Run a short model smoke test when practical:

```bash
uv run python -m lab_core.harness.run \
  --model anthropic/claude-haiku-4-5-20251001 \
  --task <practice-area>/<task-id> \
  --max-turns 20
```

Score a completed run:

```bash
uv run python -m lab_core.evaluation.run_eval \
  --run-id <run-id> \
  --task <practice-area>/<task-id>
```

## Add A Model Adapter

Adapters translate provider APIs into the harness interface in `lab_core/harness/adapters/base.py`.

For a provider that serves the OpenAI Chat Completions API, add an entry to `CHAT_PROVIDERS` in `lab_core/harness/adapters/openai_compatible.py`. Do not write a new adapter. An entry sets:

- the default endpoint
- the environment variables for the endpoint and the API key
- an optional output-token limit
- the request field for `--reasoning-effort`

The entry's name is the model ID prefix, for example `openrouter/moonshotai/kimi-k2.6`. To run a model on any other Chat Completions server, such as vLLM, SGLang or llama.cpp, use `chat-completions/<model>` and set `CHAT_COMPLETIONS_BASE_URL`.

Write a new adapter only when a provider needs more than an entry gives, for example its own message format or its own rules for sending reasoning back:

1. Create `lab_core/harness/adapters/<provider>.py`.
   - For a Chat Completions provider, subclass `ChatCompletionsAdapter` in `chat_completions.py` and implement `_build_client()`, `_request_kwargs()` and `_retry_delay()`, as `baseten.py` and `fireworks.py` do.
   - For any other API, implement `chat()`, `make_tool_result_messages()`, `make_system_message()` and `make_user_message()`. If `chat()` keeps the conversation on the adapter, also implement `complete_json()`, which the judge calls from several threads at once.
2. Register the adapter for its `<provider>/` prefix in `_PREFIX_ADAPTERS` in `lab_core/harness/run.py`. If its model IDs can be given without a prefix, also add the provider to `BARE_MODEL_PREFIXES` in `lab_core/harness/adapters/providers.py` and to `_BARE_MODEL_ADAPTERS` in `run.py`.

For every new model, whatever its adapter:

1. Add pricing and display names to `MODEL_INFO` in `lab_core/evaluation/compare.py`. Comparison reports raise an error for a model with no entry.
2. Add the model to `SWEEP_MATRIX` in `lab_core/utils/sweep.py` if the default sweep runs it.
3. Add tests for the request arguments and message formatting.

The adapter must report token usage so `metrics.json` and comparison dashboards stay useful.

## Run Sweeps

Preview first:

```bash
uv run python -m lab_core.utils.sweep --task real-estate/extract-psa-key-terms --models sonnet --dry-run
```

Run a task, workflow, practice area, or the full benchmark:

```bash
uv run python -m lab_core.utils.sweep --task real-estate/extract-psa-key-terms --models sonnet --parallel 2
uv run python -m lab_core.utils.sweep --task corporate-ma --models sonnet opus --parallel 4
uv run python -m lab_core.utils.sweep --task all --models sonnet --reasoning high --parallel 8
```

Regenerate reports from existing scores:

```bash
uv run python -m lab_core.utils.sweep --task corporate-ma --report-only
```

## Run Tests

```bash
uv run python -m pytest
uv run python -m pytest tests/test_scoring.py -v
uv run python -m pytest tests/test_task_integrity.py
uv run python -m pytest --live --model claude-sonnet-4-6
```

Live tests require provider API keys and are skipped unless `--live` is passed.

## Python Checks

Install the locked development tools and run the same static checks as CI:

```bash
uv sync --locked
uv run --no-sync ruff check .
uv run --no-sync ty check
uv run --no-sync pytest tests/test_package_smoke.py -v
```

Ruff checks Python errors and unused names across the repository, including the
sandbox skill scripts. Ruff's existing violations have file-level
`# ruff: noqa` rule directives. Remove each directive when its violations are
resolved. A suppressed rule can also hide new violations of that rule in the
same file.

ty checks `lab_core/`, `scripts/` and `tests/` and resolves imports from the
project's `.venv`. Sandbox skill scripts use a separate dependency set, so ty
skips them.
The diagnostics that existed when ty was adopted have `# ty: ignore[<rule>]`
comments on their lines. Remove the comment when you fix its diagnostic. ty
fails on an ignore comment that no longer suppresses a diagnostic. Fix new
diagnostics in your change, or add `# ty: ignore[<rule>]` to the line if the
diagnostic is a false positive.

To run ruff and ty before every commit, install the git hooks once per clone:

```bash
uvx pre-commit install
```

CI also builds a wheel and installs it with only its runtime dependencies into a
fresh environment on Python 3.12 and 3.13. It imports the host modules and extracts
known text from the synthetic XLSX and PPTX fixtures in `tests/fixtures/documents/`.
These tests exercise pandas' Excel engine and MarkItDown's presentation converter,
whose dependencies load at runtime and cannot be verified by static checks alone.
The smoke tests use the standard library's `unittest`, so test tooling cannot
supply missing converter dependencies. Run them against an installed wheel with:

```bash
uv build --wheel
uv venv /tmp/lab-wheel-smoke
uv pip install --python /tmp/lab-wheel-smoke/bin/python dist/*.whl
/tmp/lab-wheel-smoke/bin/python -I tests/test_package_smoke.py
```

## Documentation Changes

When docs mention task counts, model IDs, tool names, or command names, verify them against the code before committing:

```bash
uv run python -m lab_core.utils.list_tasks | tail -5
uv run python -m lab_core.utils.describe_task real-estate/extract-psa-key-terms/scenario-01
rg -n "python -m (harness|evaluation|utils)\.|list_dir|read_file|run_python|write_file" README.md docs CONTRIBUTING.md
```

## Releasing `lab-core`

Each tagged release publishes the `lab-core` wheel to the GitHub Release so
downstream projects can pin it. Release assets are immutable: never re-upload
a wheel for an existing tag; bump the version and tag again instead.

1. Bump `version` in `pyproject.toml` (semantic versioning; the CHANGELOG
   entry says whether scores remain comparable) and merge that PR. The
   release workflow refuses a tag that does not match the pyproject version.
2. Tag the merge commit: `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. The `Release lab-core` workflow runs the tests, builds the wheel, checks
   its contents (`scripts/check_wheel.py`), smoke-tests it from a neutral
   directory, and creates the release with `lab_core-X.Y.Z-py3-none-any.whl`
   and `SHA256SUMS` attached.

Consumers install a release with:

```bash
uv add "lab-core @ https://github.com/harveyai/harvey-labs/releases/download/vX.Y.Z/lab_core-X.Y.Z-py3-none-any.whl"
```

and point it at a tasks checkout with `LAB_ROOT=/path/to/harvey-labs`.
