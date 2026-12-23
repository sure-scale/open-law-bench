# Upstream PR Triage (`harveyai/harvey-labs`)

Audit of all **59 open pull requests** on `harveyai/harvey-labs` as of **2026-12-23**
(base revision: `v1.5.0` / `5f5ff55d1`), based on reading each PR's actual diff, commits,
review comments, and compatibility with `lab-core` v1.5.0.

## Summary Counts

| Disposition | Count | Meaning |
| --- | ---: | --- |
| `MERGE` | 14 | Applied cleanly (or slated verbatim for Phase 2 verification) with original authorship preserved. |
| `ADAPT` | 22 | Rebased, reconciled across overlapping subsystems, or trimmed to verified hunks with original authorship preserved. |
| `DEFER` | 8 | Potentially valuable additive work held out of `v0.1.0-harness` / `v0.2.0-verified` pending review or scoping. |
| `SKIP` | 15 | Superseded by `v1.5.0`, broken/regressive, non-neutral custom agent strategy, or out of scope. |
| **Total** | **59** | All open upstream PRs accounted for. |

> Phase 1 (`upstream/main..v0.1.0-harness`) modifies **zero** files under `tasks/`.
> Task/rubric bugfix PRs listed above are marked with their Phase 2 target disposition and
> updated with per-hunk primary-source verification results in Phase 2 (`v0.2.0-verified`).

## Triage Criteria

- **Neutrality:** Reject custom agent personas/scaffolding tuned to specific tasks or model families (#70, compaction in #90).
- **No regressions:** Reject superseded adapters (#207, #90, #68, #66, #64, #59, #57), obsolete mocks (#58), and batched scorers that bypass error accounting (#47).
- **Security & extraction fidelity:** Prioritize symlink containment (#247), `.docx` text recovery (#264, #212), verdict validation (#230), and exact-first/configured-judge deliverable matching (#237, #116, #88, #211).
- **Authorship preservation:** Every incorporated PR keeps its original contributor's git `--author` metadata and an `Upstream-PR: harveyai/harvey-labs#<N>` trailer.

## Complete PR Table

| PR | Author | Area | Disposition | Title & Rationale |
| --- | --- | --- | --- | --- |
| #264 | `calvinqi` | grader | `MERGE` | **[grading] show the judge Word titles and tracked changes that pandoc drops** — Clean `.docx` preprocessor preserving leading Title/Subtitle/Author/Date/Abstract paragraphs and tracked changes missing `w:id`/`w:author`. Score-affecting; also extended to sandbox `parse_doc.py` for #258. |
| #263 | `calvinqi` | judge | `MERGE` | **[judge] run the judge through any model adapter** — Runs `Judge` through any `ModelAdapter.complete_json()` with thread-safe `JudgeUsage`. Stacked cleanly on #262. |
| #262 | `calvinqi` | adapters | `MERGE` | **[adapters] report cached prompt tokens** — Reports `cached_input_tokens` across all 5 model adapters with Anthropic vs. other-provider semantics documented. |
| #254 | `cvas22` | sandbox | `DEFER` | **Switch from docxtpl to docform** — Swaps `docxtpl` to single-maintainer fork `docform==1.1.0` without runtime test verification; requires supply-chain and Jinja-behavior vetting. |
| #247 | `prasanth-nw` | security/grader | `ADAPT` | **[grading] Host-side grader follows symlinks outside output_dir when scoring submissions** — High-severity symlink traversal fix blocking `output/` symlinks escaping `output_dir`. Adapted to check `_is_under()` before `is_file()` at all 5 sites. |
| #239 | `nicksolarsoul` | tasks | `ADAPT` | **[tasks] trusts-estates-private-client/draft-consent-to-adoption: C-034 deliverable target and C-017 name-discrepancy grading** — Phase 2: `trusts-estates-private-client/draft-consent-to-adoption` (C-017, C-034). Slated for primary-source & Maryland statute verification after `v0.1.0-harness`. |
| #237 | `agocharbhatia` | grader | `ADAPT` | **Reserve exact matches before matching renamed deliverables** — Reserves exact deliverable filename matches before fallback matching to eliminate iteration-order stealing. Added `[grading]` `CHANGELOG.md` entry. |
| #234 | `octavigrau` | docs | `MERGE` | **[docs] Replace the unsupported --difficulty flag in the tutorial** — Replaces unsupported `--difficulty medium` flag in `docs/tutorial.md` with `--area corporate-ma --work-type review`. |
| #233 | `ClementineY` | harness | `ADAPT` | **[harness] Reject an empty old_string in the edit tool** — Rejects empty `old_string` in `edit` tool to prevent `replace_all=True` corruption. Rebased `CHANGELOG.md` and added offline `StubSandbox` test. |
| #232 | `ClementineY` | harness | `ADAPT` | **[harness] Record Gemini, Mistral and OpenAI-compatible context overflows as context_overflow** — Recognizes Gemini, Mistral, and OpenAI-compatible context overflows as `context_overflow`. Rebased `CHANGELOG.md`. |
| #231 | `ClementineY` | tasks | `MERGE` | **Drop the NDA redline criterion that requires the "Canopy" code name** — Phase 2: `contracts/commercial-vendor-customer/non-disclosure-agreement-counterparty-paper-review` (deletes C-048 'Canopy' code name; fixes #165). Slated for verification after `v0.1.0-harness`. |
| #230 | `ClementineY` | judge/grader | `ADAPT` | **Retry judge responses without a pass/fail verdict** — Retries judge responses without a valid pass/fail verdict and records malformed verdicts as `error`. Adapted onto #263 + #137. |
| #229 | `hakkisagdic` | sandbox | `ADAPT` | **Allow Docker as the sandbox container runtime (LAB_CONTAINER_RUNTIME)** — Adds `LAB_CONTAINER_RUNTIME` (`podman`/`docker`). Adapted to lowercase input and validate eagerly at `Sandbox.start()`. |
| #228 | `Gavin-McNally` | reporting | `MERGE` | **Exclude task output from comparison score discovery** — Replaces dual `rglob` with `walk()` pruning `output/` and `workspace/` under run dirs containing `config.json`. |
| #227 | `Gavin-McNally` | reporting | `MERGE` | **Clarify what the global all-pass Pareto panels measure** — Clarifies y-axis label on global `pareto_allpass_*` panels as mean across judges per task. Orthogonal to #89. |
| #226 | `Gavin-McNally` | reporting | `MERGE` | **Preserve all-pass precision when ranking comparison rows** — Removes premature `round(..., 4)` before ranking comparison rows so distinct all-pass rates break ties accurately. |
| #225 | `Gavin-McNally` | reporting | `MERGE` | **Show both-judge agreement only for dual-judge rows** — Displays both-judge agreement bar only on dual-judge rows in mixed comparison charts. |
| #224 | `Gavin-McNally` | reporting | `MERGE` | **Keep distinct dual-judge panels in comparison reports** — Gives custom dual-judge panels distinct labels so they do not overwrite each other during deduplication. |
| #223 | `Gavin-McNally` | reporting | `ADAPT` | **Preserve sub-cent costs in comparison dashboards** — Preserves sub-cent costs through comparison aggregation. Rebased past `# ty: ignore` in `compare.py` and resolved EOF test conflict. |
| #221 | `kaarelkaarelson` | harness | `MERGE` | **[harness] Fix: Count only task documents in documents_read and avoid failed reads.** — Squashed from 8 commits: normalizes read paths and counts only task `documents/` files in `documents_read`. |
| #214 | `zeitcow` | reporting | `ADAPT` | **fix(reporting): generate scoped comparisons and propagate failures** — Fixes #141: passes scoped `--task`/`--area`/`--all` comparisons from `sweep.py` and propagates failures. Removed unused `ty: ignore` comments. |
| #212 | `nicksolarsoul` | grader | `ADAPT` | **[grading] Show Word header, footer and watermark text to the grader** — Appends Word header, footer, and VML watermark text to `.docx` extraction. Adapted with empty `rel_id` guard and per-part XML cache. |
| #211 | `nicksolarsoul` | grader | `ADAPT` | **[grading] Record which output file each deliverable was graded against** — Records matched output file and matching method per deliverable in `scores.json`. Rebased onto #247 + #237 + #88. |
| #207 | `binyangzhu000-sudo` | adapters | `SKIP` | **feat(adapters): add Atlas Cloud adapter** — Dedicated Atlas Cloud adapter; superseded by `v1.5.0`'s `openai-compatible` adapter (#249). |
| #206 | `lavneethora` | tasks | `MERGE` | **fix(tasks): ground the aggregate-exposure criteria in the matter file** — Phase 2: `corporate-ma/assess-litigation-and-regulatory-risk-from-targets-pending-matters` (removes ungrounded $31M escrow; fixes #152). Slated for verification after `v0.1.0-harness`. |
| #203 | `ysys143` | tasks | `MERGE` | **[tasks] Escape bare ampersands in Office sources** — Phase 2: Escapes bare ampersands across 7 Office source files + adds `tests/test_source_office_xml.py`. Slated for ZIP/XML verification after `v0.1.0-harness`. |
| #202 | `botaniqor` | tasks | `ADAPT` | **[tasks] Correct EAR citations and ECCN in draft-export-license-application rubric (C-002, C-009, C-010, C-011, C-014, C-020, C-022, C-023, C-025, C-026, C-027, C-031, C-032, C-033, C-034, C-041, C-045)** — Phase 2: `international-trade-sanctions/draft-export-license-application` (17 EAR/ECCN criteria). Slated for per-hunk doc + 15 CFR verification after `v0.1.0-harness`. |
| #201 | `botaniqor` | tasks | `ADAPT` | **[tasks] Correct the ICC Rules and IBA Guidelines citations in draft-challenge-to-arbitrator-appointment rubric (C-007, C-010, C-019, C-028, C-029, C-030, C-035, C-037)** — Phase 2: `arbitration-international-dispute-resolution/draft-challenge-to-arbitrator-appointment` (8 ICC/IBA criteria). Slated for per-hunk verification after `v0.1.0-harness`. |
| #200 | `botaniqor` | tasks | `ADAPT` | **[tasks] Correct gift-reporting, Form 4 deadline, RSU short-swing and Form 4 timeliness criteria (C-028, C-035, C-038, C-039, C-052, C-062) in extract-key-terms-from-section-16-filings** — Phase 2: `capital-markets/extract-key-terms-from-section-16-filings` (6 Section 16 criteria). Slated for per-hunk doc + 17 CFR verification after `v0.1.0-harness`. |
| #199 | `botaniqor` | tasks | `ADAPT` | **[tasks] Remove EIN, place-of-trial and verification criteria (C-006, C-049, C-055) and correct counsel bar number, § 1231, economic performance and clean room criteria (C-008, C-022, C-027, C-031) in draft-tax-court-petition** — Phase 2: `tax/draft-tax-court-petition` (deletes C-006/C-049/C-055, edits C-008/C-022/C-027/C-031). Slated for per-hunk Tax Court Rules/IRC verification after `v0.1.0-harness`. |
| #198 | `botaniqor` | tasks | `ADAPT` | **[tasks] Correct DGCL § 141(b) default quorum and Schedule of Purchasers total in Series B opinion rubric (C-020, C-022, C-023, C-024, C-060)** — Phase 2: `emerging-companies-venture-capital/draft-legal-opinion-for-series-b-preferred-stock-financing` (DGCL § 141(b) + Schedule A). Slated for per-hunk verification after `v0.1.0-harness`. |
| #172 | `edmundciego` | tasks | `SKIP` | **feat(tasks): Add Family Court Social Investigation Report (SIR) task family (v0.1)** — Family Court SIR task family (v0.1) uses 1–10 line toy files and saturates at 44/44 on `groq/gpt-oss-20b`. |
| #153 | `thefazzer` | tasks | `DEFER` | **Add banking practice area: two operations-boundary tasks** — New `banking` practice area with 2 seed tasks; clean structure, but short excerpt-only docs with no independent legal review yet. |
| #139 | `overthelex` | schema | `DEFER` | **Optional language/jurisdiction fields so a non-English task can be expressed** — Valuable optional `language`/`jurisdiction`/`judge_language` fields + identifier checksum gate; deferred from `v0.1.0-harness` to keep Phase 1 focused on bugfixes/security. |
| #137 | `aoright` | judge | `ADAPT` | **Fix Judge JSON extraction when strings contain braces** — Fixes #136 using `json.JSONDecoder().raw_decode()` in `Judge._parse_json()`. Ported to `lab_core/` with `isinstance(..., dict)` check and `CHANGELOG.md` entry. |
| #116 | `EnesYilmazcode` | grader | `ADAPT` | **Make deliverable matching use the configured judge** — Routes `_llm_match_deliverables()` through configured `judge.adapter.complete_json()` (onto #263) and restricts accepted matches to `remaining_files`. |
| #112 | `punitarani` | converters | `DEFER` | **Add LAB→Harbor task converter** — LAB→Harbor converter duplicates document extraction instead of reusing `lab_core.evaluation.scoring`; reconcile with #46 if Harbor integration is prioritized. |
| #107 | `pauljump` | tasks | `DEFER` | **Add SDFL consumer creditor-matrix task family** — 3 SDFL consumer creditor-matrix scenarios; author explicitly states no lawyer review completed yet, and PDF is duplicated 3x. |
| #100 | `stevenobiajulu` | judge/adapters | `ADAPT` | **Gemini judge: accept provider-prefixed model IDs, use a Google-specific verdict schema** — Fixes #104: accepts `provider/model` IDs in `Judge` and recursively strips `additionalProperties` for Gemini `response_schema` while preserving #263's schemaless fallback and `resolve_temperature`. |
| #98 | `EnesYilmazcode` | tasks | `MERGE` | **Remove mixed-matter Athena documents from the breach-notification task** — Phase 2: Removes 7 mixed-matter Athena/MedBridge files from `data-privacy-cybersecurity/draft-supervisory-authority-breach-notification` (fixes #79). Slated for verification after `v0.1.0-harness`. |
| #90 | `christianhpoe` | adapters/harness | `SKIP` | **Add vLLM (Chat Completions) adapter + optional compaction harness** — Stale `vllm` adapter (superseded by `v1.5.0`) bundled with non-neutral `--compaction` scaffolding. |
| #89 | `christianhpoe` | reporting | `ADAPT` | **Use criterion pass rate in global rubric Pareto charts** — Passes `y_field='criterion_pass_rate'` on global rubric Pareto panels (still missing on `v1.5.0`). Ported to `lab_core/`. |
| #88 | `christianhpoe` | grader | `ADAPT` | **Preserve nested output paths when scoring deliverables** — Preserves nested output paths when scoring deliverables. Ported to `lab_core/evaluation/scoring.py` using `.as_posix()` alongside `_is_under()` symlink containment (#247). |
| #87 | `christianhpoe` | harness | `ADAPT` | **Harden write tool path and content handling** — Hardens `write` tool path normalization, binary extension guard, and serialized markdown chunk rejection. Fixed bare `output/` edge case and `RecursionError`/`MemoryError` handling. |
| #85 | `christianhpoe` | harness | `SKIP` | **Fix run completion and metrics accounting** — Part 1 (`finished_cleanly`) is already fixed on `main` via `finish_called`; parts 2–3 introduce cross-layer `harness -> evaluation` coupling and brittle error-prefix regexes incompatible with #220. |
| #78 | `anthony-chaudhary` | evaluation | `DEFER` | **Add deterministic citation verification for run deliverables** — Additive CourtListener citation verifier (`evaluation/citation_check.py`); promising optional diagnostic, deferred from `v0.1.0-harness` for scope hygiene. |
| #74 | `alistair-lithos` | judge | `SKIP` | **Add prompt caching to Anthropic judge and enable tracking of judge cost** — Stale pre-`lab_core` prompt caching & usage tracking PR; usage tracking is superseded by #262 + #263 and Anthropic path regresses `main` fixes. |
| #73 | `uygaraltinok` | analysis | `SKIP` | **Add static analysis of Harvey LAB tasks for Turkish-law adaptability** — Personal Turkish-law localization workspace (1.67 MB diff with stale CSV snapshots and agent skills); belongs outside core repo. |
| #70 | `parthasprao` | harness | `SKIP` | **M&A review harness: ingestion pre-pass, skill library, partner review loop, glossary** — Non-neutral M&A associate/partner review loop tuned on one task, plus embedded Latham & Watkins *Book of Jargon* (redistribution risk). |
| #69 | `marcusmotill` | adapters/sandbox | `SKIP` | **no sandbox option and vertex support** — Author explicitly states PR was opened by mistake as a draft with 29 messy commits and unresolved self-review comments. |
| #68 | `hiteshbandhu` | adapters | `SKIP` | **Add OpenRouter adapter** — Dedicated OpenRouter adapter; superseded by `v1.5.0`'s `openai-compatible` adapter (#249). |
| #66 | `adymo` | adapters | `SKIP` | **OpenAI Completions adapter (easier to test open-source models)** — Generic OpenAI Completions adapter; superseded by `v1.5.0`'s `openai-compatible` adapter (#249). |
| #64 | `benjibc` | adapters | `SKIP` | **Add Fireworks provider support for agent evaluations** — Fireworks adapter superseded by `main`'s existing Fireworks support; carries unresolved `CHANGES_REQUESTED` review. |
| #59 | `vivek41-glitch` | adapters | `SKIP` | **feat: add DeepSeek model adapter** — DeepSeek adapter imports non-existent `Adapter`/`Message`/`ToolCall`, superseded by `openai-compatible`, and bundles a toy NDA task. |
| #58 | `kevanwee` | tests | `SKIP` | **Fix Google adapter tests to work without google-genai installed** — Mocks missing `google-genai` in `test_adapters.py`; obsolete because `google-genai` is already a core dependency. |
| #57 | `kevanwee` | adapters | `SKIP` | **Add Groq model adapter** — Dedicated Groq adapter; superseded by `v1.5.0`'s `openai-compatible` adapter (#249). |
| #49 | `kevanwee` | tasks | `DEFER` | **Add Singapore trademark law tasks to IP benchmark** — 2 Singapore trademark law tasks; well-cited, hold pending i18n schema (#139), binary `.docx` inspection, and local-counsel review. |
| #47 | `SandyYuan` | harness/grader | `SKIP` | **Add finish tool, finish_reason capture, sandbox-path echoes, and chunked rubric judging** — Stale bundled PR (mostly superseded by `finish` tool, `finish_reason`, and `FireworksAdapter`); `scoring_batch.py` defaults ON with severe grading regressions. |
| #46 | `elliotvaucher` | adapters | `DEFER` | **Add Harbor adapter for bring-your-own harness runs** — Harbor BYO-harness adapter reusing LAB's own scorer; deferred from `v0.1.0-harness` for scope hygiene (cleaner base than #112). |
