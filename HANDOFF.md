# OpenLawBench — Handoff & Release Summary

**Date:** 2026-12-23  
**Repository:** `https://github.com/sure-scale/open-law-bench` (`lab-core` `v1.6.0`)  
**Local Repository Path:** `/Users/nickwatson/Documents/GitHub/open-legal-agent-bench`  
**Upstream Safety:** `upstream` (`harveyai/harvey-labs`) push URL remains locked to `DISABLED`; `origin` points to `sure-scale/open-law-bench`.

---

## 1. Repository State, Tags & Commits

| Ref | Commit SHA | Purpose |
| --- | --- | --- |
| `upstream/main` (`v1.5.0`) | `5f5ff55d1cf8d90bed61d290561912efa453da44` | Upstream base (`harveyai/harvey-labs`) |
| `v0.1.0-harness` | `fadaf2fc7a16538054e0409c1d3c2c393ae10db5` | Phase 1: harness, grader, extraction, security & reporting fixes (**0 changes under `tasks/`**) |
| `v0.2.0-verified` | `9a6c78332e3de586583af536ebed83410248b51c` | Phase 2 + post-audit follow-up: verified task/rubric fixes, 2 MIT-licensed LAB 2.0 samples, `tasks/verified-v1.json`, MIME `.eml` reader, `parse-doc` bind-mount & `LAB_SANDBOX_REMOTE_IMAGE`, unified `--verified` dashboard, 9/9 malformed Office XML repairs, VSD `§ 744.6` alignment, normalized `CHANGELOG.md` |
| `v1.6.0` (`main`) | Public OpenLawBench release (see `git log -1`) | Continuous Macro Criterion Score headline + strict tiers (`All-Pass`, `≤1 Miss`, `≤2 Miss`), extraction (`w:numPr`, `.xlsx` uncached formulas), custom models & quarantine, `lab-*` entry points, judge prompt caching, opt-in `--tiebreaker`, reporting & rubric lint, OpenLawBench docs |

---

## 2. Upstream PR Triage Summary (59 Open PRs)

Full per-PR audit and Phase 2 per-hunk notes: [docs/pr-triage.md](docs/pr-triage.md).

| Disposition | Count | PRs |
| --- | ---: | --- |
| **`MERGE`** | **16** | Phase 1 (10): `#264`, `#263`, `#262`, `#234`, `#228`, `#227`, `#226`, `#225`, `#224`, `#221` · Phase 2 (6): `#231`, `#203`, `#201`, `#200`, `#199`, `#98` |
| **`ADAPT`** | **20** | Phase 1 (16): `#247`, `#237`, `#233`, `#232`, `#230`, `#229`, `#223`, `#214`, `#212`, `#211`, `#137`, `#116`, `#100`, `#89`, `#88`, `#87` · Phase 2 (4): `#239`, `#206`, `#202`, `#198` |
| **`DEFER`** | **8** | `#254` (`docxtpl`→`docform`), `#153` (seed banking tasks), `#139` (i18n schema), `#112` (LAB→Harbor converter), `#107` (SDFL unreviewed tasks), `#78` (CourtListener citation checker), `#49` (SG trademark tasks), `#46` (Harbor BYO-harness adapter) |
| **`SKIP`** | **15** | Superseded adapters (`#207`, `#90`, `#68`, `#66`, `#64`, `#59`, `#57`), obsolete mock (`#58`), already-fixed/coupled `#85`, superseded `#74`, personal workspace `#73`, non-neutral M&A strategy `#70`, accidental draft `#69`, regressive bundle `#47`, toy-scale `#172` |
| **Total** | **59** | Every open PR audited from its actual diff, commits, and comments |

### Preserved Upstream & Community Contributors

Original git `--author` metadata and `Upstream-PR: harveyai/harvey-labs#<N>` trailers are preserved for all 17 contributors:
- `Agochar Bhatia <as7bhati@uwaterloo.ca>` (#237)
- `aoright <102943475+aoright@users.noreply.github.com>` (#137)
- `calvinqi <13633268+calvinqi@users.noreply.github.com>` (#262, #263, #264)
- `ChristianHPoe <chpoensgen@me.com>` (#87, #88, #89; co-authors preserved on #88)
- `Clementine Yang <clementine.yang.chasse.neige@gmail.com>` (#230, #231, #232, #233)
- `Enes Yilmaz <enesyilmaz5157@gmail.com>` (#98, #116)
- `Gavin McNally <132010438+Gavin-McNally@users.noreply.github.com>` (#223–#228)
- `hakkisagdic <11720433+hakkisagdic@users.noreply.github.com>` (#229)
- `JAESOL SHIN <ysys143@naver.com>` (#203)
- `Jean C. Martinez <63839563+zeitcow@users.noreply.github.com>` (#214)
- `kaarelkaarelson <kaarel.kaarelson@gmail.com>` (#221)
- `Lavneet Hora <31lavneet@gmail.com>` (#206)
- `nicksolarsoul <nick@solarsoul.life>` (#211, #212, #239)
- `Octavi Grau <octavigrau@gmail.com>` (#234)
- `prasanth <prasanth.pindi@nxtwave.co.in>` (#247)
- `Sam Redlich <samredlich@gmail.com>` (#198–#202)
- `Steven Obiajulu <steven@usejunior.com>` (#100)

---

## 3. Open Upstream Issues Resolved

### Phase 1 — Harness, Grader & Reporting
- **#258** (`1ac037803`): Mirrored `.docx` leading-paragraph sentinel (`Title`, `Subtitle`, `Author`, `Date`, `Abstract`, including stacked repeats) and unattributed tracked-change fix from PR #264 into `lab_core/sandbox/parsers/parse_doc.py` + regression tests for both scorer and sandbox parser.
- **#246** (`dfc14cc85`, `fadaf2fc7`): `sweep --eval-only` validates JSON, `n_grading_errors == 0`, and requested judge model(s) (preserving skip on legacy files without judge identity fields).
- **#260** (`1d6c51d17`): `charts.task_heatmap()` masks missing/unscored task cells as neutral gray `—`, sorts by observed mean, and appends `(k/N)` coverage when incomplete.
- **#141** (`f533e3c9e`): Scoped comparisons and failure propagation in `sweep.py` / `compare.py` (via PR #214).
- **#136** (`788ac9d36`): Brace-safe JSON extraction via `json.JSONDecoder().raw_decode()` in `Judge._parse_json()` (via PR #137).
- **#104** (`c7a6b5417`): Provider-prefixed judge model IDs + recursive `additionalProperties` stripping for Gemini `response_schema` (via PR #100).
- **#210** (`0653c802b`, `bf5513762`, `a49721868`): Word headers, footers, and VML watermarks surfaced (PR #212), `deliverable_matches` provenance recorded in `scores.json` (PR #211), and Word `w:numPr` auto-numbering materialized in both the host grader and in-sandbox `parse-doc` (`a49721868`).

### Phase 2 — Tasks, Rubrics & Source Documents
- **#256** (`4fb7c356b`): Replaced hardcoded totals in `fee-calculation-q2q3-2023.xlsx` with live `SUM`/`SUMIF` formulas and exact cached values (`$41,910,000` AUM inflation, `$85,691.25`/qtr, `$171,382.50` combined); reconciled `C-020`, `C-022`, `C-026`, `C-031`, `C-032`, `C-033`, `C-034`, `C-047`, `C-051`.
- **#245** (`a3fd9d176`): Corrected withdrawn EU AI Liability Directive proposal (`COM(2022) 496 final`, withdrawn Oct 2025 `OJ C/2025/5423`), Directive (EU) 2024/2853 (revised PLD), PLD Arts. 4(18)/8(2) & 15, and AI Act Art. 73 across 3 Office docs and `task.json`.
- **#209** (`da2c07f69`): Applied all 9 verified fixes across 6 drafting tasks (`draft-initial-voluntary-self`, `draft-first-day-motions-package`, `draft-guaranty-agreement`, `draft-action-by-incorporator`, `draft-fee-letter`, `draft-response-to-sec-wells-notice`).
- **#191** (`4e25a8e2f`): Removed fabricated `ECF No. 18–34` / `25-cv-03841` recitals from `tasks/firm-knowledge/dms/matters/1011-00004/Pleadings/proposed-order-preliminary-injunction.docx` and clarified filed motions in `firm-knowledge/tasks/113/task.json`.
- **#165** (`41cb06403`, PR #231): Deleted ungrounded `C-048` ("Canopy" in redline).
- **#152** (`cb4925a94`, PR #206 adapted): Removed ungrounded `$31M` escrow **and** ungrounded `$620M` EV; grounded criteria in `reserve-schedule.xlsx` and deleted `C-048`.
- **#129** (`3fe7e9a1c`): `C-002` accepts Bridgewater Capital Partners LLC, Calverley Capital Partners LLC, or both with discrepancy noted.
- **#115** (`510c760ce`): `C-034` corrected to 2023 DOJ/FTC Merger Guidelines thresholds (`HHI > 1,800` and `ΔHHI > 100`; combined share `> 30%` and `ΔHHI > 100`).
- **#79** (`33bd93dac`, PR #98): Removed 7 disjoint Athena/MedBridge/Cumulon files from `draft-supervisory-authority-breach-notification`.

---

## 4. LAB 2.0 Sample Integration & `tasks/verified-v1.json`

- **Source:** `harveyai/legalagentbenchmark-2.0` (MIT License, ungated, downloaded directly via HTTPS and verified byte-for-byte with **0 Git LFS pointers**).
- **Converted tasks (`2fe923b4c`):**
  - `tasks/lab2-samples/litigation-sample/` — *Draft Witness Interview Outline* (67 docs, 68 criteria)
  - `tasks/lab2-samples/transactional-sample/` — *Draft Disclosure Schedules* (54 docs, 44 criteria)
  - Attribution file placed outside `documents/` at [tasks/lab2-samples/ATTRIBUTION.md](tasks/lab2-samples/ATTRIBUTION.md).
- **Extraction verification:** All **121** LAB 2.0 documents (`.docx`: 9, `.eml`: 52, `.pdf`: 51, `.pptx`: 2, `.xlsx`: 7) passed ZIP/XML integrity, `read_file_as_text`, sandbox `parse_doc`, and leading-NUL binary-guard checks with **0 issues**.
- **Manifest:** [tasks/verified-v1.json](tasks/verified-v1.json) lists **22 verified tasks across 17 practice areas** (20 audited LAB 1.0 tasks + 2 LAB 2.0 samples), runnable via `--verified` in `lab_core.utils.list_tasks`, `lab_core.utils.sweep`, and `lab_core.evaluation.compare`.

### Post-Audit Follow-Up Fixes (Included in `v0.2.0-verified` = `9a6c78332`)
1. **MIME-aware `.eml` reading (`e278ed77d`):** `format_eml_bytes()` in `lab_core/harness/tools.py` decodes multipart headers, body text, and nested `message/rfc822` forwards while replacing raw base64 attachments with an `[Attachments]` manifest across all 33 multipart LAB 2.0 `.eml` files (max output 4,174 chars, zero base64 leaks), keeping all 5,783 single-part LAB 1.0 `.eml` files byte-identical.
2. **Sandbox `parse-doc` freshness & `LAB_SANDBOX_REMOTE_IMAGE` (`e278ed77d`):** Marked `lab_core/sandbox/parsers/parse_doc.py` executable and bind-mounted it read-only at `/usr/local/bin/parse-doc:ro` in `Sandbox._start_container()` so pre-pulled upstream images run `#258` fixes immediately. Added `LAB_SANDBOX_REMOTE_IMAGE` support (`local`/`none`/`build` skips pulling and builds from `lab_core/sandbox/Dockerfile`) in `sandbox.py` and `scripts/setup.sh`.
3. **Unified `--verified` leaderboard dashboard (`b09eb513d`):** Added `compare_verified()` / `compare --verified` and routed `sweep --verified` to `["--verified"]`, outputting one dashboard at `results/comparisons/_verified/comparison.html`.
4. **Remaining 2 malformed `.docx` XML repairs (`3160eba4f`):** Escaped bare `&` in `assumed-and-excluded-liabilities-schedule.docx` (`Cromdale &amp; Oakvale Capital, Inc.`) and `employee-census.docx` (`Calverley &amp; Whitcroft LLP`) under `corporate-ma/draft-asset-purchase-agreement/scenario-01/documents/` and added both to `tests/test_source_office_xml.py` (9/9 total, 0 malformed XML/ZIP across all 54,305 Office files in `tasks/`).
5. **VSD `15 CFR § 744.6` alignment & changelog normalization (`3160eba4f`, `9a6c78332`):** Aligned the 3 `§ 744.6` sentences in `emcp-manual-excerpts.docx`, `internal-investigation-memo.docx`, and `thornbury-preliminary-assessment.docx` plus `C-035`/`C-076` (making the `§ 744.6` remark explicitly optional in `C-076`) in `international-trade-sanctions/draft-initial-voluntary-self/`, and normalized all fork entries in `CHANGELOG.md` to merge date `2026-12-23`.

### Post-`v0.2.0-verified` & `v1.6.0` OpenLawBench Enhancements
1. **Continuous Macro Criterion Score headline + strict tiers + Decisions Register audit:** Replaced binary task All-Pass (`1.0` iff 100% pass, else `0.0`) with one clean, unadjusted continuous criterion-fraction score (`score = n_passed / n_criteria` in `scoring.py` and `scores.json`), and ranked multi-task leaderboards and primary Pareto charts by **Macro Criterion Score** (`Score (macro)`, equal weight per task) while retaining **`All-pass (macro)`**, **`≤1 Miss`**, **`≤2 Miss`**, and **`Passed (micro)`** side-by-side. Added `output/decisions_register.md` in `system_prompt.md` (isolated from deliverable matching and Step-1 grading) with a cached two-step failure-only judge audit (`decisions_register_check.txt`) classifying missed criteria into `considered_justified`, `considered_unjustified`, and `unconsidered` in `scores.json`, `scores_dual.json`, and `report.html` without adjusting leaderboard scores.
2. **Unified `.xlsx` formula/note recovery & Word `w:numPr` numbering (`a49721868`):** Unified `.docx` and `.xlsx` extraction through `lab_core.sandbox.parsers.parse_doc` (`prepare_docx_for_pandoc` and `extract_xlsx_text`) so both the host grader (`scoring.py`) and in-sandbox `parse-doc` recover uncached `.xlsx` formula values/expressions and cell notes and materialize Word `w:numPr` auto-numbering (completing Issue #210).
3. **Custom models & task quarantine (`54fabb7f6`):** Added `sweep --custom-model PROVIDER/MODEL[:EFFORT]`, `compare --allow-unknown-models` / `LAB_ALLOW_UNKNOWN_MODELS=1`, and `LAB_MODEL_PRICING` for OpenRouter, vLLM/SGLang (`chat-completions/*`), and unpriced models. Added `tasks/quarantined-v1.json` (starting with Issue #255) with `lab_core.utils.manifests`: multi-task sweeps skip quarantined tasks unless `--include-quarantined`, direct selection runs with a warning, and `list_tasks`/`describe_task` flag them.
4. **`lab-*` console script entry points (`78a8c7ac8`, `bd7a3ae6d`):** Registered `lab-run`, `lab-eval`, `lab-report`, `lab-compare`, `lab-sweep`, `lab-tasks`, `lab-describe`, and `lab-lint-rubrics` under `[project.scripts]` in `pyproject.toml`.
5. **Judge prompt caching & cache-friendly scheduling (`bc551f490`):** Marked the shared task + deliverable prefix with an Anthropic ephemeral `cache_control` breakpoint, scheduled one criterion per deliverable set first to warm provider caches before concurrent fan-out, and converted each deliverable once per scoring run (verdict inputs unchanged).
6. **Opt-in dual-judge tie-breaker (`5a30704ef`):** Added `run_eval --tiebreaker MODEL` and `sweep --tiebreaker MODEL` for dual-judge runs. Grades only criteria where the two panel judges disagree (skipping the third judge on full agreement) and writes a 2-of-3 majority summary in `scores_dual.json`'s `tiebreaker` block without altering existing dual fields; `sweep --eval-only` validates tie-breaker model identity and `majority_n_grading_errors == 0`.
7. **Reporting & rubric QA (`bd7a3ae6d`):** Added Near-Pass Rates (`≤1` and `≤2` missed criteria), explicit macro vs. micro labeling on leaderboard tables and Pareto/bar chart axes, and per-model exact-vs-fuzzy deliverable match shares in `compare.py`, `charts.py`, and `report.py`. Added `lab_core.utils.lint_rubrics` (`lab-lint-rubrics`): passes strictly on all 22 `verified-v1` tasks (1,217 criteria, 0 issues; enforced in `tests/test_verified_manifest.py`) and produces a warning-only triage report across the full 2,012-task corpus (114,501 criteria: 0 duplicate IDs, 3,843 non-`C-NNN` IDs, 8,856 criteria missing `PASS if`/`FAIL` clauses across 371 tasks). Updated `CONTRIBUTING.md`, `README.md`, and `docs/` for **OpenLawBench** (`sure-scale/open-law-bench`, `lab-core` `v1.6.0`).

*(Note on external corpus scan `task-930`: the background corpus-wide scan process PID 51806 exited without flushing output to `task-930.log` (0 bytes), so the full corpus-wide uncached-`.xlsx` scan remains queued for `verified-v2`.)*

---

## 5. Verification Results

| Stage | Static Checks (`ruff` / `ty`) | Full `pytest tests/ -q` | Wheel Build & `check_wheel.py` | Isolated Wheel Smoke Test |
| --- | --- | --- | --- | --- |
| Baseline (`v1.5.0`) | Passed / Passed | `13107 passed, 63 skipped, 33 subtests passed` | — | — |
| `v0.1.0-harness` (`fadaf2fc7`) | Passed / Passed | `13250 passed, 66 skipped, 33 subtests passed` | `OK: 74 members, 175,835 bytes, v1.5.0` | `Ran 3 tests in 6.776s — OK` |
| Initial Phase 2 (`7c070de66`) | Passed / Passed | `13274 passed, 66 skipped, 33 subtests passed` | `OK: 74 members, 176,087 bytes, v1.5.0` | `Ran 3 tests in 7.553s — OK` |
| Phase 3 (`bfab54b12`) | Passed / Passed | `13275 passed, 66 skipped, 33 subtests passed` | Verified | Verified |
| `v0.2.0-verified` (`9a6c78332`, post-audit) | Passed / Passed | `13285 passed, 66 skipped, 33 subtests passed` | `OK: 74 members, 180,932 bytes, v1.5.0` | `Ran 3 tests in 6.546s — OK` |
| Post-`v0.2.0` (`c53c09c1e`) | Passed / Passed | `13327 passed, 66 skipped, 37 subtests passed` | — | — |
| `v1.6.0` (OpenLawBench public release) | Passed / Passed | `13331 passed, 66 skipped, 37 subtests passed` | `OK: 79 members, 209,281 bytes, v1.6.0` | Verified |

*(Live API tests remain skipped offline; `--podman` container tests remain skipped in offline CI.)*

---

## 6. Items Needing Human Review & `verified-v2` Queue

1. **Issue #255 (`employment-labor/identify-issues-in-warn-act-notice`) — Quarantined (`tasks/quarantined-v1.json`) & Excluded from `verified-v1.json`:**
   - Forensic git-history audit proved Greenbriar Healthcare documents **never existed** in `harveyai/harvey-labs`:
     - `813305193` (initial commit): 17 manufacturing files (8 Greenleaf + 9 Ridgeline, with `sandusky-headcount-roster.xlsx` containing 0 employee rows) + earlier 29-criterion `task.json`.
     - `01983e975` (`#63`): deleted all 17 files and rewrote `task.json` to the 49-criterion Greenbriar Healthcare rubric.
     - `1e3d441aa` (`#67`): re-added the exact byte-identical 17 manufacturing files.
   - Decision required: either obtain/author a coherent Greenbriar package upstream, or rewrite `task.json` strictly for the 8 complete Greenleaf files (dropping the 9 Ridgeline files).
2. **Score-affecting / provider-selecting options (intentionally NOT implemented without explicit decision):**
   - Opt-in two-stage hallucination gate (lister → skeptic over `.docx` deliverables, citations out of scope; requires choosing a judge provider/model).
   - Opt-in N-judge panel profile (e.g., 3-judge fractional credit).
   - Opt-in `--strict-deliverables` exact-filename mode for AA LAB-AA comparability.
   - Opt-in full-instructions judge context profile (changes verdicts; requires separate `CHANGELOG.md` entry).
3. **Optional polish noted during Phase 2:**
   - `draft-action-by-incorporator` `C-043` (Term Sheet §§ 2/7(d)/10 tension with angel-investor buffer — accurate as written, optional enhancement).
   - `firm-knowledge` comments inside `#191` mentioning **Task 157** (`1006-00008` unsigned APA) and **Task 011** (`1007-00001` EBITDA add-backs).
   - `draft-challenge-to-arbitrator-appointment` `C-018`/`C-036` minor phrasing consistency; `vendor-master-list.xlsx` `V-018`/`V-048` `"Marcus Wentworth"` typo in `#256`; `investors-rights-agreement.docx` Exhibit A `6,999,000` share-count typo in `#198`.
   - `PR #202` `C-002`: Myitkyina Optical Systems vs. RSN ultimate military end-user phrasing nuance.
   - `PR #229` Docker runtime: tested offline via mocked `subprocess.run`; run one live Docker smoke task before recommending Docker on Linux rootful setups.
4. **Queued open upstream issues & QA signals for `verified-v2`:** `#80` (market-definition memo missing docs), `#146` & `#147` (`firm-knowledge` v3 allowlists / escrow-pct), `#257` (corpus-wide `.xlsx` formulas + cached values; `task-930.log` did not complete), and the `lab-lint-rubrics --all` triage list (371 tasks with non-`C-NNN` IDs or missing `PASS if`/`FAIL` phrasing).
5. **Deferred PRs to revisit:** `#139` (i18n task metadata), `#78` (CourtListener citation checker), `#46` / `#112` (Harbor integration), `#254` (`docform` dependency vetting), `#153` / `#107` / `#49` (new task families pending legal review).

---

## 7. Public Release & Remote Configuration

Published publicly at **`https://github.com/sure-scale/open-law-bench`**:

```bash
# Remotes:
#   origin    https://github.com/sure-scale/open-law-bench.git
#   upstream  https://github.com/harveyai/harvey-labs.git (push: DISABLED)

git status
git log --oneline upstream/main..HEAD
git tag -l
```

*(Note: `.github/workflows/release.yml` triggers on clean semver `vX.Y.Z` tags matching `pyproject.toml` (`v1.6.0`), building and attaching `lab_core-1.6.0-py3-none-any.whl` and `SHA256SUMS` to the GitHub Release. `.github/workflows/build-sandbox-image.yml` targets `${{ github.repository_owner }}/lab-sandbox`, and `.github/CODEOWNERS` does not ping upstream Harvey AI engineers.)*
