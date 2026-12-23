## Summary
<!-- Briefly describe what changed and which issue/PR (if any) it addresses. -->

## Surface
- [ ] `harness` (tools, system prompt, skills, sandbox, agent loop)
- [ ] `grading` (judge, extraction, deliverable matching, scoring)
- [ ] `reporting` (comparison dashboards, sweep, charts)
- [ ] `adapter` (model provider adapter)
- [ ] `dataset` (`tasks/` instructions, rubrics, or source documents)
- [ ] `docs` / `ci` / `tests`

## Evidence-Backed Review Checklist
- [ ] **Primary-source verification** (for `dataset` PRs): every factual claim cites exact filenames/sections/cells in `documents/`.
- [ ] **Legal authority check** (if citing law): exact statute/regulation/rule subsection, jurisdiction, and in-force status verified.
- [ ] **Neutrality:** this change does not favor or penalize any specific model, provider, or legal AI product.
- [ ] **Document integrity** (if touching `.docx`/`.xlsx`/`.pptx`): valid ZIP/XML, recalculated cached `.xlsx` formula values, clean extraction through scorer and `parse_doc.py`, no non-matter files inside `documents/`.
- [ ] **Score-impact disclosure:** `CHANGELOG.md` updated (or explicitly not required for docs/CI-only changes).
- [ ] **Separation & attribution:** harness/grader changes are separated from `tasks/` changes; original authorship/MIT notices preserved.

## Verification Run
<!-- Paste exact commands and results. -->
- [ ] `uv run --no-sync ruff check .`
- [ ] `uv run --no-sync ty check`
- [ ] `uv run --no-sync pytest tests/ -q`
- [ ] `uv build --wheel && uv run --no-sync python scripts/check_wheel.py dist/lab_core-*.whl` (if `lab_core/` changed)
