"""Integration tests for evaluate_run() — the rubric-based eval pipeline.

Creates a synthetic run with known task.json (inline rubric with per-criterion
deliverables, instructions), calls evaluate_run() with a mock judge, and
verifies the scoring pipeline end-to-end.
"""
# ruff: noqa: F401

import json

import pytest
from pathlib import Path
from unittest.mock import MagicMock

from lab_core.evaluation.run_eval import JUDGE_MODELS, resolve_judge_models
from tests.conftest import BENCH_ROOT


def _make_synthetic_task_and_run(tmp_path, *, num_criteria=4):
    """Create a synthetic task directory with task.json and matching run output.

    The task.json follows the current schema:
      - title, instructions (inline)
      - criteria with id, title, match_criteria, weight, deliverables (filenames)

    Returns (markets_base, results_dir) where markets_base is the root
    that should replace BENCH_ROOT.
    """
    base = tmp_path / "bench"
    task_dir = base / "tasks" / "test-practice" / "test-task"
    task_dir.mkdir(parents=True)

    # Documents directory (required by load_task)
    docs = task_dir / "documents"
    docs.mkdir()
    (docs / "sample.txt").write_text("Sample document content.")

    # Build criteria
    criteria = []
    for i in range(1, num_criteria + 1):
        criteria.append({
            "id": f"C-{i:02d}",
            "title": f"Criterion {i}",
            "match_criteria": f"Agent output must cover topic {i}",
            "deliverables": ["memo.md"],
        })

    task_config = {
        "title": "Test Task",
        "instructions": "Write a memo analyzing the sample documents.",
        "criteria": criteria,
    }
    (task_dir / "task.json").write_text(json.dumps(task_config))

    # Create run directory with agent output
    results_dir = base / "results"
    run_dir = results_dir / "test-run"
    output_dir = run_dir / "output"
    output_dir.mkdir(parents=True)

    (output_dir / "memo.md").write_text(
        "# Analysis Memo\n\nThis memo covers all required topics."
    )
    (run_dir / "metrics.json").write_text(json.dumps({
        "input_tokens": 50000,
        "output_tokens": 10000,
        "wall_clock_seconds": 120,
    }))

    return base, results_dir


def _make_rubric_judge(verdicts):
    """Create a mock judge that returns verdicts in order for rubric_criterion prompts."""
    judge = MagicMock()
    judge.model = "mock-judge"
    call_idx = [0]

    def evaluate_from_file(prompt_name, variables):
        idx = call_idx[0]
        call_idx[0] += 1
        if idx < len(verdicts):
            return {"verdict": verdicts[idx], "reasoning": f"Mock reasoning {idx}"}
        return {"verdict": "fail", "reasoning": "default fallback"}

    judge.evaluate_from_file.side_effect = evaluate_from_file
    return judge


class TestEvaluateRun:
    """Test evaluate_run with synthetic agent output and mock judges."""

    @pytest.fixture
    def setup(self, tmp_path, monkeypatch):
        base, results_dir = _make_synthetic_task_and_run(tmp_path)
        monkeypatch.setenv("LAB_ROOT", str(base))
        return results_dir

    def _run_eval(self, setup, verdicts):
        import lab_core.evaluation.run_eval as re
        judge = _make_rubric_judge(verdicts)
        scores = re.evaluate_run(
            "test-run", "test-practice/test-task", judge
        )
        return scores, judge

    def test_returns_expected_keys(self, setup):
        scores, _ = self._run_eval(setup, ["pass"] * 4)
        expected_keys = {
            "run_id", "task", "judge_model", "scored_at",
            "score", "max_score", "summary", "criteria_results",
        }
        assert expected_keys.issubset(set(scores.keys()))

    def test_records_deliverable_matches(self, setup):
        scores, _ = self._run_eval(setup, ["pass"] * 4)
        assert scores["deliverable_matches"] == {"memo.md": {"file": "memo.md", "method": "exact"}}

    def test_score_in_range(self, setup):
        scores, _ = self._run_eval(setup, ["pass", "pass", "fail", "fail"])
        assert 0.0 <= scores["score"] <= 1.0

    def test_perfect_score(self, setup):
        scores, _ = self._run_eval(setup, ["pass"] * 4)
        assert scores["score"] == 1.0
        assert scores["max_score"] == 1.0

    def test_zero_score(self, setup):
        scores, _ = self._run_eval(setup, ["fail"] * 4)
        assert scores["score"] == 0.0

    def test_partial_pass_scores_fraction(self, setup):
        """Continuous rubric grading: 2 of 4 passed -> score 0.5, all_pass=False."""
        scores, _ = self._run_eval(setup, ["pass", "pass", "fail", "fail"])
        assert scores["score"] == pytest.approx(0.5)
        assert scores["all_pass"] is False
        assert scores["n_passed"] == 2
        assert scores["n_criteria"] == 4
        assert "50.0%" in scores["summary"]
        assert "Missed 2." in scores["summary"]

    def test_criteria_results_structure(self, setup):
        scores, _ = self._run_eval(setup, ["pass", "fail", "pass", "fail"])
        cr = scores["criteria_results"]
        assert len(cr) == 4
        for entry in cr:
            assert "id" in entry
            assert "verdict" in entry
            assert entry["verdict"] in ("pass", "fail")
            assert "weight" not in entry
            assert "reasoning" in entry

    def test_judge_called_per_criterion(self, setup):
        scores, judge = self._run_eval(setup, ["pass"] * 4)
        assert judge.evaluate_from_file.call_count == 4

    def test_judge_receives_rubric_criterion_prompt(self, setup):
        scores, judge = self._run_eval(setup, ["pass"] * 4)
        first_call = judge.evaluate_from_file.call_args_list[0]
        assert first_call.kwargs["prompt_name"] == "rubric_criterion"

    def test_judge_receives_correct_variables(self, setup):
        scores, judge = self._run_eval(setup, ["pass"] * 4)
        first_call = judge.evaluate_from_file.call_args_list[0]
        variables = first_call.kwargs["variables"]
        assert "task_description" in variables
        assert "agent_output" in variables
        assert "criterion_title" in variables
        assert "match_criteria" in variables

    def test_scores_json_written(self, setup):
        self._run_eval(setup, ["pass"] * 4)
        scores_path = setup / "test-run" / "scores.json"
        assert scores_path.exists()
        data = json.loads(scores_path.read_text())
        assert data["run_id"] == "test-run"
        assert data["task"] == "test-practice/test-task"

    def test_cost_present(self, setup):
        scores, _ = self._run_eval(setup, ["pass"] * 4)
        cost = scores["cost"]
        assert cost["input_tokens"] == 50000
        assert cost["output_tokens"] == 10000

    def test_doc_coverage_uses_total_documents(self, setup):
        """doc_coverage reads the producer's total_documents key, not the dead total_vdr_files."""
        metrics_path = setup / "test-run" / "metrics.json"
        metrics = json.loads(metrics_path.read_text())
        metrics.update({"total_documents": 10, "documents_read": 7})
        metrics_path.write_text(json.dumps(metrics))

        scores, _ = self._run_eval(setup, ["pass"] * 4)
        cov = scores["doc_coverage"]
        assert cov.get("total_documents") == 10
        assert cov.get("documents_read") == 7

    def test_summary_is_readable(self, setup):
        scores, _ = self._run_eval(setup, ["pass"] * 4)
        summary = scores["summary"]
        assert "criteria passed" in summary
        assert "ALL-PASS" in summary


class TestEvaluateRunDual:
    """Test the default standard dual-judge evaluation path."""

    @pytest.fixture
    def setup(self, tmp_path, monkeypatch):
        base, results_dir = _make_synthetic_task_and_run(tmp_path)
        monkeypatch.setenv("LAB_ROOT", str(base))
        return results_dir

    def test_writes_per_judge_and_complete_aggregate(
        self,
        setup,
        monkeypatch,
    ):
        import lab_core.evaluation.run_eval as re
        class FakeJudge:
            def __init__(self, model):
                self.model = model

            def evaluate_from_file(self, prompt_name, variables):
                criterion_number = int(variables["criterion_title"].split()[-1])
                verdict = (
                    "fail"
                    if self.model == "gpt-5.5" and criterion_number == 4
                    else "pass"
                )
                return {
                    "verdict": verdict,
                    "reasoning": f"{self.model}: {verdict}",
                }

        monkeypatch.setattr(re, "Judge", FakeJudge)

        aggregate = re.evaluate_run_dual(
            "test-run",
            "test-practice/test-task",
        )

        run_dir = setup / "test-run"
        assert aggregate["judges"] == [
            "claude-sonnet-4-6",
            "gpt-5.5",
        ]
        assert set(aggregate) == {
            "run_id",
            "task",
            "scored_at",
            "judges",
            "judge_profile",
            "per_judge",
            "dual_criterion_pass",
            "dual_all_pass_rate",
            "all_pass",
        }
        assert aggregate["judge_profile"] == "lab-standard-dual-v1"
        assert aggregate["dual_criterion_pass"] == pytest.approx(0.875)
        assert aggregate["dual_all_pass_rate"] == pytest.approx(0.5)
        assert aggregate["all_pass"] is False
        assert (run_dir / "scores_claude-sonnet-4-6.json").exists()
        assert (run_dir / "scores_gpt-5.5.json").exists()
        assert (run_dir / "scores_dual.json").exists()
        assert not (run_dir / "scores.json").exists()

    def test_custom_pair_is_labeled_and_preserved(
        self,
        setup,
        monkeypatch,
    ):
        import lab_core.evaluation.run_eval as re
        class PassingJudge:
            def __init__(self, model):
                self.model = model

            def evaluate_from_file(self, prompt_name, variables):
                return {
                    "verdict": "pass",
                    "reasoning": f"Reasoning from {self.model}",
                }

        monkeypatch.setattr(re, "Judge", PassingJudge)

        judges = ("claude-opus-4-8", "gpt-5.5")
        aggregate = re.evaluate_run_dual(
            "test-run",
            "test-practice/test-task",
            judge_models=judges,
        )

        run_dir = setup / "test-run"
        assert aggregate["judges"] == list(judges)
        assert aggregate["judge_profile"] == "custom-dual"
        assert set(aggregate["per_judge"]) == set(judges)
        assert (run_dir / "scores_claude-opus-4-8.json").exists()
        assert (run_dir / "scores_gpt-5.5.json").exists()

    def test_failed_judge_cannot_leave_stale_complete_aggregate(
        self,
        setup,
        monkeypatch,
    ):
        import lab_core.evaluation.run_eval as re
        class FailingJudge:
            def __init__(self, model):
                self.model = model

            def evaluate_from_file(self, prompt_name, variables):
                if self.model == "gpt-5.5":
                    raise RuntimeError("judge unavailable")
                return {"verdict": "pass", "reasoning": "passed"}

        run_dir = setup / "test-run"
        (run_dir / "scores_dual.json").write_text('{"status": "complete"}')
        monkeypatch.setattr(re, "Judge", FailingJudge)

        with pytest.raises(RuntimeError, match="could not be graded"):
            re.evaluate_run_dual(
                "test-run",
                "test-practice/test-task",
            )

        assert (run_dir / "scores_claude-sonnet-4-6.json").exists()
        gpt_scores = json.loads((run_dir / "scores_gpt-5.5.json").read_text())
        assert gpt_scores["n_grading_errors"] == gpt_scores["n_criteria"]
        assert {c["verdict"] for c in gpt_scores["criteria_results"]} == {"error"}
        assert not (run_dir / "scores_dual.json").exists()
        assert not (run_dir / "scores.json").exists()

    def test_dual_report_requires_both_judges_and_preserves_reasoning(
        self,
        setup,
        monkeypatch,
    ):
        import lab_core.evaluation.report as report
        import lab_core.evaluation.run_eval as re
        class PassingJudge:
            def __init__(self, model):
                self.model = model

            def evaluate_from_file(self, prompt_name, variables):
                return {
                    "verdict": "pass",
                    "reasoning": f"Reasoning from {self.model}",
                }

        monkeypatch.setattr(re, "Judge", PassingJudge)
        re.evaluate_run_dual(
            "test-run",
            "test-practice/test-task",
        )

        report_path = report.generate_report("test-run")
        html = report_path.read_text()
        assert "claude-sonnet-4-6 + gpt-5.5" in html
        assert "Reasoning from claude-sonnet-4-6" in html
        assert "Reasoning from gpt-5.5" in html

    def test_tiebreaker_grades_only_disputed_criteria(
        self,
        setup,
        monkeypatch,
        capsys,
    ):
        import lab_core.evaluation.run_eval as re
        from lab_core.evaluation.judge import JudgeUsage

        tiebreaker_calls: list[str] = []

        class FakeJudge:
            def __init__(self, model):
                self.model = model
                self.usage = JudgeUsage()

            def evaluate_from_file(self, prompt_name, variables):
                criterion_number = int(variables["criterion_title"].split()[-1])
                if self.model == "claude-sonnet-4-6":
                    verdict = "pass"
                elif self.model == "gpt-5.5":
                    verdict = "fail" if criterion_number in (3, 4) else "pass"
                else:
                    tiebreaker_calls.append(variables["criterion_title"])
                    self.usage.input_tokens += 100
                    self.usage.output_tokens += 20
                    verdict = "pass" if criterion_number == 3 else "fail"
                return {"verdict": verdict, "reasoning": f"{self.model}: {verdict}"}

        monkeypatch.setattr(re, "Judge", FakeJudge)

        aggregate = re.evaluate_run_dual(
            "test-run",
            "test-practice/test-task",
            tiebreaker_model="gemini-3.1-pro-preview",
        )

        assert sorted(tiebreaker_calls) == ["Criterion 3", "Criterion 4"]
        # Existing dual fields remain unchanged for comparability.
        assert aggregate["dual_criterion_pass"] == pytest.approx(0.75)
        assert aggregate["dual_all_pass_rate"] == pytest.approx(0.5)
        assert aggregate["all_pass"] is False

        tb = aggregate["tiebreaker"]
        assert tb == {
            "model": "gemini-3.1-pro-preview",
            "n_disputed": 2,
            "disputed_verdicts": {"C-03": "pass", "C-04": "fail"},
            "majority_n_passed": 3,
            "majority_n_criteria": 4,
            "majority_n_grading_errors": 0,
            "majority_all_pass": False,
            "usage": {"input_tokens": 200, "output_tokens": 40},
        }
        persisted = json.loads((setup / "test-run" / "scores_dual.json").read_text(encoding="utf-8"))
        assert persisted["tiebreaker"] == tb

        re._print_dual_summary(aggregate)
        out = capsys.readouterr().out
        tiebreaker_line = next(line for line in out.splitlines() if "Tie-breaker (" in line)
        assert "Tie-breaker (gemini-3.1-pro-preview): 2 disputed criteria; majority 3/4" in tiebreaker_line
        assert "ALL-PASS" not in tiebreaker_line

    def test_tiebreaker_majority_all_pass_does_not_alter_dual_all_pass(
        self,
        setup,
        monkeypatch,
        capsys,
    ):
        import lab_core.evaluation.run_eval as re

        class FakeJudge:
            def __init__(self, model):
                self.model = model

            def evaluate_from_file(self, prompt_name, variables):
                criterion_number = int(variables["criterion_title"].split()[-1])
                verdict = "fail" if self.model == "gpt-5.5" and criterion_number == 4 else "pass"
                return {"verdict": verdict, "reasoning": verdict}

        monkeypatch.setattr(re, "Judge", FakeJudge)

        aggregate = re.evaluate_run_dual(
            "test-run",
            "test-practice/test-task",
            tiebreaker_model="gemini-3.1-pro-preview",
        )

        assert aggregate["dual_all_pass_rate"] == pytest.approx(0.5)
        assert aggregate["all_pass"] is False
        assert aggregate["tiebreaker"]["majority_n_passed"] == 4
        assert aggregate["tiebreaker"]["majority_all_pass"] is True

        re._print_dual_summary(aggregate)
        tiebreaker_line = next(
            line for line in capsys.readouterr().out.splitlines() if "Tie-breaker (" in line
        )
        assert "majority 4/4  ALL-PASS" in tiebreaker_line

    def test_tiebreaker_skips_third_judge_when_panel_agrees(
        self,
        setup,
        monkeypatch,
    ):
        import lab_core.evaluation.run_eval as re

        instantiated: list[str] = []

        class AgreeingJudge:
            def __init__(self, model):
                instantiated.append(model)
                self.model = model

            def evaluate_from_file(self, prompt_name, variables):
                criterion_number = int(variables["criterion_title"].split()[-1])
                verdict = "fail" if criterion_number == 4 else "pass"
                return {"verdict": verdict, "reasoning": verdict}

        monkeypatch.setattr(re, "Judge", AgreeingJudge)

        aggregate = re.evaluate_run_dual(
            "test-run",
            "test-practice/test-task",
            tiebreaker_model="gemini-3.1-pro-preview",
        )

        assert instantiated == ["claude-sonnet-4-6", "gpt-5.5"]
        assert aggregate["tiebreaker"] == {
            "model": "gemini-3.1-pro-preview",
            "n_disputed": 0,
            "disputed_verdicts": {},
            "majority_n_passed": 3,
            "majority_n_criteria": 4,
            "majority_n_grading_errors": 0,
            "majority_all_pass": False,
            "usage": None,
        }

    def test_tiebreaker_grading_error_preserves_dual_aggregate(
        self,
        setup,
        monkeypatch,
    ):
        import lab_core.evaluation.run_eval as re

        class FlakyTiebreakerJudge:
            def __init__(self, model):
                self.model = model

            def evaluate_from_file(self, prompt_name, variables):
                criterion_number = int(variables["criterion_title"].split()[-1])
                if self.model == "gemini-3.1-pro-preview":
                    raise RuntimeError("tiebreaker unavailable")
                verdict = "fail" if self.model == "gpt-5.5" and criterion_number == 4 else "pass"
                return {"verdict": verdict, "reasoning": verdict}

        monkeypatch.setattr(re, "Judge", FlakyTiebreakerJudge)

        aggregate = re.evaluate_run_dual(
            "test-run",
            "test-practice/test-task",
            tiebreaker_model="gemini-3.1-pro-preview",
        )

        assert (setup / "test-run" / "scores_dual.json").exists()
        assert aggregate["dual_criterion_pass"] == pytest.approx(0.875)
        tb = aggregate["tiebreaker"]
        assert tb["n_disputed"] == 1
        assert tb["disputed_verdicts"] == {"C-04": "error"}
        assert tb["majority_n_passed"] == 3
        assert tb["majority_n_grading_errors"] == 1
        assert tb["majority_all_pass"] is False

    def test_tiebreaker_rejects_panel_judge_as_tiebreaker(self, setup):
        import lab_core.evaluation.run_eval as re

        with pytest.raises(ValueError, match="differ from both panel judges"):
            re.evaluate_run_dual(
                "test-run",
                "test-practice/test-task",
                tiebreaker_model="gpt-5.5",
            )

    @pytest.mark.parametrize(
        ("extra_args", "expected_err"),
        [
            (["--judges", "claude-sonnet-4-6", "--tiebreaker", "gemini-3.1-pro-preview"], "--tiebreaker requires two judges"),
            (["--judges", "claude-sonnet-4-6", "gpt-5.5", "--tiebreaker", "gpt-5.5"], "--tiebreaker must differ from both judges"),
        ],
    )
    def test_cli_rejects_invalid_tiebreaker_args(self, monkeypatch, capsys, extra_args, expected_err):
        import sys
        import lab_core.evaluation.run_eval as re

        monkeypatch.setattr(
            sys,
            "argv",
            ["run_eval", "--run-id", "test-run", "--task", "test-practice/test-task", *extra_args],
        )
        with pytest.raises(SystemExit) as exc:
            re.main()
        assert exc.value.code == 2
        assert expected_err in capsys.readouterr().err

    def test_dual_eval_and_report_with_decisions_register_keeps_clean_score(
        self,
        setup,
        monkeypatch,
    ):
        import lab_core.evaluation.report as report_mod
        import lab_core.evaluation.run_eval as re

        run_dir = setup / "test-run"
        (run_dir / "output" / "decisions_register.md").write_text(
            "# Decisions Register\n- Criterion 4: Weighed UCC § 2-207(2) knockout rule vs comment 3.",
            encoding="utf-8",
        )

        class DualAuditJudge:
            def __init__(self, model):
                self.model = model

            def evaluate_from_file(self, prompt_name, variables):
                cnum = int(variables["criterion_title"].split()[-1])
                if prompt_name == "rubric_criterion":
                    verdict = "fail" if cnum in (3, 4) else "pass"
                    return {"verdict": verdict, "reasoning": f"{self.model} {verdict}"}
                assert prompt_name == "decisions_register_check"
                if cnum == 4:
                    return {
                        "decision_status": "considered_justified",
                        "reasoning": f"{self.model}: defensible UCC § 2-207 analysis logged.",
                    }
                return {
                    "decision_status": "unconsidered",
                    "reasoning": f"{self.model}: not mentioned in register.",
                }

        monkeypatch.setattr(re, "Judge", DualAuditJudge)

        aggregate = re.evaluate_run_dual("test-run", "test-practice/test-task")
        # Headline dual score remains strictly 2/4 = 0.5 (unadjusted by Decisions Register).
        assert aggregate["dual_criterion_pass"] == pytest.approx(0.5)
        assert aggregate["decisions_register"]["file"] == "decisions_register.md"
        assert aggregate["decisions_register"]["dual_n_justified"] == pytest.approx(1.0)
        assert aggregate["decisions_register"]["dual_n_unconsidered"] == pytest.approx(1.0)

        report_path = report_mod.generate_report("test-run")
        html = report_path.read_text(encoding="utf-8")
        assert "Decisions Register Audit" in html
        assert "Logged · Justified" in html
        assert "Unconsidered" in html
        assert "UCC § 2-207(2) knockout rule" in html
        assert "audit signal only; primary Score is unadjusted" in html


class TestJudgeModelResolution:
    @pytest.mark.parametrize(
        ("judges", "legacy_judge_model", "expected"),
        [
            (None, None, JUDGE_MODELS),
            (["claude-sonnet-4-6"], None, ("claude-sonnet-4-6",)),
            (
                ["claude-opus-4-8", "gpt-5.5"],
                None,
                ("claude-opus-4-8", "gpt-5.5"),
            ),
            (None, "claude-sonnet-4-6", ("claude-sonnet-4-6",)),
        ],
    )
    def test_resolves_judge_models(self, judges, legacy_judge_model, expected):
        assert resolve_judge_models(judges, legacy_judge_model) == expected

    @pytest.mark.parametrize(
        ("judges", "legacy_judge_model"),
        [
            ([], None),
            (["claude-sonnet-4-6", "claude-sonnet-4-6"], None),
            (["claude-sonnet-4-6", "gpt-5.5", "claude-opus-4-8"], None),
            (["claude-sonnet-4-6"], "gpt-5.5"),
        ],
    )
    def test_rejects_invalid_judge_selection(self, judges, legacy_judge_model):
        with pytest.raises(ValueError):
            resolve_judge_models(judges, legacy_judge_model)


class TestMissingOutput:
    """Test error handling when agent output files are missing."""

    @pytest.fixture
    def setup_no_output(self, tmp_path, monkeypatch):
        base, results_dir = _make_synthetic_task_and_run(tmp_path)
        monkeypatch.setenv("LAB_ROOT", str(base))

        # Remove the agent output file to test graceful handling
        output_file = results_dir / "test-run" / "output" / "memo.md"
        output_file.unlink()

        return results_dir

    def test_missing_output_still_scores(self, setup_no_output):
        """evaluate_run should still return scores even if output file is missing."""
        import lab_core.evaluation.run_eval as re
        judge = _make_rubric_judge(["fail"] * 4)
        scores = re.evaluate_run(
            "test-run", "test-practice/test-task", judge
        )
        # Should score 0 since file is missing, but not crash
        assert scores["score"] == 0.0
