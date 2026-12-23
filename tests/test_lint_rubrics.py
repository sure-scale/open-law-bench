"""Tests for lab_core.utils.lint_rubrics."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lab_core.utils import lint_rubrics


def test_lint_task_config_flags_duplicates_ids_and_missing_pass_fail():
    config = {
        "criteria": [
            {
                "id": "C-001",
                "match_criteria": "PASS if the memo cites Section 3. FAIL if omitted.",
            },
            {
                "id": "C-001",
                "match_criteria": "PASS if accurate. Otherwise FAIL.",
            },
            {
                "id": "C003",
                "match_criteria": "PASS if disclosed. FAIL only if contradicted.",
            },
            {
                "id": "C-004",
                "match_criteria": "Identifies the closing date.",
            },
        ]
    }

    issues = lint_rubrics.lint_task_config("area/sample-task", config)
    by_code = {(issue.criterion_id, issue.code) for issue in issues}
    assert by_code == {
        ("C-001", "duplicate_id"),
        ("C003", "non_standard_id"),
        ("C-004", "missing_pass_fail"),
    }


def test_lint_task_config_skips_pass_fail_only_for_declarative_dms_tasks():
    config = {
        "docs_dir": "../../dms",
        "criteria": [
            {"id": "C-001", "match_criteria": "Identifies matter 1010-00005."},
            {"id": "C-001", "match_criteria": "Duplicate ID still flagged."},
        ],
    }

    issues = lint_rubrics.lint_task_config(
        "firm-knowledge/tasks/113",
        config,
        skip_declarative_pass_fail=True,
    )
    assert [(i.criterion_id, i.code) for i in issues] == [("C-001", "duplicate_id")]

    strict_issues = lint_rubrics.lint_task_config(
        "firm-knowledge/tasks/113",
        config,
        skip_declarative_pass_fail=False,
    )
    assert sum(1 for i in strict_issues if i.code == "missing_pass_fail") == 2


def _write_task(tasks_root: Path, task_id: str, criteria: list[dict]) -> None:
    task_dir = tasks_root / task_id
    task_dir.mkdir(parents=True)
    (task_dir / "task.json").write_text(
        json.dumps({"title": task_id, "instructions": "do it", "criteria": criteria}),
        encoding="utf-8",
    )


def test_cli_verified_strict_vs_all_warning_only(tmp_path, monkeypatch, capsys):
    tasks_root = tmp_path / "tasks"
    _write_task(
        tasks_root,
        "tax/good-task",
        [{"id": "C-001", "match_criteria": "PASS if complete. FAIL if missing."}],
    )
    _write_task(
        tasks_root,
        "contracts/legacy-task",
        [{"id": "C001", "match_criteria": "No explicit pass/fail clause."}],
    )
    (tasks_root / "verified-v1.json").write_text(
        json.dumps({"tasks": [{"id": "tax/good-task"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(lint_rubrics.paths, "tasks_dir", lambda: tasks_root)
    monkeypatch.setattr("lab_core.utils.manifests.paths.tasks_dir", lambda: tasks_root)

    # --verified passes strictly when verified tasks are clean.
    lint_rubrics.main(["--verified"])
    assert "verified-v1 · STRICT" in capsys.readouterr().out

    # --all defaults to warning-only (exit 0) even with corpus issues, and supports --json.
    lint_rubrics.main(["--all", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["strict"] is False
    assert payload["stats"]["non_standard_id"] == 1
    assert payload["stats"]["missing_pass_fail"] == 1

    # --all --strict exits non-zero when issues exist.
    with pytest.raises(SystemExit) as exc:
        lint_rubrics.main(["--all", "--strict"])
    assert exc.value.code == 1
