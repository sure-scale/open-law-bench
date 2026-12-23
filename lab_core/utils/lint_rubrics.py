"""Rubric structure linter for benchmark tasks.

Checks rubric criteria for:
  - duplicate_id:      repeated criterion IDs within a task
  - non_standard_id:   criterion IDs not matching C-NNN
  - missing_pass_fail: match_criteria lacking an explicit PASS if / FAIL clause

Default behavior:
  - `--verified` runs in strict mode (non-zero exit on any issue across tasks/verified-v1.json)
  - `--all` (default) produces a warning-only triage report across the full corpus (exit 0
    unless `--strict` is passed)

Usage:
    uv run python -m lab_core.utils.lint_rubrics --verified
    uv run python -m lab_core.utils.lint_rubrics --all
    uv run python -m lab_core.utils.lint_rubrics --area corporate-ma --json
"""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import sys

from lab_core import paths
from lab_core.utils.manifests import verified_task_ids
from lab_core.utils.stdio import force_utf8_stdio

STANDARD_ID_RE = re.compile(r"^C-\d{3}$")
PASS_IF_RE = re.compile(r"\bPASS\s+if\b")
FAIL_CLAUSE_RE = re.compile(r"\b(?:FAIL\s+(?:only\s+)?if|Otherwise\s+FAIL)\b")


@dataclass(frozen=True)
class RubricLintIssue:
    task_id: str
    criterion_id: str
    code: str
    message: str


def _is_declarative_rubric(task_id: str, config: dict) -> bool:
    """True for shared-DMS declarative retrieval tasks (firm-knowledge)."""
    return task_id.startswith("firm-knowledge/") or bool(config.get("docs_dir"))


def lint_task_config(
    task_id: str,
    config: dict,
    *,
    skip_declarative_pass_fail: bool = False,
) -> list[RubricLintIssue]:
    """Lint one parsed task.json dictionary and return any structural issues."""
    criteria = config.get("criteria", [])
    if not isinstance(criteria, list):
        return []

    check_pass_fail = not (skip_declarative_pass_fail and _is_declarative_rubric(task_id, config))
    seen_ids: set[str] = set()
    issues: list[RubricLintIssue] = []

    for index, criterion in enumerate(criteria):
        if not isinstance(criterion, dict):
            continue
        cid = str(criterion.get("id", f"<index:{index}>"))
        if cid in seen_ids:
            issues.append(
                RubricLintIssue(
                    task_id=task_id,
                    criterion_id=cid,
                    code="duplicate_id",
                    message=f"Duplicate criterion ID {cid!r}",
                )
            )
        else:
            seen_ids.add(cid)

        if not STANDARD_ID_RE.fullmatch(cid):
            issues.append(
                RubricLintIssue(
                    task_id=task_id,
                    criterion_id=cid,
                    code="non_standard_id",
                    message=f"Criterion ID {cid!r} does not match C-NNN",
                )
            )

        if check_pass_fail:
            mc = str(criterion.get("match_criteria", ""))
            has_pass = bool(PASS_IF_RE.search(mc))
            has_fail = bool(FAIL_CLAUSE_RE.search(mc))
            if not (has_pass and has_fail):
                missing = []
                if not has_pass:
                    missing.append("PASS if")
                if not has_fail:
                    missing.append("FAIL if / Otherwise FAIL")
                issues.append(
                    RubricLintIssue(
                        task_id=task_id,
                        criterion_id=cid,
                        code="missing_pass_fail",
                        message=f"match_criteria missing {' and '.join(missing)}",
                    )
                )

    return issues


def discover_all_task_ids(tasks_root: Path | None = None) -> list[str]:
    """Return sorted relative task IDs for every task.json under tasks_root."""
    root = tasks_root if tasks_root is not None else paths.tasks_dir()
    if not root.is_dir():
        return []
    task_ids = []
    for task_json in sorted(root.rglob("task.json")):
        rel = task_json.parent.relative_to(root)
        if len(rel.parts) >= 2:
            task_ids.append(rel.as_posix())
    return task_ids


def lint_tasks(
    task_ids: Sequence[str],
    *,
    tasks_root: Path | None = None,
    skip_declarative_pass_fail: bool = False,
) -> tuple[list[RubricLintIssue], dict[str, int]]:
    """Lint the given task IDs and return (issues, summary_stats)."""
    root = tasks_root if tasks_root is not None else paths.tasks_dir()
    all_issues: list[RubricLintIssue] = []
    tasks_with_issues: set[str] = set()
    criteria_checked = 0
    counts: Counter[str] = Counter()

    for task_id in task_ids:
        config_path = root / task_id / "task.json"
        if not config_path.is_file():
            continue
        config = json.loads(config_path.read_text(encoding="utf-8"))
        criteria = config.get("criteria", [])
        if isinstance(criteria, list):
            criteria_checked += len(criteria)
        task_issues = lint_task_config(
            task_id,
            config,
            skip_declarative_pass_fail=skip_declarative_pass_fail,
        )
        if task_issues:
            tasks_with_issues.add(task_id)
            all_issues.extend(task_issues)
            for issue in task_issues:
                counts[issue.code] += 1

    stats = {
        "tasks_checked": len(task_ids),
        "criteria_checked": criteria_checked,
        "tasks_with_issues": len(tasks_with_issues),
        "total_issues": len(all_issues),
        "duplicate_id": counts["duplicate_id"],
        "non_standard_id": counts["non_standard_id"],
        "missing_pass_fail": counts["missing_pass_fail"],
    }
    return all_issues, stats


def main(argv: Sequence[str] | None = None) -> None:
    force_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Lint rubric criteria structure (C-NNN IDs, PASS/FAIL clauses, duplicate IDs)"
    )
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument(
        "--verified",
        action="store_true",
        help="Lint tasks/verified-v1.json (strict mode by default)",
    )
    scope.add_argument(
        "--all",
        action="store_true",
        help="Lint the full tasks/ corpus (warning-only by default)",
    )
    scope.add_argument("--area", help="Lint all tasks in one practice area")
    scope.add_argument("--task", help="Lint a single task ID")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if any lint issues are found (default for --verified)",
    )
    parser.add_argument(
        "--include-declarative",
        action="store_true",
        help="Also enforce PASS/FAIL phrasing on legacy declarative tasks without deliverables",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON output")
    parser.add_argument(
        "--max-examples",
        type=int,
        default=20,
        help="Maximum sample issues to print in text mode (default: 20)",
    )
    args = parser.parse_args(argv)

    if args.verified:
        task_ids = verified_task_ids()
        strict = True
        skip_declarative = not args.include_declarative
        scope_label = "verified-v1"
    elif args.task:
        task_ids = [args.task]
        strict = args.strict
        skip_declarative = not args.include_declarative
        scope_label = args.task
    elif args.area:
        all_ids = discover_all_task_ids()
        task_ids = [tid for tid in all_ids if tid.startswith(f"{args.area}/")]
        strict = args.strict
        skip_declarative = not args.include_declarative
        scope_label = args.area
    else:
        task_ids = discover_all_task_ids()
        strict = args.strict
        skip_declarative = False
        scope_label = "all"

    issues, stats = lint_tasks(
        task_ids,
        skip_declarative_pass_fail=skip_declarative,
    )

    if args.json:
        area_counts = Counter(issue.task_id.split("/", 1)[0] for issue in issues)
        payload = {
            "scope": scope_label,
            "strict": strict,
            "stats": stats,
            "issues_by_area": dict(area_counts.most_common()),
            "issues": [asdict(issue) for issue in issues],
        }
        print(json.dumps(payload, indent=2))
    else:
        mode = "STRICT" if strict else "WARNING-ONLY"
        print(
            f"Rubric structure lint [{scope_label} · {mode}]: "
            f"{stats['tasks_checked']} tasks, {stats['criteria_checked']:,} criteria"
        )
        print(
            f"  duplicate_id:      {stats['duplicate_id']}\n"
            f"  non_standard_id:   {stats['non_standard_id']}\n"
            f"  missing_pass_fail: {stats['missing_pass_fail']}\n"
            f"  tasks_with_issues: {stats['tasks_with_issues']}"
        )
        if issues:
            area_counts = Counter(issue.task_id.split("/", 1)[0] for issue in issues)
            top_areas = ", ".join(f"{area}: {count}" for area, count in area_counts.most_common(8))
            print(f"  top areas: {top_areas}")
            if args.max_examples > 0:
                print(f"\nSample issues (up to {args.max_examples}):")
                for issue in issues[: args.max_examples]:
                    print(f"  [{issue.code}] {issue.task_id} {issue.criterion_id}: {issue.message}")
                if len(issues) > args.max_examples:
                    print(f"  ... and {len(issues) - args.max_examples:,} more")

    if strict and issues:
        sys.exit(1)


if __name__ == "__main__":
    main()
