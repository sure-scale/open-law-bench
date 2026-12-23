"""Generate a human-readable HTML report from a scored benchmark run.

Usage:
    uv run python -m lab_core.evaluation.report --run-id real-estate/extract-psa-key-terms/scenario-01/claude-opus-4-6-high/20260428-142301
    # Writes results/<run-id>/report.html
"""

import argparse
from html import escape
import json
from pathlib import Path

from lab_core import paths
from lab_core.utils.stdio import force_utf8_stdio


def summarize_deliverable_matches(
    deliverable_matches: dict[str, dict[str, str | None]] | None,
) -> dict[str, int]:
    """Count exact, fallback/fuzzy, and missing deliverable matches."""
    exact = 0
    fallback = 0
    missing = 0
    if isinstance(deliverable_matches, dict):
        for match in deliverable_matches.values():
            if not isinstance(match, dict):
                continue
            method = match.get("method")
            if method == "exact":
                exact += 1
            elif method in {"only_file_with_extension", "fuzzy", "llm"}:
                fallback += 1
            elif method == "missing":
                missing += 1
    return {
        "exact": exact,
        "fallback": fallback,
        "missing": missing,
        "total": exact + fallback + missing,
    }


def _normalize_dual_scores(dual: dict) -> dict:
    """Flatten a dual-judge aggregate into the single-judge report shape.

    A criterion is reported as passing only when every judge passed it.
    Reasoning from each judge is concatenated and prefixed with its model.
    """
    per_judge = dual.get("per_judge", {})
    judges = dual.get("judges") or list(per_judge)

    # Index each judge's criteria by ID, then use the first judge's order.
    by_judge: dict[str, dict[str, dict]] = {}
    for judge_model, scores in per_judge.items():
        by_judge[judge_model] = {
            criterion["id"]: criterion
            for criterion in scores.get("criteria_results", [])
        }

    first = per_judge.get(judges[0], {}) if judges else {}
    merged_criteria = []
    for criterion in first.get("criteria_results", []):
        criterion_id = criterion["id"]
        verdicts = []
        reasonings = []
        for judge_model in judges:
            judge_criterion = by_judge.get(judge_model, {}).get(criterion_id)
            if judge_criterion is None:
                continue
            verdicts.append(judge_criterion.get("verdict") == "pass")
            reasonings.append(
                f"[{judge_model}] {judge_criterion.get('reasoning', '')}"
            )
        merged_criteria.append({
            "id": criterion_id,
            "title": criterion.get("title", criterion_id),
            "verdict": "pass" if verdicts and all(verdicts) else "fail",
            "reasoning": "\n\n".join(reasonings),
        })

    doc_coverage = {}
    deliverable_matches = {}
    for scores in per_judge.values():
        if not doc_coverage and scores.get("doc_coverage"):
            doc_coverage = scores["doc_coverage"]
        if not deliverable_matches and scores.get("deliverable_matches"):
            deliverable_matches = scores["deliverable_matches"]

    return {
        "run_id": dual.get("run_id", ""),
        "task": dual.get("task", ""),
        "judge_model": " + ".join(judges),
        "scored_at": dual.get("scored_at", ""),
        "score": dual.get("dual_criterion_pass", 0.0),
        "criteria_results": merged_criteria,
        "doc_coverage": doc_coverage,
        "deliverable_matches": deliverable_matches,
    }


def generate_report(run_id: str) -> Path:
    run_dir = paths.results_dir() / run_id
    scores_path = run_dir / "scores.json"
    if scores_path.exists():
        scores = json.loads(scores_path.read_text(encoding="utf-8"))
    else:
        dual_path = run_dir / "scores_dual.json"
        if not dual_path.exists():
            raise FileNotFoundError(
                f"No scores.json or scores_dual.json in {run_dir}"
            )
        dual = json.loads(dual_path.read_text(encoding="utf-8"))
        scores = _normalize_dual_scores(dual)

    cov = scores.get("doc_coverage", {})
    deliverable_matches = scores.get("deliverable_matches") or {}
    match_counts = summarize_deliverable_matches(deliverable_matches)
    criteria = scores.get("criteria_results", [])
    passed = sum(1 for c in criteria if c["verdict"] == "pass")
    total = len(criteria)
    all_pass = total > 0 and passed == total

    deliverables_html = ""
    if match_counts["total"] > 0:
        exact_pct = match_counts["exact"] / match_counts["total"]
        fallback_pct = match_counts["fallback"] / match_counts["total"]
        missing_pct = match_counts["missing"] / match_counts["total"]
        rows_html = []
        for expected_name, match in deliverable_matches.items():
            if not isinstance(match, dict):
                continue
            matched_file = match.get("file") or "—"
            method = match.get("method") or "unknown"
            rows_html.append(
                f"<li><code>{escape(str(expected_name))}</code> &rarr; "
                f"<code>{escape(str(matched_file))}</code> ({escape(str(method))})</li>"
            )
        deliverables_html = (
            f"<h2>Deliverable Matching</h2>\n"
            f"<p class=\"meta\">Exact: {match_counts['exact']}/{match_counts['total']} ({exact_pct:.0%}) "
            f"&middot; Fallback/fuzzy: {match_counts['fallback']}/{match_counts['total']} ({fallback_pct:.0%}) "
            f"&middot; Missing: {match_counts['missing']}/{match_counts['total']} ({missing_pct:.0%})</p>\n"
            f"<ul>{''.join(rows_html)}</ul>\n"
        )

    criteria_html = []
    for c in criteria:
        verdict = c["verdict"]
        badge_cls = "badge-found" if verdict == "pass" else "badge-missed"
        badge_text = {"pass": "PASS", "error": "ERROR"}.get(verdict, "FAIL")
        reasoning = c.get("reasoning", "")

        criteria_html.append(f"""
<details>
  <summary>
    <span class="badge {badge_cls}">{badge_text}</span>
    <span class="title">{c.get('title', c.get('id', ''))}</span>
    <span style="font-size:0.8rem;color:#999">{c.get('id', '')}</span>
  </summary>
  <div class="inner">
    <div class="field">
      <div class="field-label">Judge reasoning</div>
      <div class="reasoning">{reasoning}</div>
    </div>
  </div>
</details>""")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Agent Evaluation — {scores['run_id']}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
         max-width: 960px; margin: 40px auto; padding: 0 24px;
         color: #1a1a1a; line-height: 1.5; }}
  h1 {{ font-size: 1.4rem; margin-bottom: 4px; }}
  .meta {{ color: #666; font-size: 0.85rem; margin-bottom: 32px; }}
  .stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px;
            margin-bottom: 40px; }}
  .stat {{ background: #f5f5f5; border-radius: 8px; padding: 16px; text-align: center; }}
  .stat .value {{ font-size: 2rem; font-weight: 700; }}
  .stat .label {{ font-size: 0.75rem; color: #666; text-transform: uppercase;
                  letter-spacing: 0.05em; margin-top: 4px; }}
  h2 {{ font-size: 1.1rem; border-bottom: 2px solid #eee; padding-bottom: 8px;
        margin-top: 40px; }}
  details {{ border: 1px solid #e0e0e0; border-radius: 6px;
             margin-bottom: 8px; overflow: hidden; }}
  details[open] {{ border-color: #b0b0b0; }}
  summary {{ padding: 12px 16px; cursor: pointer; list-style: none;
             display: flex; align-items: center; gap: 10px;
             background: #fafafa; user-select: none; }}
  summary::-webkit-details-marker {{ display: none; }}
  summary::before {{ content: '▶'; font-size: 0.7rem; color: #999;
                     transition: transform 0.15s; flex-shrink: 0; }}
  details[open] summary::before {{ transform: rotate(90deg); }}
  .inner {{ padding: 16px; background: white; border-top: 1px solid #e0e0e0; }}
  .badge {{ display: inline-block; border-radius: 4px; padding: 2px 8px;
            font-size: 0.75rem; font-weight: 600; text-transform: uppercase;
            letter-spacing: 0.04em; flex-shrink: 0; }}
  .badge-found    {{ background: #d4edda; color: #155724; }}
  .badge-missed   {{ background: #f8d7da; color: #721c24; }}
  .badge-allpass  {{ background: #1a9850; color: #fff; font-size: 0.85rem; }}
  .badge-missed-any {{ background: #fdae61; color: #4a2a04; font-size: 0.85rem; }}
  .title {{ font-weight: 500; flex: 1; }}
  .field {{ margin-bottom: 10px; }}
  .field-label {{ font-size: 0.75rem; font-weight: 600; color: #666;
                  text-transform: uppercase; letter-spacing: 0.05em;
                  margin-bottom: 2px; }}
  .reasoning {{ background: #f8f9fa; border-left: 3px solid #dee2e6;
                padding: 10px 12px; font-size: 0.88rem; color: #444;
                border-radius: 0 4px 4px 0; }}
</style>
</head>
<body>

<h1>Agent Evaluation Report</h1>
<div class="meta">
  Run: <strong>{scores['run_id']}</strong> &nbsp;&middot;&nbsp;
  Task: {scores['task']} &nbsp;&middot;&nbsp;
  Judge: {scores['judge_model']} &nbsp;&middot;&nbsp;
  Scored: {scores['scored_at'][:10]}
</div>

<div class="stats">
  <div class="stat"><div class="value">{scores['score']:.2f}</div><div class="label">Score</div></div>
  <div class="stat"><div class="value">{passed}/{total}</div><div class="label">Criteria Passed</div></div>
  <div class="stat"><div class="value">{cov.get('documents_read', '\u2014')}/{cov.get('total_documents', '\u2014')}</div><div class="label">Doc Coverage</div></div>
  <div class="stat">
    <div class="value">
      <span class="badge {'badge-allpass' if all_pass else 'badge-missed-any'}">{'ALL PASS' if all_pass else f'MISSED {total - passed}'}</span>
    </div>
    <div class="label">All-pass (every criterion)</div>
  </div>
</div>

{deliverables_html}
<h2>Criteria ({passed} passed, {total - passed} failed)</h2>
{"".join(criteria_html)}

</body>
</html>"""

    out = run_dir / "report.html"
    out.write_text(html, encoding="utf-8")
    return out


# ── CLI ───────────────────────────────────────────────────────────────


def main():
    force_utf8_stdio()
    parser = argparse.ArgumentParser(description="Generate HTML report for a benchmark run")
    parser.add_argument("--run-id", required=True, help="Run ID to report on")
    args = parser.parse_args()

    out = generate_report(run_id=args.run_id)
    print(f"Report written to: {out}")


if __name__ == "__main__":
    main()
