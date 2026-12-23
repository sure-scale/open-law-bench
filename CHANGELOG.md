# LAB Score-Impact Changelog

This file is not a full history of the repository — `git log` is. It records
only changes that can affect benchmark scores or agent behavior, across four
surfaces:

- **harness** — what the agent experiences: tools, system prompt, skills,
  agent loop, sandbox image and dependencies. Affects all results, all providers.
- **grading** — how outputs become scores: judge models and prompts, judge
  retry/parsing behavior, document extraction (DOCX/XLSX/PDF), scoring and
  aggregation. Affects all results.
- **dataset** — what is tested: tasks, documents, rubrics. Affects the listed
  tasks only.
- **adapter** — provider-specific transport: message formatting, retries,
  token limits, reasoning-effort mapping. Affects one provider's results only.

## Who this is for

Anyone comparing LAB results produced at two different commits — including AI
assistants analyzing results. To check whether two commits are score-comparable:

```bash
git log --oneline <commit-A>..<commit-B> -- CHANGELOG.md
```

If no entries landed between them, results are comparable. If entries did land,
each one states what shifted, for which tasks or providers, and whether results
across that line remain comparable.

## When to add an entry (contributors)

Add an entry in the same PR as the change, at the top of the list below.

- **Required** for any change to the default behavior of the harness, grading,
  dataset, or an adapter.
- **Not required** for docs, CI, refactors, or strictly opt-in additions
  (e.g. a new model adapter) — though when in doubt, add an entry with
  `Impact: none expected` so the judgment is on record.

## Entry format

```markdown
## YYYY-MM-DD · PR #N · [harness|grading|dataset|adapter]
One sentence: what changed.
Impact: which scores move (suite-wide / provider X / listed tasks), roughly
how, and whether results across this line are comparable. Opt-out flag, if
one exists.
```

Entries carry no commit hashes — git provides them: `git blame CHANGELOG.md`
maps any entry to the merge commit that introduced it.

---

# Changes

## 2026-12-23 · OpenLawBench v1.6.0 · [harness/grading/reporting]
Replaced binary task All-Pass as the primary headline score with continuous
criterion-fraction scoring (`score = n_passed / n_criteria` in `scoring.py` and
`scores.json`), and updated `compare.py` / `charts.py` leaderboards, heatmaps,
and primary Pareto plots to rank by **Macro Criterion Score** (`Score (macro)`,
equal weight per task) while retaining **`All-pass (macro)`**, **`≤1 Miss`**,
**`≤2 Miss`**, and **`Passed (micro)`** side-by-side. Added an auxiliary
**Decisions Register** convention (`output/decisions_register.md` in
`system_prompt.md`, isolated from deliverable matching and Step-1 grading) with
a cached failure-only judge audit (`decisions_register_check.txt`) that tags
failed criteria as `considered_justified`, `considered_unjustified`, or
`unconsidered` in `scores.json`, `scores_dual.json`, and `report.html` without
adjusting or complicating the primary benchmark/leaderboard score. Published
repository as **OpenLawBench** (`sure-scale/open-law-bench`, `lab-core` `v1.6.0`).
Impact: harness (`system_prompt.md`), grading, and reporting across all
providers and tasks (`scores.json` `score` is now continuous `0.0–1.0` rather
than binary `{0.0, 1.0}`, leaderboards rank by unadjusted macro criterion score,
and runs with `output/decisions_register.md` receive failure-only audit tags).
Step-1 criterion verdicts and `all_pass` / `all_pass_rate` fields are unchanged.

## 2026-12-23 · Post-v0.2.0 · [reporting]
Added Near-Pass Rates (`≤1` and `≤2` missed criteria), explicit macro vs. micro
labels on leaderboard tables and Pareto/bar chart axes, and per-model
exact-vs-fuzzy deliverable match shares in `compare.py`, `charts.py`, and
`report.py` (computed from existing `deliverable_matches` metadata). Added
`lab_core.utils.lint_rubrics` (`lab-lint-rubrics`) to check `C-NNN` IDs,
duplicate IDs, and `PASS if` / `FAIL` clauses (strict on `tasks/verified-v1.json`,
warning-only triage report across the full corpus).
Impact: reporting and QA only; scores are unchanged.

## 2026-12-23 · Post-v0.2.0 · [grading]
Added an opt-in dual-judge tie-breaker (`run_eval --tiebreaker MODEL` and
`sweep --tiebreaker MODEL`). When supplied on a dual-judge run, a third judge
grades only the criteria where the two panel judges disagreed (skipping the
third judge entirely on full agreement) and writes a 2-of-3 majority summary
to a new `tiebreaker` block in `scores_dual.json`.
Impact: opt-in only; existing `dual_criterion_pass`, `dual_all_pass_rate`, and
`all_pass` fields are unchanged.

## 2026-12-23 · Post-v0.2.0 · [grading]
Reduced judge API cost and latency via prompt caching and cache-friendly
scheduling: `AnthropicAdapter` marks the shared task + deliverable prefix with
an ephemeral `cache_control` breakpoint; `score_rubric` grades one criterion per
deliverable set first to warm provider caches before fanning out concurrently
and extracts each deliverable once per scoring run.
Impact: cost and latency only; prompt text and verdict inputs are unchanged.

## 2026-12-23 · Post-v0.2.0 · [harness]
Added custom-model sweep/comparison support (`sweep --custom-model PROVIDER/MODEL[:EFFORT]`,
`compare --allow-unknown-models` / `LAB_ALLOW_UNKNOWN_MODELS=1`, and
`LAB_MODEL_PRICING`), console script entry points (`lab-run`, `lab-eval`,
`lab-report`, `lab-compare`, `lab-sweep`, `lab-tasks`, `lab-describe`,
`lab-lint-rubrics`), and `tasks/quarantined-v1.json` (starting with Issue #255).
Multi-task sweeps (`--task all` or area selections) skip quarantined tasks by
default; direct single-task selection runs with a warning.
Impact: single-task and known-model behavior unchanged; multi-task sweeps over
`employment-labor` or `all` exclude quarantined tasks unless `--include-quarantined`
is passed.

## 2026-12-23 · Post-v0.2.0 · [harness/grading]
Unified `.docx` and `.xlsx` extraction through `lab_core.sandbox.parsers.parse_doc`:
recovers uncached `.xlsx` formula values/expressions and cell notes alongside
cached values, and materializes Word `w:numPr` auto-numbering (completing
Issue #210) in both the host grader (`scoring.py`) and in-sandbox `parse-doc`.
Impact: harness and grading, all providers, tasks whose `.xlsx` files contain
uncached formulas or cell notes or whose `.docx` files rely on Word `w:numPr`
numbering. Scores on affected tasks are not directly comparable to earlier commits.

## 2026-12-23 · Follow-up · [harness]
Added MIME-aware `.eml` reading in `ToolExecutor._read_and_parse()` (decoding
headers, body text, and nested `message/rfc822` forwards while replacing raw
base64 binary attachments with an `[Attachments]` manifest for multipart mail),
bind-mounted the checkout's executable `lab_core/sandbox/parsers/parse_doc.py`
read-only onto `/usr/local/bin/parse-doc:ro` in `Sandbox._start_container()`,
and added `LAB_SANDBOX_REMOTE_IMAGE` support in `sandbox.py` and
`scripts/setup.sh` (set to `local` or `none` to skip pulling and build locally).
Impact: harness, all providers. All 5,783 single-part LAB 1.0 `.eml` files
remain byte-identical; the 33 multipart LAB 2.0 `.eml` files no longer dump
multi-MB raw base64 payloads into agent context. Pre-pulled upstream sandbox
images now execute the fork's patched `parse_doc.py` (Issue #258).

## 2026-12-23 · Follow-up · [reporting]
Added `compare_verified()` / `compare --verified` and routed `sweep --verified`
to `["--verified"]`, generating one unified dashboard at
`results/comparisons/_verified/comparison.html` across `tasks/verified-v1.json`.
Impact: reporting/sweep orchestration only; scoring is unchanged.

## 2026-12-23 · v0.2.0-verified · [dataset]
Added 2 public MIT-licensed LAB 2.0 sample tasks (`lab2-samples/litigation-sample`,
67 docs / 68 criteria; `lab2-samples/transactional-sample`, 54 docs / 44 criteria)
converted from `harveyai/legalagentbenchmark-2.0`, added `tasks/verified-v1.json`
(22 audited/verified tasks across 17 practice areas) with `--verified` support in
`list_tasks`, `sweep`, and `compare`, and applied primary-source-verified fixes across:
- **PR #203 (+ corpus scan follow-up)**: Escaped bare ampersands in 9 Office source files (7 from PR #203 plus `assumed-and-excluded-liabilities-schedule.docx` and `employee-census.docx` in `corporate-ma/draft-asset-purchase-agreement/scenario-01`) + added `tests/test_source_office_xml.py`, achieving 0 malformed XML/ZIP files across all 54,305 Office files in `tasks/`.
- **PR #98 / Issue #79**: Removed 7 disjoint Athena/MedBridge/Cumulon files from `data-privacy-cybersecurity/draft-supervisory-authority-breach-notification`.
- **PR #231 / Issue #165**: Deleted ungrounded `C-048` ("Canopy" in redline) in `contracts/commercial-vendor-customer/non-disclosure-agreement-counterparty-paper-review`.
- **PR #206 / Issue #152**: Grounded `C-032`/`C-033`/`C-037`/`C-043` in `reserve-schedule.xlsx` (removed ungrounded `$31M` escrow and `$620M` EV) and deleted `C-048` in `corporate-ma/assess-litigation-and-regulatory-risk-from-targets-pending-matters`.
- **PR #239**: Adapted `C-017` (name discrepancy tolerance) and `C-034` (retargeted to `drafting-memorandum.docx`, "completed/dated") in `trusts-estates-private-client/draft-consent-to-adoption`.
- **PR #198**: Verified DGCL § 141(b) default quorum & Schedule A totals in `emerging-companies-venture-capital/draft-legal-opinion-for-series-b-preferred-stock-financing` (+ `C-021` polish).
- **PR #199**: Removed `C-006`/`C-049`/`C-055` and corrected `C-008`/`C-022`/`C-027`/`C-031` in `tax/draft-tax-court-petition` (Tax Court Rules, IRC §§ 1231/168/461, Treas. Reg. §§ 1.461-4/-5).
- **PR #200**: Verified `C-028`/`C-035`/`C-038`/`C-039`/`C-052`/`C-062` in `capital-markets/extract-key-terms-from-section-16-filings` (17 CFR § 240.16a-3, § 16b-6(b), EO 14133 Jan 9, 2025).
- **PR #201**: Verified `C-007`/`C-010`/`C-019`/`C-028`/`C-029`/`C-030`/`C-035`/`C-037` in `arbitration-international-dispute-resolution/draft-challenge-to-arbitrator-appointment` (ICC 2021 Rules, 2024 IBA Guidelines).
- **PR #202**: Verified 17 EAR/ECCN hunks in `international-trade-sanctions/draft-export-license-application` (incl. `6A003.b.4.a` / Note 1, `§ 750.7(g)` 4-year validity, Singapore `A:6`/`B`, Burma `D:1`/`D:3`/`D:5`, and `C-014` Block 17/24 polish).
- **Issue #256**: Rebuilt totals in `fee-calculation-q2q3-2023.xlsx` with live `SUM`/`SUMIF` formulas & exact cached values (`$41,910,000` AUM inflation, `$85,691.25`/qtr, `$171,382.50` combined) and reconciled `C-020`/`C-022`/`C-026`/`C-031`/`C-032`/`C-033`/`C-034`/`C-047`/`C-051` in `white-collar-defense-investigations/extract-relevant-transactions-from-accounting-records`.
- **Issue #245**: Corrected withdrawn EU AI Liability Directive proposal (`COM(2022) 496 final`, withdrawn Oct 2025 `OJ C/2025/5423`), Directive (EU) 2024/2853 (revised PLD, Dec 9, 2026), PLD Arts. 4(18)/8(2) & 15, and AI Act Art. 73 across 3 Office docs and `task.json` in `corporate-governance/triage-vendor-ai-contracts-for-compliance-with-eu-ai-liability-directive`.
- **Issue #209**: Applied 9 verified fixes across 6 drafting tasks (`draft-initial-voluntary-self`, `draft-first-day-motions-package`, `draft-guaranty-agreement`, `draft-action-by-incorporator`, `draft-fee-letter`, `draft-response-to-sec-wells-notice`), and aligned the 3 `15 CFR § 744.6` source paragraphs plus `C-035`/`C-076` in `draft-initial-voluntary-self` so `§ 744.6` is not mischaracterized as a general PRC end-use statement requirement and noting it is optional in `C-076`.
- **Issue #191**: Removed fabricated `ECF No. 18-34` / `25-cv-03841` filing recitals from `tasks/firm-knowledge/dms/matters/1011-00004/Pleadings/proposed-order-preliminary-injunction.docx` and clarified filed motions in `firm-knowledge/tasks/113/task.json`.
- **Issue #129**: Updated `C-002` in `real-estate/extract-psa-key-terms/scenario-01` to accept Bridgewater or Calverley Capital Partners LLC (or both with discrepancy flagged).
- **Issue #115**: Fixed `C-034` in `antitrust-competition/extract-market-share-data/scenario-02` to 2023 DOJ/FTC Merger Guidelines thresholds (`HHI > 1,800` and `ΔHHI > 100`; combined share `> 30%` and `ΔHHI > 100`).
- **Issue #255 (NOT modified — excluded from `verified-v1.json`)**: Forensic git-history audit confirmed Greenbriar Healthcare documents never existed (`813305193` committed 17 Greenleaf/Ridgeline manufacturing files with empty Ridgeline roster; `#63` deleted them and wrote Greenbriar rubric; `#67` re-added the byte-identical 17 manufacturing files). Documented in `HANDOFF.md`.
Impact: dataset, listed tasks only. Results on modified tasks are not directly
comparable to unmodified upstream `v1.5.0`.

## 2026-12-23 · Issue #258 · [harness]
Mirrored the `.docx` leading-paragraph sentinel and missing `w:id`/`w:author`
tracked-change repair from PR #264 into `lab_core/sandbox/parsers/parse_doc.py`
so agents reading `.docx` files inside the sandbox also see leading `Title`,
`Subtitle`, `Author`, `Date`, and `Abstract` paragraphs (including stacked
repeats) and unattributed tracked changes.
Impact: harness, all providers, tasks whose `.docx` source files start with
Word metadata styles or contain tracked changes missing `w:id`/`w:author`.
Agents can now read text that pandoc previously dropped.

## 2026-12-23 · Issue #246 · [grading]
`sweep.py`'s `--eval-only` skip check validates that an existing `scores.json`
or `scores_dual.json` is valid JSON, has zero `n_grading_errors`, and matches
the requested judge model(s). Legacy files with no judge identity field still
skip.
Impact: reporting/sweep orchestration only; prevents silently skipping stale,
errored, or wrong-judge score files.

## 2026-12-23 · Issue #260 · [reporting]
`charts.task_heatmap()` masks missing/unscored task cells as neutral gray `—`
cells instead of `0.00`, sorts rows by observed mean, and appends `(k/N)`
coverage labels whenever any row is incomplete.
Impact: reporting/visualization only; scoring is unchanged.

## 2026-12-23 · PR #87 · [harness]
The `write` tool normalizes leading `./` and `output/` prefixes, rejects bare
`output`/`output/` directory paths, requires string content, refuses binary
office/PDF extensions, rejects serialized markdown chunk lists, and echoes the
resolved sandbox path.
Impact: harness, all providers. Prevents agents from writing raw markdown to
`.docx`/`.xlsx`/`.pdf` extensions or nesting `output/output/...`. Results are
otherwise comparable across this line.

## 2026-12-23 · PR #232 · [harness]
`agent_loop.py` recognizes Gemini, Mistral, and OpenAI-compatible context
overflow errors via `_CONTEXT_OVERFLOW_MARKERS` and records them as
`context_overflow` instead of crashing before writing `metrics.json`.
Impact: harness, Gemini/Mistral/OpenAI-compatible runs hitting the context
limit. Those runs now terminate with `stop_reason: "context_overflow"` and
write `metrics.json` cleanly. Results are otherwise comparable across this line.

## 2026-12-23 · PR #233 · [harness]
The `edit` tool rejects an empty `old_string` with an error instead of passing
`""` to `str.replace()`. Before, `replace_all=True` inserted `new_string` at
every character boundary and silently corrupted the file.
Impact: harness, all providers, only calls to `edit` with `old_string=""`.
Results are otherwise comparable across this line.

## 2026-12-23 · PR #100 · [grading]
`Judge` accepts `provider/model` IDs (stripping `anthropic/`, `google/`,
`openai/`, and `mistral/` case-insensitively and delegating other prefixes to
`create_adapter`), and `GoogleAdapter.complete_json()` strips
`additionalProperties` recursively from `response_schema` before calling Gemini.
Impact: grading, Google judges and provider-prefixed `--judges` IDs. Prefixed
IDs no longer raise `Unknown judge provider`, and Gemini structured-output
requests avoid endpoint rejection on `additionalProperties: false`. Fixes #104.

## 2026-12-23 · PR #230 · [grading]
The judge accepts a response only when its `verdict` is "pass" or "fail"
(ignoring case and surrounding whitespace), and retries any other response like
unparseable JSON. Before, a missing or unexpected verdict (`null`, "partial",
"PASS ") was stored as is and counted as a fail, or raised on `.lower()`.
Impact: grading, all providers, only on judge responses without a valid
verdict. Those criteria now get a retried verdict, or an `error` verdict counted
in `n_grading_errors`, instead of a silent fail. Results are otherwise
comparable across this line.

## 2026-12-23 · PR #137 · [grading]
`Judge._parse_json()` uses `json.JSONDecoder().raw_decode()` and requires a
JSON object (`dict`) instead of counting raw `{`/`}` characters. Before, an
unbalanced brace inside a quoted `reasoning` string caused valid verdicts to
fail JSON extraction.
Impact: grading, all providers. Valid JSON verdicts whose reasoning text
contains unmatched braces now parse cleanly instead of triggering retries or
errors. Fixes #136.

## 2026-12-23 · PR #116 · [grading]
Deliverable fallback matching (`_llm_match_deliverables()`) uses the configured
`judge.adapter.complete_json()` when a `Judge` with an adapter is supplied,
instead of always calling Anthropic directly. Accepted LLM matches are also
restricted to `remaining_files` so an already-matched file cannot be assigned
twice.
Impact: grading, non-Anthropic judge runs with unresolved deliverable filenames.
Previously, LLM matching silently failed without `ANTHROPIC_API_KEY` or could
reuse an already-assigned file; results on affected runs can shift. No opt-out.

## 2026-12-23 · PR #212 · [grading]
`.docx` text lists the header, footer, and watermark text of the parts that the
document's sections use, in a "Headers and footers" section before the margin
comments; pandoc's output leaves it out.
Impact: grading, all providers, criteria on `.docx` deliverables that have
headers, footers, or watermarks. Those criteria can now pass on that text: about
22 criteria in 17 tasks mention a header, footer, or watermark as a place to look
(for example a "DRAFT" or "PRIVILEGED AND CONFIDENTIAL" marking; some mean a
memo's heading block, which a drafter may also put in the page header), and
other criteria on those files see the extra lines. Results for those deliverables are
not comparable across this line. Documents without header, footer, or
watermark text extract byte-identically, so other results are comparable.
Word's heading and list numbers are still not shown (#210).

## 2026-12-23 · PR #211 · [grading]
`scores.json` records which output file was graded for each expected
deliverable and how it was matched, in a new `deliverable_matches` field;
substitutions were printed to the console only.
Impact: none expected. Matching, judge inputs and verdicts are unchanged, so
results across this line are comparable.

## 2026-12-23 · PR #88 · [grading]
`score_rubric()` records output-relative POSIX paths (`f.relative_to(output_dir).as_posix()`)
instead of bare basenames when discovering deliverables, so files saved inside
subdirectories under `output/` load cleanly instead of reporting `File not found`.
Impact: grading, all providers, runs whose deliverables were saved in nested
directories under `output/`. Those deliverables can now be graded instead of
failing as missing. No opt-out.

## 2026-12-23 · PR #237 · [grading]
`_match_deliverables()` reserves all exact filename matches before running
single-extension, fuzzy, or LLM fallback matching. Before, a fuzzy or
single-extension match could consume another deliverable's exact file depending
on dictionary iteration order.
Impact: grading, all providers, multi-deliverable tasks where one expected
file is missing or renamed. Previously mis-assigned deliverables can now match
their intended file; results across this line are not strictly comparable on
those runs. No opt-out.

## 2026-12-23 · PR #264 · [grading]
The judge sees two kinds of `.docx` text that pandoc leaves out: title,
subtitle, author, date and abstract paragraphs at the start of the document, and
the inserted, deleted or moved text of a tracked change that has no `w:id` or no
`w:author`.
Impact: grading, all providers, `.docx` outputs with such text. A document
starts with a title paragraph when, for example, python-docx writes it with
`add_heading(text, level=0)`. Criteria that look for a title, a party or a date
on the first page, or for a specific redline, can now pass on that text.
Criteria on those files can change in either direction, so their results are not
comparable across this line. Other `.docx` files read byte-identically, so other
results are comparable. No opt-out.

## 2026-12-23 · PR #247 · [grading]
Host-side rubric scoring ignores symlinks under `output/` whose resolved target
escapes the run's `output/` directory across deliverable discovery, loading,
LLM-matcher previews, full-output fallback, and the pandoc `.docx` check.
Before, a symlink created inside the container could point at host files such
as `task.json` or `.env` and be read into the judge prompt on the host.
Impact: none expected for normal runs; results remain comparable across this
line.

## 2026-12-07 · PR #242 · [adapter]
The Gemini adapter sends `--reasoning` as `thinking_config.thinking_level`,
with thought summaries on, and maps `xhigh` to `XHIGH`. Before, it attached
these settings to a private SDK attribute that `google-genai` never sends, so
every Gemini run used the model's default thinking level, whatever
`--reasoning` said.
Impact: adapter, Google, every Gemini run with `--reasoning`. Those runs now
think at the requested level: on one short puzzle, Gemini 3.5 Flash used 4
output tokens at `minimal` and 367 to 384 at `high`, and Gemini 4 Carbon used 8
at `low`. A level the model does not support now returns a 400 where before the
run used the default, for example `minimal` on Gemini 4 models and `xhigh` on
Gemini 4 Carbon and Argon. Gemini results with `--reasoning` are not comparable
across this line, and earlier Gemini runs that differ only in `--reasoning` ran
the same configuration. Runs without `--reasoning` send the same request.

## 2026-12-07 · PR #242 · [adapter]
The Mistral adapter sends `reasoning_effort` to `mistral-large-4`. Before, it
dropped the effort for that model.
Impact: adapter, Mistral, `mistral-large-4` runs with `--reasoning`. Those runs
used Mistral's default effort and now use the requested one. Results for
`mistral-large-4` with `--reasoning` are not comparable across this line. Other
results are unchanged.

## 2026-12-09 · PR #244 · [adapter]
`GoogleAdapter` raises default `max_output_tokens` from `65536` to `131072`
for Gemini 4 and later models and explicitly sets `automatic_continuation=True`
when supported by the installed `google-genai` SDK (`>= 2.30.0`, locked at
`3.7.0` in `uv.lock`). Gemini 1.x, 2.x, and 3.x models keep `65536`.
Impact: Gemini 4+ models only. Responses that previously truncated at the
65,536-token single-hop limit with `finish_reason=CONTINUATION` now continue
automatically across hops up to 131,072 tokens instead of terminating without
deliverables; scores for Gemini 4+ models on long-output tasks can increase.
Pass an explicit `max_tokens=65536` to `GoogleAdapter` to restore the previous
limit.

## 2026-12-07 · PR #240 · [grading]
Claude judges and the Claude fallback that matches deliverable names to output
files send the header `anthropic-version: 2023-06-01` on requests that set
`temperature`. `anthropic` 2.0 and later send API version `2026-10-21` by
default, which rejects `temperature` on every model with a 400.
Impact: grading, Claude judges that accept `temperature`, which includes the
default `claude-sonnet-4-6`. With `anthropic` 2.0 or later installed, which a
fresh install of the wheel has resolved since 21 October 2026, every such judge
call returned a 400, every criterion it graded got an `error` verdict, the
Claude judge scored every task 0 (so a dual-judge task scored at most 0.5), and
the deliverable-name fallback matched no files. Those installs now grade
normally. With `anthropic` 1.x the HTTP request is unchanged, so results across
this line are comparable.

## 2026-12-07 · PR #240 · [adapter]
The Claude agent adapter sends `anthropic-version: 2023-06-01` on requests that
set `temperature`. The xAI and Meta adapters build their client timeouts with
`openai.Timeout`, and Meta retries dropped connections from `httpx2`. The
Gemini adapter and judge call API version `v1beta`.
Impact: adapter, runs on a fresh install. With `anthropic` 2.0 or later, every
request from Claude 4.5 and 4.6 agents returned a 400. With `openai` 3.0 or
later (since 12 August 2026), the xAI and Meta adapters raised `TypeError`
before the first request. With `google-genai` 3.0 or later (since 6 November
2026), Gemini preview models such as `gemini-3.1-pro-preview` returned a 404.
Those runs now complete. Runs that completed before send the same requests, so
results across this line are comparable.

## 2026-11-13 · PR #220 · [harness]
`read` returns an error for three kinds of file: image files (`.png`, `.jpg`,
`.jpeg`, `.gif`, `.webp`, `.bmp`, `.tif`, `.tiff`), UTF-16 and UTF-32 text that
starts with a byte order mark, and any other file with a NUL byte in its first
8,192 bytes, which covers binary files and most UTF-16 and UTF-32 text without
a byte order mark. Before, it returned the file's bytes decoded as UTF-8, which
for these files is unreadable characters, about one for each byte.
Impact: harness, all providers, runs where the agent calls `read` on such a
file, for example a page or slide it rendered to check layout. Those calls get
a one-line error in place of the decoded bytes. No task input reads
differently: the data rooms hold 52,187 files, none of them an image, and none
of the 6,113 that `read` returns as plain text starts with a UTF-16 or UTF-32
byte order mark or has a NUL byte in its first 8,192 bytes. Runs that never
read such a file are unchanged. Results on runs that did are not comparable
across this line. No opt-out.

## 2026-11-11 · PR #218 · [grading]
A criterion whose deliverables are all missing, or that finds no agent output
at all, fails without a judge call. Before, the judge read `(File not found: ...)`
or `(No agent output found)` and could pass criteria that check for the absence
of something, such as distractors.
Impact: grading, all providers, runs with missing deliverables. Per-criterion
pass rates drop on those runs. Task scores are unchanged unless every criterion
of a task passed on a missing file, which now scores 0 instead of 1. Task-level
results across this line are otherwise comparable.

## 2026-11-05 · PR #181 · [grading]
The judge reads every `.docx` file with its tracked changes shown: pandoc marks
each insertion and deletion and prints Word comments where they are anchored.
Before, the judge read the text with every change accepted, unless a criterion
set `evaluation_options.include_docx_redlines`, which grading no longer reads.
Impact: grading, all providers, `.docx` outputs that contain tracked changes or
comments. On 2,999 `.docx` outputs sampled from recent runs, 302 (10%) read
differently, 296 of them because the file holds tracked insertions or
deletions. Files without tracked changes or comments read byte-identically.
Contract redline and counterparty-paper review tasks are the most affected (153
of 394 sampled outputs, 39%), against 38 of 922 (4%) for other practice-area
tasks. Results on tasks whose outputs carry tracked changes are not comparable
across this line. Other results are comparable. Opt-out: pass
`track_changes=DocxTrackChanges.ACCEPT` to `score_rubric`.

## 2026-10-20 · PR #197 · [grading]
Claude judges and the Claude fallback that matches deliverable names to output
files send `temperature` in the request body instead of as an SDK argument, and
the `anthropic` requirement rises from `>=0.40.0` to `>=0.77.0`, the first
release with `output_config`.
Impact: grading, Claude judges. With `anthropic` 1.0 or later installed, which
a fresh install of the wheel has resolved since 20 August 2026, every Claude
judge call raised `TypeError`, every criterion got an `error` verdict, and the
deliverable-name fallback matched no files; those installs now grade normally.
With `anthropic` 0.77 to 0.x the HTTP request is unchanged, so results across
this line are comparable.

## 2026-10-20 · PR #197 · [adapter]
Claude 4.5 and 4.6 agent runs send `temperature` in the request body instead of
as an SDK argument.
Impact: Claude 4.5 and 4.6 agent runs. With `anthropic` 1.0 or later installed,
the first model call raised `TypeError`; those runs now complete. With
`anthropic` 0.77 to 0.x the HTTP request is unchanged, and requests to later
Claude models never carried `temperature`, so results across this line are
comparable.

## 2026-10-19 · PR #195 · [harness]
The sandbox image installs `unzip`.
Impact: harness, all providers. Agents that run `unzip` to list or extract the
parts of `.docx`, `.pptx`, and `.xlsx` files get its output instead of
`unzip: command not found`. On images without `unzip`, 6% of runs hit that
error (10% of Kimi K3 runs, 5% of GLM 5.2 runs, under 1% of Claude Fable 5
runs), and in 90% of those runs the agent used Python within the next five tool
calls. Runs that never call `unzip` are unaffected. The score effect on runs
that call it was not measured; other results across this line are comparable.

## 2026-10-05 · PR #177 · [adapter]
Model IDs with the `meta/` prefix run on Meta's Responses API (`api.meta.ai`,
`META_API_KEY`) through a new adapter that streams each request, retries rate
limits, server errors, dropped streams, 401s, and responses with status
`failed`, and sends `--temperature` alongside `--reasoning-effort`.
Impact: none expected. `meta/` IDs previously failed with "Unknown provider
prefix"; requests to every other provider are unchanged, so results across
this line are comparable.

## 2026-09-30 · PR #176 · [adapter]
Claude and OpenAI requests from agent runs and judges include `temperature`
only for models that accept it (Claude 4.5 and 4.6 models; GPT-4, GPT-5.1,
GPT-5.2, and GPT-5.4 models), and Claude models after the 4.6 generation get
adaptive thinking and a 128000-token output cap without a per-model entry.
Impact: requests that returned a 400 on every call now complete: Claude Opus 5
and Opus 5.5 agent runs; judges on Claude models from Opus 4.7 on and on
`gpt-5`, `gpt-5.6-*`, `gpt-6*`, and o-series models; and OpenAI agent runs
without `--reasoning` on models that reject `temperature`. Claude Opus 4.5 and
Sonnet 4.5 agent runs get `max_tokens` 64000 instead of 16384. Requests to
every other model are unchanged, so results across this line are comparable.

## 2026-09-29 · PR #174 · [grading]
`score_rubric` stops before any judge call when a run's output holds a `.docx`
file and pandoc is not on PATH, instead of grading each such deliverable as an
"(error reading …)" line; `scores.json` records `pandoc_version`; the test
workflow and `scripts/setup.sh` on Linux install pandoc 3.11.
Impact: grading, all providers. A run graded without pandoc now fails with an
error instead of receiving a low score; runs graded with pandoc are unchanged.
Results across this line are comparable.

## 2026-09-29 · PR #174 · [harness]
The sandbox image installs pandoc 3.11 from the upstream release instead of
Debian's pandoc 3.1.11.1.
Impact: harness, all providers, tasks with `.docx` inputs. The agent reads the
same text apart from markup and list numbers. On the 280 task input documents
saved by Word, no file loses text, underline and highlight markup moves from raw
HTML to spans, and 71 files in 47 tasks get different list numbers. On 20 of
those files, 3.11 numbers 520 of 520 list items the way LibreOffice renders
them, against 403 of 520 for 3.1.11.1. Results for tasks whose criteria cite
clause numbers from those inputs can shift; other results across this line are
comparable.

## 2026-09-29 · PR #173 · [grading]
A judge call that fails now gives that criterion an `error` verdict instead of
aborting the task's grading; Claude judges retry transient API errors; judges
using `gpt-5.5` no longer send the `temperature` parameter that model rejects;
`.docx` text ends with the Word margin comments that pandoc's output leaves out,
each with the passage it is attached to; and a `.pptx` that is not a zip package
is reported unreadable instead of graded as raw bytes.
Impact: grading, all providers, only in those cases. pandoc prints no comments
for default criteria and skips comments anchored inside tracked insertions for
`include_docx_redlines` criteria, so criteria on `.docx` deliverables with
margin comments can now pass on the comment text. Comments the document body
never references are not listed, since the file format lets Word ignore them.
Runs that hit transient judge errors complete, with any ungraded criterion
shown as `error` and never counted as a pass; `scores_dual.json` is still
written only when every criterion is graded by both judges. Documents without
margin comments or corruption extract byte-identically, so other results across
this line are comparable.

## 2026-09-10 · PR #163 · [harness]
Repackaged the repository as the installable `lab-core` wheel: source moved
from top-level `harness/`, `evaluation/`, `sandbox/`, `utils/` to
`lab_core/`, CLIs are invoked as `python -m lab_core.<module>` (e.g.
`lab_core.harness.run`), and `tasks/`, `results/`, `.env` are located through
`LAB_ROOT` (defaulting to the checkout).
Impact: none expected. Prompts, tools, skills, judge defaults, and the
results layout are byte-identical; results across this line are comparable.

*Entries dated before 2026-09-03 were backfilled when this file was introduced
in PR #157, covering grading and adapter changes since July 2026. Dataset
fixes from that period are not backfilled; see `git log -- tasks/`.*

## 2026-09-03 · PR #157 · [harness]
Added an explicit `finish` tool (on by default) that the agent calls to end a
run, with a soft check that any deliverable paths it lists exist in `output/`
before the call is accepted. `metrics.json` gains `finish_reason`,
`finish_summary`, and `finish_called`; `finished_cleanly` now reports the real
value (it was previously always `true`).
Impact: suite-wide, all providers. Adds one tool to every prompt and changes
how runs end, so results before and after this line are not directly
comparable. Opt out with `--no-enable-finish`.

## 2026-08-26 · PR #150 · [grading]
Default judging changed from a single `claude-sonnet-4-6` judge to the standard
averaged pair `claude-sonnet-4-6` + `gpt-5.5` (`lab-standard-dual-v1`) for both
`evaluation.run_eval` and `utils.sweep`; the primary score artifact is now
`scores_dual.json`.
Impact: suite-wide, all providers. On a ten-task Opus 4.8 trial, pooled
criterion pass moved 78.9% -> 80.6% and averaged task all-pass 10.0% -> 15.0%.
Single-judge results before this line are not comparable to dual results after
it. Re-score with `--judges claude-sonnet-4-6` to reproduce the old default.

## 2026-08-24 · PR #105 · [grading]
The judge's structured-output schema now emits `reasoning` before `verdict`, so
the verdict follows the analysis instead of preceding it.
Impact: suite-wide, all providers, concentrated on borderline criteria (a
controlled replay of one such criterion flipped 3/3 verdicts). Expect small
shifts in criterion pass rates; results across this line are not strictly
comparable. No opt-out flag.

## 2026-07-29 · PR #120 · [grading]
Added an opt-in `--dual` mode that grades with `claude-sonnet-4-6` and `gpt-5.5`
independently and averages them, with per-judge artifacts and dual-aware
reports and comparisons.
Impact: none expected. Opt-in only; single-judge `scores.json` remained the
default until PR #150.

## 2026-07-15 · PR #108 · [adapter]
Anthropic adapter: adaptive thinking, 128K output limits, and temperature
omission extended to newer model families (Fable 5, Opus 4.7/4.8, Sonnet 5);
default sweep model list and reporting prices refreshed.
Impact: Anthropic provider only, and only for the newly listed models -- Opus
4.6, Sonnet 4.6, and Haiku 4.5 request parameters are unchanged. Runs of the
newer models before this line ran without adaptive thinking and are not
comparable to runs after it.
