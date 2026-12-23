"""Unit tests for the scoring functions with mock judges."""
# ruff: noqa: F401

import json
import shutil
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from lab_core.evaluation.scoring import (
    CriterionResult,
    DeliverableReadError,
    DocxTrackChanges,
    RubricResult,
    _COMMENT_PASSAGE_MAX_CHARS,
    _DocxComment,
    _format_docx_comments,
    _format_docx_headers_footers,
    _llm_match_deliverables,
    _read_docx_comments,
    _read_docx_headers_footers,
    _fuzzy_match_filename,
    _match_deliverables,
    _match_deliverables_with_methods,
    pandoc_version,
    read_deliverable_as_text,
    read_file_as_text,
    score_rubric,
)


# ── Fixtures ─────────────────────────────────────────────────────────


def _mock_judge_all(verdict, **extra):
    """Create a mock judge that always returns the same verdict."""
    judge = MagicMock()
    response = {"verdict": verdict, "reasoning": "mock", **extra}
    judge.evaluate_from_file.return_value = response
    return judge


def _mock_judge_sequence(verdicts):
    """Create a mock judge that returns verdicts in order."""
    judge = MagicMock()
    call_idx = [0]

    def side_effect(prompt_name, variables):
        idx = call_idx[0]
        call_idx[0] += 1
        if idx < len(verdicts):
            v = verdicts[idx]
            if isinstance(v, dict):
                return v
            return {"verdict": v, "reasoning": "mock"}
        return {"verdict": "fail", "reasoning": "default"}

    judge.evaluate_from_file.side_effect = side_effect
    return judge


def _make_criteria(num=3, deliverable="memo.md"):
    """Create test criteria with deliverables."""
    criteria = []
    for i in range(num):
        criteria.append({
            "id": f"C-{i+1:02d}",
            "title": f"Criterion {i+1}",
            "description": f"Description for criterion {i+1}",
            "match_criteria": f"Guidance for criterion {i+1}",
            "deliverables": [deliverable],
        })
    return criteria


def _setup_run_dir(tmp_path, output_text="Agent memo content.", filename="memo.md"):
    """Create a minimal run directory with an output file.

    The deliverable is Markdown by default so these tests read it without pandoc. A
    test that needs the .docx path passes `filename="memo.docx"`.
    """
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    output_dir = run_dir / "output"
    output_dir.mkdir()
    (output_dir / filename).write_text(output_text)
    return run_dir




# ── Rubric Scoring Tests ─────────────────────────────────────────────


class TestRubricScoring:
    @pytest.fixture(autouse=True)
    def _pandoc_on_path(self, monkeypatch):
        # These tests cover scoring, not the pandoc requirement, so they run the same
        # with or without pandoc installed.
        monkeypatch.setattr("lab_core.evaluation.scoring.pandoc_version", lambda: "3.11")

    def test_perfect_rubric(self, tmp_path):
        """All criteria pass -> score = 1.0."""
        criteria = _make_criteria(3)
        run_dir = _setup_run_dir(tmp_path)
        judge = _mock_judge_all("pass")
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)
        assert result.score == 1.0
        assert len(result.criteria_results) == 3
        assert all(c["verdict"] == "pass" for c in result.criteria_results)

    def test_all_fail_rubric(self, tmp_path):
        """All criteria fail -> score = 0.0."""
        criteria = _make_criteria(3)
        run_dir = _setup_run_dir(tmp_path)
        judge = _mock_judge_all("fail")
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)
        assert result.score == 0.0
        assert all(c["verdict"] == "fail" for c in result.criteria_results)

    def test_mixed_rubric_scores_criterion_fraction(self, tmp_path):
        """Continuous rubric grading: 2 of 3 passed -> task score = 2/3."""
        criteria = _make_criteria(3)
        run_dir = _setup_run_dir(tmp_path)
        verdicts = ["pass", "pass", "fail"]
        judge = _mock_judge_sequence(verdicts)
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)
        assert result.score == pytest.approx(2 / 3)
        assert len(result.criteria_results) == 3
        n_passed = sum(1 for c in result.criteria_results if c["verdict"] == "pass")
        assert n_passed == 2

    def test_rubric_to_dict(self):
        result = RubricResult(score=0.75, max_score=1.0, criteria_results=[])
        d = result.to_dict()
        assert d["score"] == 0.75
        assert d["max_score"] == 1.0
        assert d["n_grading_errors"] == 0

    def test_judge_failure_is_recorded_as_error_verdict(self, tmp_path):
        """A failed judge call yields an `error` verdict for that criterion only."""
        criteria = _make_criteria(3)
        run_dir = _setup_run_dir(tmp_path)
        judge = MagicMock()

        def evaluate_from_file(prompt_name, variables):
            if variables["criterion_title"] == "Criterion 2":
                raise RuntimeError("judge unavailable")
            return {"verdict": "pass", "reasoning": "mock"}

        judge.evaluate_from_file.side_effect = evaluate_from_file
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)

        assert [c["verdict"] for c in result.criteria_results] == ["pass", "error", "pass"]
        assert "RuntimeError: judge unavailable" in result.criteria_results[1]["reasoning"]
        assert result.n_grading_errors == 1
        assert result.score == pytest.approx(2 / 3)

    @pytest.mark.parametrize(
        "response",
        [
            {"verdict": "partial", "reasoning": "mock"},
            {"reasoning": "mock"},
            {"verdict": None, "reasoning": "mock"},
            ["pass"],
        ],
    )
    def test_judge_response_without_pass_fail_verdict_is_an_error(self, tmp_path, response):
        """A response with no usable verdict is a grading error, not a pass or a fail."""
        criteria = _make_criteria(2)
        run_dir = _setup_run_dir(tmp_path)
        judge = _mock_judge_sequence(["pass", response])

        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)

        assert [c["verdict"] for c in result.criteria_results] == ["pass", "error"]
        assert "no pass/fail verdict" in result.criteria_results[1]["reasoning"]
        assert result.n_grading_errors == 1
        assert result.score == pytest.approx(0.5)

    def test_judge_verdict_is_case_insensitive(self, tmp_path):
        result = score_rubric(_make_criteria(1), _setup_run_dir(tmp_path), _mock_judge_all("PASS"), "Test task", parallel=1)
        assert result.criteria_results[0]["verdict"] == "pass"
        assert result.score == 1.0

    def test_all_pass_has_no_grading_errors(self, tmp_path):
        result = score_rubric(_make_criteria(2), _setup_run_dir(tmp_path), _mock_judge_all("pass"), "Test task", parallel=1)
        assert result.score == 1.0
        assert result.n_grading_errors == 0

    def test_rubric_passes_task_desc_to_judge(self, tmp_path):
        """task_desc should be passed to judge as task_description."""
        criteria = _make_criteria(1)
        run_dir = _setup_run_dir(tmp_path)
        judge = _mock_judge_all("pass")
        result = score_rubric(criteria, run_dir, judge,
                              task_desc="Draft LPA", parallel=1)
        assert result.score == 1.0
        call_args = judge.evaluate_from_file.call_args
        assert call_args.kwargs["variables"]["task_description"] == "Draft LPA"

    def test_missing_output_file(self, tmp_path):
        """Missing deliverable file should not crash; the criterion fails."""
        criteria = _make_criteria(1)
        criteria[0]["deliverables"] = ["missing.docx"]
        run_dir = _setup_run_dir(tmp_path)
        judge = _mock_judge_all("fail")
        result = score_rubric(
            criteria, run_dir, judge, "Test task", parallel=1
        )
        assert result.score == 0.0
        assert len(result.criteria_results) == 1
        assert result.criteria_results[0]["verdict"] == "fail"

    def test_missing_deliverable_fails_without_judge(self, tmp_path):
        """A criterion whose deliverable is missing fails even if the judge would pass it.

        A criterion that checks for the absence of something (such as a distractor)
        is otherwise passed by the judge, since a missing file contains nothing wrong.
        """
        criteria = _make_criteria(1, deliverable="memo.docx")
        run_dir = tmp_path / "run"
        (run_dir / "output").mkdir(parents=True)
        judge = _mock_judge_all("pass")
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)
        assert result.score == 0.0
        assert result.criteria_results[0]["verdict"] == "fail"
        assert "memo.docx" in result.criteria_results[0]["reasoning"]
        judge.evaluate_from_file.assert_not_called()

    def test_partially_missing_deliverables_still_judged(self, tmp_path):
        """A criterion with at least one of its deliverables present still goes to the judge."""
        criteria = _make_criteria(1)
        criteria[0]["deliverables"] = ["memo.md", "exhibit.docx"]
        run_dir = _setup_run_dir(tmp_path)
        judge = _mock_judge_all("pass")
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)
        assert result.score == 1.0
        judge.evaluate_from_file.assert_called_once()
        agent_output = judge.evaluate_from_file.call_args.kwargs["variables"]["agent_output"]
        assert "File not found: exhibit.docx" in agent_output

    @pytest.mark.parametrize(
        "deliverables", [["memo.md"], []], ids=["with_deliverables", "without_deliverables"]
    )
    def test_no_agent_output_fails_without_judge(self, tmp_path, deliverables):
        """With no output directory at all, every criterion fails without a judge call."""
        criteria = _make_criteria(2)
        for criterion in criteria:
            criterion["deliverables"] = deliverables
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        judge = _mock_judge_all("pass")
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)
        assert result.score == 0.0
        assert all(c["verdict"] == "fail" for c in result.criteria_results)
        judge.evaluate_from_file.assert_not_called()

    @pytest.mark.parametrize(
        ("kwargs", "expected_flag"),
        [
            ({}, "--track-changes=all"),
            ({"track_changes": DocxTrackChanges.ALL}, "--track-changes=all"),
            ({"track_changes": DocxTrackChanges.ACCEPT}, "--track-changes=accept"),
        ],
    )
    def test_track_changes_mode_applies_to_every_criterion(self, tmp_path, monkeypatch, kwargs, expected_flag):
        """Every criterion reads its .docx deliverable in the track_changes mode, which defaults to ALL.

        Test cases:
        - Without the argument, both criteria read with pandoc track-changes=all.
        - With DocxTrackChanges.ALL, both criteria read with track-changes=all.
        - With DocxTrackChanges.ACCEPT, both criteria read with track-changes=accept.
        """
        run_dir = _setup_run_dir(tmp_path, filename="memo.docx")
        criteria = _make_criteria(2, deliverable="memo.docx")
        commands = []

        def fake_run(cmd, **_kwargs):
            commands.append(cmd)
            return SimpleNamespace(returncode=0, stdout="memo text", stderr="")

        monkeypatch.setattr("lab_core.evaluation.scoring.subprocess.run", fake_run)

        judge = _mock_judge_all("pass")
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1, **kwargs)

        assert result.score == 1.0
        # The deliverable converts once per scoring run and both criteria read that text.
        assert [cmd[-1] for cmd in commands] == [expected_flag]
        assert judge.evaluate_from_file.call_count == 2

    @pytest.mark.parametrize(
        ("kwargs", "expected_flag"),
        [
            ({}, "--track-changes=all"),
            ({"track_changes": DocxTrackChanges.ACCEPT}, "--track-changes=accept"),
        ],
    )
    def test_track_changes_mode_applies_to_output_without_deliverables(
        self, tmp_path, monkeypatch, kwargs, expected_flag
    ):
        """Criteria without deliverables read every output .docx file in the track_changes mode.

        Test cases:
        - Without the argument, .docx files read with every tracked change.
        - With DocxTrackChanges.ACCEPT, .docx files read as accepted text.
        """
        run_dir = _setup_run_dir(tmp_path, filename="memo.docx")
        criteria = _make_criteria(1)
        del criteria[0]["deliverables"]
        commands = []

        def fake_run(cmd, **_kwargs):
            commands.append(cmd)
            return SimpleNamespace(returncode=0, stdout="memo text", stderr="")

        monkeypatch.setattr("lab_core.evaluation.scoring.subprocess.run", fake_run)

        judge = _mock_judge_all("pass")
        score_rubric(criteria, run_dir, judge, "Test task", parallel=1, **kwargs)

        assert [cmd[-1] for cmd in commands] == [expected_flag]


class TestUnreadableDeliverables:
    """An unreadable deliverable must not be graded as the agent's work (#145)."""

    def test_unreadable_deliverable_is_an_error_verdict_not_a_judge_call(self, tmp_path):
        run_dir = _setup_run_dir(tmp_path, output_text="this is not a zip package", filename="deck.pptx")
        judge = _mock_judge_all("pass")

        result = score_rubric(
            _make_criteria(1, deliverable="deck.pptx"), run_dir, judge, "Test task", parallel=1,
        )

        judge.evaluate_from_file.assert_not_called()
        assert [c["verdict"] for c in result.criteria_results] == ["error"]
        assert "deck.pptx" in result.criteria_results[0]["reasoning"]
        assert result.n_grading_errors == 1
        assert result.score == 0.0

    def test_unreadable_file_errors_criteria_that_read_the_whole_output(self, tmp_path):
        run_dir = _setup_run_dir(tmp_path, output_text="this is not a zip package", filename="deck.pptx")
        criterion = {
            "id": "C-01",
            "title": "Criterion 1",
            "match_criteria": "Guidance for criterion 1",
        }
        judge = _mock_judge_all("pass")

        result = score_rubric([criterion], run_dir, judge, "Test task", parallel=1)

        judge.evaluate_from_file.assert_not_called()
        assert [c["verdict"] for c in result.criteria_results] == ["error"]
        assert "deck.pptx" in result.criteria_results[0]["reasoning"]

    def test_binary_deliverable_is_still_graded(self, tmp_path):
        """Undecodable bytes describe the agent's output, so the judge still sees them."""
        run_dir = _setup_run_dir(tmp_path)
        (run_dir / "output" / "memo.md").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
        judge = _mock_judge_all("fail")

        result = score_rubric(_make_criteria(1), run_dir, judge, "Test task", parallel=1)

        assert [c["verdict"] for c in result.criteria_results] == ["fail"]
        agent_output = judge.evaluate_from_file.call_args.kwargs["variables"]["agent_output"]
        assert "(binary file: memo.md)" in agent_output

    def test_read_file_as_text_still_reports_errors_as_text(self, tmp_path):
        """The lenient reader keeps its behaviour for callers that only describe a file."""
        bad = tmp_path / "deck.pptx"
        bad.write_text("this is not a zip package")

        assert read_file_as_text(bad).startswith("(error reading deck.pptx:")

    def test_read_deliverable_as_text_raises_instead(self, tmp_path):
        bad = tmp_path / "deck.pptx"
        bad.write_text("this is not a zip package")

        with pytest.raises(DeliverableReadError, match="could not read deck.pptx"):
            read_deliverable_as_text(bad)


class TestPandocRequirement:
    def test_pandoc_version_reads_first_line(self, monkeypatch):
        monkeypatch.setattr("lab_core.evaluation.scoring.shutil.which", lambda _name: "/usr/local/bin/pandoc")
        monkeypatch.setattr(
            "lab_core.evaluation.scoring.subprocess.run",
            lambda _cmd, **_kwargs: SimpleNamespace(returncode=0, stdout="pandoc 3.11\nFeatures: +server\n", stderr=""),
        )

        assert pandoc_version() == "3.11"

    def test_pandoc_version_is_none_without_pandoc(self, monkeypatch):
        monkeypatch.setattr("lab_core.evaluation.scoring.shutil.which", lambda _name: None)

        assert pandoc_version() is None

    def test_score_rubric_refuses_docx_output_without_pandoc(self, tmp_path, monkeypatch):
        run_dir = _setup_run_dir(tmp_path, filename="memo.docx")
        monkeypatch.setattr("lab_core.evaluation.scoring.pandoc_version", lambda: None)
        judge = _mock_judge_all("pass")

        with pytest.raises(RuntimeError, match="pandoc is not on PATH"):
            score_rubric(_make_criteria(2, deliverable="memo.docx"), run_dir, judge, "Test task", parallel=1)

        judge.evaluate_from_file.assert_not_called()

    def test_score_rubric_grades_non_docx_output_without_pandoc(self, tmp_path, monkeypatch):
        run_dir = tmp_path / "run"
        (run_dir / "output").mkdir(parents=True)
        (run_dir / "output" / "memo.md").write_text("Agent memo content.")
        monkeypatch.setattr("lab_core.evaluation.scoring.pandoc_version", lambda: None)

        result = score_rubric(_make_criteria(1), run_dir, _mock_judge_all("pass"), "Test task", parallel=1)

        assert result.score == 1.0
        assert result.pandoc_version is None

    def test_score_rubric_records_pandoc_version(self, tmp_path, monkeypatch):
        run_dir = _setup_run_dir(tmp_path)
        monkeypatch.setattr("lab_core.evaluation.scoring.pandoc_version", lambda: "3.11")

        result = score_rubric(_make_criteria(1), run_dir, _mock_judge_all("pass"), "Test task", parallel=1)

        assert result.pandoc_version == "3.11"
        assert result.to_dict()["pandoc_version"] == "3.11"


# ── Fuzzy Filename Matching Tests ────────────────────────────────


class TestFuzzyMatchFilename:
    """Tests for _fuzzy_match_filename keyword overlap logic."""

    def test_exact_stem_match(self):
        match, score = _fuzzy_match_filename("cap-table.xlsx", ["cap-table.xlsx"])
        assert match == "cap-table.xlsx"
        assert score == 2  # "cap" + "table"

    def test_hyphen_vs_underscore(self):
        match, score = _fuzzy_match_filename("cap-table.xlsx", ["cap_table.xlsx"])
        assert match == "cap_table.xlsx"
        assert score == 2

    def test_picks_highest_overlap(self):
        match, score = _fuzzy_match_filename(
            "side-letter-blackhawk-municipal.docx",
            ["DRAFT-Side-Letter-Blackhawk.docx", "DRAFT-Side-Letter-Cascadia.docx"],
        )
        assert match == "DRAFT-Side-Letter-Blackhawk.docx"
        assert score == 3  # "side", "letter", "blackhawk"

    def test_no_overlap_returns_none(self):
        match, score = _fuzzy_match_filename(
            "financial-report.xlsx",
            ["meeting-notes.docx", "agenda.pdf"],
        )
        assert match is None
        assert score == 0

    def test_empty_candidates(self):
        match, score = _fuzzy_match_filename("report.xlsx", [])
        assert match is None
        assert score == 0

    def test_single_word_overlap_still_matches(self):
        match, score = _fuzzy_match_filename("report.docx", ["quarterly-report.docx"])
        assert match == "quarterly-report.docx"
        assert score == 1

    def test_case_insensitive(self):
        match, score = _fuzzy_match_filename("Cap-Table.xlsx", ["CAP_TABLE.xlsx"])
        assert match == "CAP_TABLE.xlsx"
        assert score == 2

    def test_tie_breaks_to_first_candidate(self):
        """When two candidates have equal overlap, the first one wins."""
        match, score = _fuzzy_match_filename(
            "report.docx",
            ["annual-report.docx", "monthly-report.docx"],
        )
        assert match == "annual-report.docx"
        assert score == 1

    def test_does_not_match_on_extension_alone(self):
        """Candidates with zero keyword overlap should not match."""
        match, score = _fuzzy_match_filename(
            "financial-summary.xlsx",
            ["completely-unrelated.xlsx"],
        )
        assert match is None
        assert score == 0

    def test_partial_word_no_match(self):
        """'cap' should not match 'recap' — words must be exact after splitting."""
        match, score = _fuzzy_match_filename(
            "cap-table.xlsx",
            ["recap-notes.xlsx"],
        )
        # "cap" != "recap", "table" != "notes" — no overlap
        assert match is None
        assert score == 0


# ── Deliverable File Matching Tests ──────────────────────────────


class TestMatchDeliverables:
    """Tests for _match_deliverables fuzzy file matching logic."""

    def test_exact_match(self):
        """Exact filename match should be used directly."""
        result = _match_deliverables(
            {"memo": "memo.docx"},
            ["memo.docx", "other.pdf"],
        )
        assert result == {"memo": "memo.docx"}

    @pytest.mark.parametrize("deliverable_order", [("opinion", "memo"), ("memo", "opinion")])
    def test_fuzzy_match_does_not_claim_an_exact_match(self, deliverable_order):
        expected = {
            "opinion": "closing-legal-opinion.docx",
            "memo": "opinion-issues-memo.docx",
        }

        resolved = _match_deliverables(
            {name: expected[name] for name in deliverable_order},
            ["opinion-issues-memo.docx", "signed-facility-letter.docx"],
        )

        assert resolved == {
            "opinion": "signed-facility-letter.docx",
            "memo": "opinion-issues-memo.docx",
        }

    def test_hyphen_vs_underscore(self):
        """case-chronology.xlsx should match case_chronology.xlsx via extension (single file)."""
        result = _match_deliverables(
            {"chronology": "case-chronology.xlsx"},
            ["case_chronology.xlsx", "output.docx"],
        )
        assert result["chronology"] == "case_chronology.xlsx"

    def test_single_file_with_extension(self):
        """When only one file has the expected extension, use it regardless of name."""
        result = _match_deliverables(
            {"spreadsheet": "financial-data.xlsx"},
            ["completely_different_name.xlsx", "output.docx", "notes.txt"],
        )
        assert result["spreadsheet"] == "completely_different_name.xlsx"

    def test_fuzzy_keyword_overlap(self):
        """Fuzzy matching should pick the candidate with more keyword overlap."""
        result = _match_deliverables(
            {"report": "quarterly-financial-report.docx"},
            ["financial-report-q1.docx", "meeting-notes.docx", "output.docx"],
        )
        assert result["report"] == "financial-report-q1.docx"

    def test_fuzzy_does_not_match_on_single_common_word(self):
        """A single common word overlap should not beat a better match."""
        result = _match_deliverables(
            {"cap_table": "cap-table-update.xlsx"},
            ["cap-table-final.xlsx", "table-of-contents.xlsx", "output.docx"],
        )
        # "cap-table-final" has 2 word overlap (cap, table), "table-of-contents" has 1 (table)
        assert result["cap_table"] == "cap-table-final.xlsx"

    def test_no_match_preserves_expected(self):
        """When no match is found (no LLM), the expected filename is preserved."""
        result = _match_deliverables(
            {"memo": "legal-memo.docx"},
            ["spreadsheet.xlsx", "output.docx"],
        )
        assert result["memo"] == "legal-memo.docx"

    def test_output_md_excluded(self):
        """output.md should be excluded from matching, same as output.docx."""
        result = _match_deliverables(
            {"memo": "legal-memo.md"},
            ["spreadsheet.xlsx", "output.md"],
        )
        assert result["memo"] == "legal-memo.md"

    def test_output_any_extension_excluded(self):
        """Any output.* file should be excluded from matching candidates."""
        result = _match_deliverables(
            {"data": "results.xlsx"},
            ["output.xlsx", "actual-results.xlsx"],
        )
        assert result["data"] == "actual-results.xlsx"

    def test_multiple_deliverables(self):
        """Multiple deliverables should each be matched independently without reuse."""
        result = _match_deliverables(
            {"memo": "memo.docx", "spreadsheet": "data.xlsx"},
            ["memo.docx", "data.xlsx", "output.docx"],
        )
        assert result["memo"] == "memo.docx"
        assert result["spreadsheet"] == "data.xlsx"

    def test_used_files_not_reused(self):
        """A file matched to one deliverable should not be reused for another."""
        result = _match_deliverables(
            {"report_a": "report-a.docx", "report_b": "report-b.docx"},
            ["report-a.docx", "summary.docx", "output.docx"],
        )
        assert result["report_a"] == "report-a.docx"
        # report_b can't reuse report-a.docx, should try fuzzy on remaining
        assert result["report_b"] != "report-a.docx"

    def test_extension_mismatch_no_false_positive(self):
        """Fuzzy matching should only consider files with the same extension."""
        result = _match_deliverables(
            {"chronology": "case-chronology.xlsx"},
            ["case-chronology-summary.docx", "unrelated.pdf"],
        )
        # No .xlsx files at all — should not match the .docx
        assert result["chronology"] == "case-chronology.xlsx"  # preserved, no match

    def test_fuzzy_picks_highest_overlap(self):
        """With multiple candidates, highest keyword overlap wins."""
        result = _match_deliverables(
            {"letter": "side-letter-blackhawk-municipal.docx"},
            [
                "DRAFT-Side-Letter-Blackhawk.docx",
                "DRAFT-Side-Letter-Cascadia.docx",
                "DRAFT-Side-Letter-Gulf-Peninsula.docx",
                "output.docx",
            ],
        )
        # "blackhawk" is a unique keyword that should disambiguate
        assert result["letter"] == "DRAFT-Side-Letter-Blackhawk.docx"


class TestDeliverableMatchMethods:
    """Tests for the record of how each deliverable was matched."""

    def test_records_each_method(self):
        result = _match_deliverables_with_methods(
            {
                "memo.docx": "memo.docx",
                "chronology.xlsx": "chronology.xlsx",
                "side-letter-blackhawk.pdf": "side-letter-blackhawk.pdf",
                "term-sheet.pptx": "term-sheet.pptx",
            },
            [
                "memo.docx",
                "dates.xlsx",
                "Side-Letter-Blackhawk-final.pdf",
                "Side-Letter-Cascadia.pdf",
                "output.docx",
            ],
        )
        assert result == {
            "memo.docx": {"file": "memo.docx", "method": "exact"},
            "chronology.xlsx": {"file": "dates.xlsx", "method": "only_file_with_extension"},
            "side-letter-blackhawk.pdf": {"file": "Side-Letter-Blackhawk-final.pdf", "method": "fuzzy"},
            "term-sheet.pptx": {"file": None, "method": "missing"},
        }

    def test_records_llm_match(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "lab_core.evaluation.scoring._llm_match_deliverables",
            lambda unresolved, available_files, output_dir, judge=None: {"engagement-letter.docx": "draft.docx"},
        )
        result = _match_deliverables_with_methods(
            {"engagement-letter.docx": "engagement-letter.docx"},
            ["draft.docx", "notes.docx", "output.docx"],
            output_dir=tmp_path,
        )
        assert result == {"engagement-letter.docx": {"file": "draft.docx", "method": "llm"}}

    def test_unmatched_llm_answer_stays_missing(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "lab_core.evaluation.scoring._llm_match_deliverables",
            lambda unresolved, available_files, output_dir, judge=None: {"engagement-letter.docx": None},
        )
        result = _match_deliverables_with_methods(
            {"engagement-letter.docx": "engagement-letter.docx"},
            ["draft.docx", "notes.docx"],
            output_dir=tmp_path,
        )
        assert result == {"engagement-letter.docx": {"file": None, "method": "missing"}}

    def test_score_rubric_records_substituted_deliverable(self, tmp_path):
        criteria = _make_criteria(2, deliverable="memo.md")
        criteria[1]["deliverables"] = ["summary.txt"]
        run_dir = _setup_run_dir(tmp_path, filename="legal-memo-final.md")
        result = score_rubric(criteria, run_dir, _mock_judge_all("pass"), "Test task", parallel=1)
        assert result.deliverable_matches == {
            "memo.md": {"file": "legal-memo-final.md", "method": "only_file_with_extension"},
            "summary.txt": {"file": None, "method": "missing"},
        }
        assert result.to_dict()["deliverable_matches"] == result.deliverable_matches

    def test_score_rubric_records_missing_output_directory(self, tmp_path):
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        result = score_rubric(_make_criteria(1), run_dir, _mock_judge_all("fail"), "Test task", parallel=1)
        assert result.deliverable_matches == {"memo.md": {"file": None, "method": "missing"}}

    def test_score_rubric_records_nothing_without_deliverables(self, tmp_path):
        criteria = _make_criteria(1)
        del criteria[0]["deliverables"]
        result = score_rubric(criteria, _setup_run_dir(tmp_path), _mock_judge_all("pass"), "Test task", parallel=1)
        assert result.deliverable_matches == {}


# ── Document Extraction Tests ────────────────────────────────────────


class TestReadFileAsText:
    """Real .xlsx and .pptx files must round-trip through the grader's extractors.

    pandas reads .xlsx through openpyxl and markitdown converts .pptx through
    python-pptx. Neither is imported directly by lab_core, and
    `read_file_as_text` turns any exception into document text, so a missing
    engine would silently grade an error string. These tests build real files
    and assert their content comes back.
    """

    def test_xlsx_content_is_extracted(self, tmp_path):
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Cash"
        ws["A1"] = "Line"
        ws["A2"] = "Q3-Revenue-4821"
        path = tmp_path / "model.xlsx"
        wb.save(path)

        text = read_file_as_text(path)

        assert not text.startswith("(error reading"), text
        assert "=== Sheet: Cash ===" in text
        assert "Q3-Revenue-4821" in text

    def test_pptx_content_is_extracted(self, tmp_path):
        from pptx import Presentation

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "Roadshow-Sentinel-7731"
        path = tmp_path / "deck.pptx"
        prs.save(path)

        text = read_file_as_text(path)

        assert not text.startswith("(error reading"), text
        assert "Roadshow-Sentinel-7731" in text

    def test_corrupt_pptx_is_reported_unreadable(self, tmp_path):
        path = tmp_path / "deck.pptx"
        path.write_bytes(b"not a real deck")

        text = read_file_as_text(path)

        assert text.startswith("(error reading deck.pptx")
        assert "not a real deck" not in text

    def test_xlsx_keeps_long_cell_text(self, tmp_path):
        import pandas as pd

        path = tmp_path / "model.xlsx"
        long_note = "Revenue assumes a 12% CAGR through FY30 with churn held flat at 4% per the diligence memo. " * 3
        pd.DataFrame({"Line item": ["Revenue"], "Notes": [long_note]}).to_excel(path, index=False)

        assert long_note.strip() in read_file_as_text(path)


# ── Word Margin Comment Tests ────────────────────────────────────────

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W_DATE = 'w:date="2026-01-01T00:00:00Z"'
_INDEMNITY = "Seller shall indemnify Buyer."
_INDEMNITY_COMMENT = ("Buyer Counsel", "Cap at 12 months of fees.")


def _run(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def _paragraph(text: str) -> str:
    return f"<w:p>{_run(text)}</w:p>"


def _commented_paragraph(comment_id: int, runs: str) -> str:
    """Return a body paragraph whose `runs` make up the comment range of comment `comment_id`."""
    return (
        f'<w:p><w:commentRangeStart w:id="{comment_id}"/>{runs}<w:commentRangeEnd w:id="{comment_id}"/>'
        f'<w:r><w:commentReference w:id="{comment_id}"/></w:r></w:p>'
    )


def _referenced_paragraph(comment_id: int, text: str) -> str:
    """Return a body paragraph that marks comment `comment_id` with a reference and no range."""
    return f'<w:p>{_run(text)}<w:r><w:commentReference w:id="{comment_id}"/></w:r></w:p>'


def _write_docx(
    path: Path,
    paragraphs: list[str],
    comments: list[tuple[str, str]] | None = None,
    styles: tuple[str, ...] = (),
) -> None:
    """Write a minimal .docx package with the given body paragraphs, margin comments and paragraph styles.

    The comment at index `i` of `comments` gets id `i`. Each style has the same id and name.
    """
    xml_decl = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    content_types = (
        f'{xml_decl}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/comments.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        "</Types>"
    )
    rels = (
        f'{xml_decl}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/></Relationships>'
    )
    document_rels = (
        f'{xml_decl}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" '
        'Target="comments.xml"/></Relationships>'
    )
    document = f'{xml_decl}<w:document xmlns:w="{_W_NS}"><w:body>{"".join(paragraphs)}</w:body></w:document>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", content_types)
        package.writestr("_rels/.rels", rels)
        package.writestr("word/document.xml", document)
        if comments is not None:
            entries = "".join(
                f'<w:comment w:id="{i}" w:author="{author}" {_W_DATE}><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:comment>'
                for i, (author, text) in enumerate(comments)
            )
            package.writestr("word/_rels/document.xml.rels", document_rels)
            package.writestr("word/comments.xml", f'{xml_decl}<w:comments xmlns:w="{_W_NS}">{entries}</w:comments>')
        if styles:
            entries = "".join(
                f'<w:style w:type="paragraph" w:styleId="{style}"><w:name w:val="{style}"/></w:style>'
                for style in styles
            )
            package.writestr("word/styles.xml", f'{xml_decl}<w:styles xmlns:w="{_W_NS}">{entries}</w:styles>')


_METADATA_STYLES = ("Title", "Subtitle", "Author", "Date", "Abstract")


def _styled_paragraph(style: str, text: str) -> str:
    return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>{_run(text)}</w:p>'


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="docx conversion needs pandoc")
class TestDocxTextThatPandocLeavesOut:
    @pytest.mark.parametrize("track_changes", list(DocxTrackChanges))
    def test_leading_title_paragraphs_are_kept(self, tmp_path, track_changes):
        """Every paragraph before the body text is shown once and in order, including a second Title."""
        path = tmp_path / "memo.docx"
        cover = [("Title", "Project Alder")] + [(style, f"{style} line") for style in _METADATA_STYLES]
        paragraphs = [_styled_paragraph(style, text) for style, text in cover]
        _write_docx(path, [*paragraphs, _paragraph(_INDEMNITY)], styles=_METADATA_STYLES)

        text = read_file_as_text(path, track_changes=track_changes)

        assert text == "\n\n".join([text for _, text in cover] + [_INDEMNITY]) + "\n"

    @pytest.mark.parametrize(("removed_tag", "added_tag"), [("del", "ins"), ("moveFrom", "moveTo")])
    @pytest.mark.parametrize(
        ("attributes", "author"),
        [
            ("", ""),
            ('w:id="7"', ""),
            ('w:author="A"', "A"),
            ('w:author="A > B"', "A > B"),
            ('w:id="7" w:author="A"', "A"),
        ],
    )
    def test_tracked_change_without_id_or_author_is_kept(self, tmp_path, removed_tag, added_tag, attributes, author):
        """A tracked change reads the same whether or not the file gives its id and author."""
        path = tmp_path / "redline.docx"
        text_tag = "delText" if removed_tag == "del" else "t"
        _write_docx(path, [
            f'<w:p>{_run("Pay in ")}'
            f"<w:{removed_tag} {attributes} {_W_DATE}><w:r><w:{text_tag}>30</w:{text_tag}></w:r></w:{removed_tag}>"
            f'<w:{added_tag} {attributes} {_W_DATE}>{_run("60")}</w:{added_tag}>{_run(" days.")}</w:p>'
        ])

        marked = read_file_as_text(path, track_changes=DocxTrackChanges.ALL)
        accepted = read_file_as_text(path, track_changes=DocxTrackChanges.ACCEPT)

        span = f'author="{author}" date="2026-01-01T00:00:00Z"'
        assert marked == f"Pay in [30]{{.deletion {span}}}[60]{{.insertion {span}}} days.\n"
        assert accepted == "Pay in 60 days.\n"

    def test_file_that_is_not_a_package_is_unreadable(self, tmp_path):
        path = tmp_path / "memo.docx"
        path.write_bytes(b"not a zip archive")

        with pytest.raises(DeliverableReadError, match="could not read memo.docx: pandoc failed"):
            read_deliverable_as_text(path)


class TestDocxMarginComments:
    def test_lists_author_commented_passage_and_text(self, tmp_path):
        path = tmp_path / "memo.docx"
        _write_docx(path, [_commented_paragraph(0, _run(_INDEMNITY))], comments=[_INDEMNITY_COMMENT])

        block = _format_docx_comments(_read_docx_comments(path))

        assert block == f'\n\n## Margin comments\n\n- [Buyer Counsel] on "{_INDEMNITY}": Cap at 12 months of fees.'

    def test_passage_keeps_insertions_and_leaves_out_deletions(self, tmp_path):
        path = tmp_path / "memo.docx"
        runs = (
            _run("Kept ")
            + f'<w:del w:id="9" w:author="A" {_W_DATE}><w:r><w:delText>struck </w:delText></w:r></w:del>'
            + f'<w:ins w:id="8" w:author="A" {_W_DATE}>{_run("added")}</w:ins>'
        )
        _write_docx(path, [_commented_paragraph(0, runs)], comments=[_INDEMNITY_COMMENT])

        assert [comment.passage for comment in _read_docx_comments(path)] == ["Kept added"]

    def test_long_passage_is_cut(self, tmp_path):
        path = tmp_path / "memo.docx"
        _write_docx(path, [_commented_paragraph(0, _run("clause " * 100))], comments=[_INDEMNITY_COMMENT])

        (comment,) = _read_docx_comments(path)

        assert comment.passage is not None
        assert comment.passage.endswith("...")
        assert len(comment.passage) <= _COMMENT_PASSAGE_MAX_CHARS + len("...")

    def test_reference_only_comment_has_no_passage(self, tmp_path):
        path = tmp_path / "memo.docx"
        _write_docx(path, [_referenced_paragraph(0, "Body text.")], comments=[("", "Unsigned note.")])

        assert _format_docx_comments(_read_docx_comments(path)) == "\n\n## Margin comments\n\n- Unsigned note."

    def test_skips_comments_without_a_reference(self, tmp_path):
        path = tmp_path / "memo.docx"
        range_only = f'<w:p><w:commentRangeStart w:id="1"/>{_run(_INDEMNITY)}<w:commentRangeEnd w:id="1"/></w:p>'
        _write_docx(
            path,
            [_paragraph("Body text."), range_only],
            comments=[("Reviewer", "Unmarked note."), ("Reviewer", "Range-only note.")],
        )

        assert _read_docx_comments(path) == []

    def test_returns_empty_without_comments_part(self, tmp_path):
        path = tmp_path / "memo.docx"
        _write_docx(path, [_paragraph("Body text.")])

        assert _read_docx_comments(path) == []
        assert _format_docx_comments([]) == ""

    def test_returns_empty_for_non_zip_file(self, tmp_path):
        path = tmp_path / "memo.docx"
        path.write_bytes(b"not a zip archive")

        assert _read_docx_comments(path) == []

    @pytest.mark.skipif(shutil.which("pandoc") is None, reason="docx conversion needs pandoc")
    def test_accepted_text_ends_with_comments(self, tmp_path):
        path = tmp_path / "memo.docx"
        _write_docx(path, [_commented_paragraph(0, _run(_INDEMNITY))], comments=[_INDEMNITY_COMMENT])

        text = read_file_as_text(path)

        assert text.count("Cap at 12 months of fees.") == 1
        assert text.endswith(f'- [Buyer Counsel] on "{_INDEMNITY}": Cap at 12 months of fees.')

    def test_lists_only_comments_missing_from_pandoc_output(self, tmp_path, monkeypatch):
        path = tmp_path / "memo.docx"
        paragraphs = [_commented_paragraph(0, _run(_INDEMNITY)), _commented_paragraph(1, _run("Buyer shall pay."))]
        _write_docx(path, paragraphs, comments=[_INDEMNITY_COMMENT, ("Buyer Counsel", "Confirm the payment date.")])
        pandoc_output = (
            f'[Cap at 12 months of fees.]{{.comment-start id="0" author="Buyer Counsel"}}{_INDEMNITY}'
            '[]{.comment-end id="0"}\n\nBuyer shall pay.\n'
        )
        monkeypatch.setattr(
            "lab_core.evaluation.scoring.subprocess.run",
            lambda _cmd, **_kwargs: SimpleNamespace(returncode=0, stdout=pandoc_output, stderr=""),
        )

        text = read_file_as_text(path, track_changes=DocxTrackChanges.ALL)

        assert text == (
            pandoc_output
            + '\n\n## Margin comments\n\n- [Buyer Counsel] on "Buyer shall pay.": Confirm the payment date.'
        )

    @pytest.mark.skipif(shutil.which("pandoc") is None, reason="docx conversion needs pandoc")
    def test_redline_text_shows_each_comment_once(self, tmp_path):
        path = tmp_path / "memo.docx"
        inserted = f'<w:ins w:id="8" w:author="A" {_W_DATE}><w:commentRangeStart w:id="2"/>{_run("Net 30.")}</w:ins>'
        paragraphs = [
            _commented_paragraph(0, _run(_INDEMNITY)),
            _referenced_paragraph(1, "Buyer shall pay."),
            f'<w:p>{inserted}<w:commentRangeEnd w:id="2"/><w:r><w:commentReference w:id="2"/></w:r></w:p>',
        ]
        comments = [
            _INDEMNITY_COMMENT,
            ("Buyer Counsel", "Confirm the payment date."),
            ("Buyer Counsel", "Added payment terms."),
        ]
        _write_docx(path, paragraphs, comments=comments)

        text = read_file_as_text(path, track_changes=DocxTrackChanges.ALL)

        for _, comment_text in comments:
            assert text.count(comment_text) == 1


class TestScoringSymlinkContainment:
    @pytest.fixture(autouse=True)
    def _pandoc_on_path(self, monkeypatch):
        monkeypatch.setattr("lab_core.evaluation.scoring.pandoc_version", lambda: "3.11")

    def test_escaping_deliverable_symlink_is_treated_as_missing(self, tmp_path):
        secret = tmp_path / "task.json"
        secret.write_text('{"match_criteria": "GOLD_SECRET"}')
        run_dir = tmp_path / "run"
        (run_dir / "output").mkdir(parents=True)
        (run_dir / "output" / "memo.md").symlink_to(secret)
        judge = _mock_judge_all("pass")

        result = score_rubric(_make_criteria(1), run_dir, judge, "Task", parallel=1)

        assert result.score == 0.0
        assert result.criteria_results[0]["verdict"] == "fail"
        judge.evaluate_from_file.assert_not_called()

    def test_escaping_symlink_ignored_in_full_output_fallback(self, tmp_path):
        secret = tmp_path / ".env"
        secret.write_text("ANTHROPIC_API_KEY=sk-secret")
        run_dir = tmp_path / "run"
        (run_dir / "output").mkdir(parents=True)
        (run_dir / "output" / "leak.md").symlink_to(secret)
        judge = _mock_judge_all("pass")
        criteria = [{"id": "C-01", "title": "Check", "match_criteria": "Guidance"}]

        result = score_rubric(criteria, run_dir, judge, "Task", parallel=1)

        assert result.score == 0.0
        judge.evaluate_from_file.assert_not_called()

    def test_escaping_symlink_not_previewed_by_llm_matcher(self, tmp_path, monkeypatch):
        secret = tmp_path / ".env"
        secret.write_text("ANTHROPIC_API_KEY=sk-secret")
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        (output_dir / "draft.md").symlink_to(secret)
        prompts = []

        class _Client:
            class messages:
                @staticmethod
                def create(**kwargs):
                    prompts.append(kwargs["messages"][0]["content"])
                    raise RuntimeError("stop")

        monkeypatch.setattr("lab_core.evaluation.scoring.anthropic.Anthropic", _Client)
        _llm_match_deliverables({"memo.md": "memo.md"}, ["draft.md"], output_dir)

        assert prompts and "sk-secret" not in prompts[0]

    def test_escaping_docx_symlink_does_not_require_pandoc(self, tmp_path, monkeypatch):
        monkeypatch.setattr("lab_core.evaluation.scoring.pandoc_version", lambda: None)
        outside = tmp_path / "outside.docx"
        outside.write_bytes(b"fake")
        run_dir = tmp_path / "run"
        (run_dir / "output").mkdir(parents=True)
        (run_dir / "output" / "memo.docx").symlink_to(outside)
        judge = _mock_judge_all("pass")

        result = score_rubric(_make_criteria(1, deliverable="memo.docx"), run_dir, judge, "Task", parallel=1)

        assert result.score == 0.0
        judge.evaluate_from_file.assert_not_called()

    def test_internal_symlink_within_output_is_scored(self, tmp_path):
        run_dir = _setup_run_dir(tmp_path, output_text="Real memo.", filename="final.md")
        (run_dir / "output" / "memo.md").symlink_to("final.md")
        judge = _mock_judge_all("pass")

        result = score_rubric(_make_criteria(1), run_dir, judge, "Task", parallel=1)

        assert result.score == 1.0
        assert "Real memo." in judge.evaluate_from_file.call_args.kwargs["variables"]["agent_output"]

    def test_nested_deliverable_file_is_loaded(self, tmp_path):
        """Output-relative POSIX paths should be preserved when loading matched files."""
        criteria = _make_criteria(1)
        criteria[0]["deliverables"] = ["memo.md"]

        run_dir = tmp_path / "run"
        nested_output_dir = run_dir / "output" / "final"
        nested_output_dir.mkdir(parents=True)
        (nested_output_dir / "memo.md").write_text("Nested memo content.", encoding="utf-8")

        judge = _mock_judge_all("pass")
        result = score_rubric(criteria, run_dir, judge, "Test task", parallel=1)

        assert result.score == 1.0
        agent_output = judge.evaluate_from_file.call_args.kwargs["variables"]["agent_output"]
        assert "Nested memo content." in agent_output
        assert "(File not found" not in agent_output

    def test_llm_matcher_uses_configured_judge_and_rejects_used_files(self, tmp_path, monkeypatch):
        """When a Judge with an adapter is supplied, LLM deliverable matching uses it
        and refuses to assign files outside remaining_files."""
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        (output_dir / "exact.md").write_text("exact", encoding="utf-8")
        (output_dir / "alt.md").write_text("alt", encoding="utf-8")
        (output_dir / "other.md").write_text("other", encoding="utf-8")

        class _FakeResponse:
            text = '{"memo.docx": "alt.md", "summary.docx": "exact.md"}'

        calls = []

        class _FakeAdapter:
            accepts_json_schema = True

            def complete_json(self, prompt, json_schema=None, schema_name="reply"):
                calls.append((prompt, json_schema, schema_name))
                return _FakeResponse()

        class _FakeJudge:
            adapter = _FakeAdapter()

        # Refuse Anthropic fallback if called.
        monkeypatch.setattr(
            "lab_core.evaluation.scoring.anthropic.Anthropic",
            lambda: (_ for _ in ()).throw(AssertionError("should not call Anthropic directly")),
        )

        # Neither .docx exists and there are two unused .md files, so LLM matching runs.
        matches = _match_deliverables_with_methods(
            {"exact.md": "exact.md", "memo.docx": "memo.docx", "summary.docx": "summary.docx"},
            ["exact.md", "alt.md", "other.md"],
            output_dir=output_dir,
            judge=_FakeJudge(),
        )
        assert calls and calls[0][2] == "deliverable_matches"
        assert matches["exact.md"] == {"file": "exact.md", "method": "exact"}
        assert matches["memo.docx"] == {"file": "alt.md", "method": "llm"}
        # exact.md is already used, so it must NOT be reassigned to summary.docx.
        assert matches["summary.docx"] == {"file": None, "method": "missing"}


# ── Word Header and Footer Tests ─────────────────────────────────────

_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _header_part(tag: str, inner: str) -> str:
    """Return a `w:hdr` or `w:ftr` part holding `inner` paragraphs."""
    return (
        f'<w:{tag} xmlns:w="{_W_NS}" xmlns:v="urn:schemas-microsoft-com:vml" '
        f'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">{inner}</w:{tag}>'
    )


def _write_docx_with_sections(
    path: Path,
    sections: list[list[tuple[str, str, str] | str]],
    parts: dict[str, str],
    *,
    even_pages: bool = False,
    body: str = "",
    document_text: str | None = None,
) -> None:
    """Write a .docx whose sections reference header and footer parts.

    Each section lists (reference tag, page type, part name) tuples, such as
    ("headerReference", "default", "header1.xml"), and raw XML strings to add to its
    `w:sectPr`, such as "<w:titlePg/>". `parts` maps part names under word/ to their
    XML; part i gets relationship id rId{i + 10}, and a part no section lists is
    written but never referenced. `document_text` replaces word/document.xml as is.
    """
    xml_decl = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    rel_ids = {name: f"rId{i + 10}" for i, name in enumerate(parts)}
    rel_type = {"header": "header", "footer": "footer"}
    document_rels = "".join(
        f'<Relationship Id="{rel_ids[name]}" Type="{_REL_TYPE}/{rel_type[name[:6]]}" Target="{name}"/>'
        for name in parts
    )
    if even_pages:
        document_rels += f'<Relationship Id="rId1" Type="{_REL_TYPE}/settings" Target="settings.xml"/>'
    sect_prs = [
        "<w:sectPr>"
        + "".join(
            entry if isinstance(entry, str) else f'<w:{entry[0]} w:type="{entry[1]}" r:id="{rel_ids[entry[2]]}"/>'
            for entry in section
        )
        + "</w:sectPr>"
        for section in sections
    ]
    # Every section but the last ends a paragraph; the last is the body's own sectPr.
    body_xml = body + "".join(f"<w:p><w:pPr>{sect_pr}</w:pPr></w:p>" for sect_pr in sect_prs[:-1]) + sect_prs[-1]
    document = f'{xml_decl}<w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>{body_xml}</w:body></w:document>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as package:
        package.writestr(
            "[Content_Types].xml",
            f'{xml_decl}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        package.writestr(
            "_rels/.rels",
            f'{xml_decl}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_REL_TYPE}/officeDocument" Target="word/document.xml"/></Relationships>',
        )
        package.writestr("word/document.xml", document if document_text is None else document_text)
        package.writestr(
            "word/_rels/document.xml.rels",
            f'{xml_decl}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{document_rels}</Relationships>",
        )
        if even_pages:
            package.writestr("word/settings.xml", f'<w:settings xmlns:w="{_W_NS}"><w:evenAndOddHeaders/></w:settings>')
        for name, xml in parts.items():
            package.writestr(f"word/{name}", xml)


_PRIVILEGED = _header_part("hdr", _paragraph("PRIVILEGED AND CONFIDENTIAL"))
_PAGE_FOOTER = _header_part(
    "ftr", '<w:p><w:r><w:t xml:space="preserve">Page </w:t></w:r><w:fldSimple w:instr=" PAGE ">' + _run("1") + "</w:fldSimple></w:p>"
)


class TestDocxHeadersFooters:
    def test_lists_referenced_header_footer_and_watermark(self, tmp_path):
        path = tmp_path / "memo.docx"
        watermark = '<w:p><w:r><w:pict><v:shape><v:textpath string="DRAFT"/></v:shape></w:pict></w:r></w:p>'
        _write_docx_with_sections(
            path,
            [[("headerReference", "default", "header1.xml"), ("footerReference", "default", "footer1.xml")]],
            {
                "header1.xml": _header_part("hdr", _paragraph("PRIVILEGED AND CONFIDENTIAL") + watermark),
                "footer1.xml": _PAGE_FOOTER,
                "header2.xml": _header_part("hdr", _paragraph("Superseded header")),
            },
        )

        block = _format_docx_headers_footers(_read_docx_headers_footers(path))

        assert block == (
            "\n\n## Headers and footers\n\n"
            "- Header: PRIVILEGED AND CONFIDENTIAL\n"
            "- Watermark: DRAFT\n"
            "- Footer: Page 1"
        )

    def test_first_and_even_page_parts_need_their_switches(self, tmp_path):
        references: list[tuple[str, str, str] | str] = [
            ("headerReference", "default", "header1.xml"),
            ("headerReference", "first", "header2.xml"),
            ("headerReference", "even", "header3.xml"),
        ]
        parts = {
            "header1.xml": _PRIVILEGED,
            "header2.xml": _header_part("hdr", _paragraph("Cover page")),
            "header3.xml": _header_part("hdr", _paragraph("Even page")),
        }
        off = tmp_path / "off.docx"
        on = tmp_path / "on.docx"
        _write_docx_with_sections(off, [references], parts)
        _write_docx_with_sections(on, [[*references, "<w:titlePg/>"]], parts, even_pages=True)

        assert [item.text for item in _read_docx_headers_footers(off)] == ["PRIVILEGED AND CONFIDENTIAL"]
        assert _format_docx_headers_footers(_read_docx_headers_footers(on)) == (
            "\n\n## Headers and footers\n\n"
            "- Header: PRIVILEGED AND CONFIDENTIAL\n"
            "- Header (first page): Cover page\n"
            "- Header (even pages): Even page"
        )

    def test_shows_tracked_changes_accepted_and_skips_fallback_copies(self, tmp_path):
        path = tmp_path / "memo.docx"
        inner = (
            "<w:p>"
            f'<w:del w:id="1" w:author="A" {_W_DATE}><w:r><w:delText>DRAFT </w:delText></w:r></w:del>'
            f'<w:del w:id="4" w:author="A" {_W_DATE}>{_run("Struck ")}</w:del>'
            f'<w:moveFrom w:id="2" w:author="A" {_W_DATE}>{_run("Old ")}</w:moveFrom>'
            f'<w:ins w:id="3" w:author="A" {_W_DATE}>{_run("FINAL")}</w:ins>'
            "</w:p>"
            "<w:p><w:r><mc:AlternateContent>"
            f"<mc:Choice Requires=\"wps\"><w:txbxContent>{_paragraph('Box text')}</w:txbxContent></mc:Choice>"
            f"<mc:Fallback><w:txbxContent>{_paragraph('Box text')}</w:txbxContent></mc:Fallback>"
            "</mc:AlternateContent></w:r></w:p>"
        )
        _write_docx_with_sections(path, [[("headerReference", "default", "header1.xml")]], {"header1.xml": _header_part("hdr", inner)})

        assert [item.text for item in _read_docx_headers_footers(path)] == ["FINAL Box text"]

    def test_later_sections_use_earlier_references(self, tmp_path):
        path = tmp_path / "memo.docx"
        _write_docx_with_sections(
            path,
            [
                [("headerReference", "default", "header1.xml"), ("headerReference", "first", "header2.xml")],
                ["<w:titlePg/>"],
            ],
            {"header1.xml": _PRIVILEGED, "header2.xml": _header_part("hdr", _paragraph("Cover page"))},
        )

        assert [(item.page, item.text) for item in _read_docx_headers_footers(path)] == [
            ("default", "PRIVILEGED AND CONFIDENTIAL"),
            ("first", "Cover page"),
        ]

    def test_ignores_section_properties_saved_as_a_tracked_change(self, tmp_path):
        path = tmp_path / "memo.docx"
        # rId11 is header2.xml, which only the superseded section properties reference.
        old_properties = (
            f'<w:sectPrChange w:id="5" w:author="A" {_W_DATE}>'
            '<w:sectPr><w:headerReference w:type="default" r:id="rId11"/></w:sectPr></w:sectPrChange>'
        )
        _write_docx_with_sections(
            path,
            [[("headerReference", "default", "header1.xml"), old_properties]],
            {"header1.xml": _PRIVILEGED, "header2.xml": _header_part("hdr", _paragraph("Superseded header"))},
        )

        assert [item.text for item in _read_docx_headers_footers(path)] == ["PRIVILEGED AND CONFIDENTIAL"]

    def test_alignment_tabs_and_non_breaking_hyphens(self, tmp_path):
        path = tmp_path / "memo.docx"
        inner = (
            '<w:p><w:r><w:t>Non</w:t><w:noBreakHyphen/><w:t>Disclosure Agreement</w:t>'
            '<w:ptab w:relativeTo="margin" w:alignment="right" w:leader="none"/><w:t>DRAFT</w:t></w:r></w:p>'
        )
        _write_docx_with_sections(path, [[("headerReference", "default", "header1.xml")]], {"header1.xml": _header_part("hdr", inner)})

        assert [item.text for item in _read_docx_headers_footers(path)] == ["Non-Disclosure Agreement DRAFT"]

    def test_reads_parts_with_a_bare_ampersand_and_skips_broken_parts(self, tmp_path):
        path = tmp_path / "memo.docx"
        rel_ids = {"header1.xml": "rId10", "footer1.xml": "rId11"}
        document = (
            f'<w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>'
            "<w:p><w:r><w:t>Smith & Jones &amp; Co.</w:t></w:r></w:p>"
            f'<w:sectPr><w:headerReference w:type="default" r:id="{rel_ids["header1.xml"]}"/>'
            f'<w:footerReference w:type="default" r:id="{rel_ids["footer1.xml"]}"/></w:sectPr>'
            "</w:body></w:document>"
        )
        _write_docx_with_sections(
            path,
            [[]],
            {"header1.xml": _PRIVILEGED, "footer1.xml": "<w:ftr><w:p>"},
            document_text=document,
        )

        assert [item.text for item in _read_docx_headers_footers(path)] == ["PRIVILEGED AND CONFIDENTIAL"]

    def test_repeated_text_is_listed_once(self, tmp_path):
        path = tmp_path / "memo.docx"
        _write_docx_with_sections(
            path,
            [[("footerReference", "default", "footer1.xml")], [("footerReference", "default", "footer2.xml")]],
            {"footer1.xml": _PAGE_FOOTER, "footer2.xml": _PAGE_FOOTER},
        )

        assert [(item.kind, item.text) for item in _read_docx_headers_footers(path)] == [("Footer", "Page 1")]

    def test_returns_empty_without_headers_or_package(self, tmp_path):
        plain = tmp_path / "plain.docx"
        _write_docx(plain, [_paragraph(_INDEMNITY)])
        not_zip = tmp_path / "broken.docx"
        not_zip.write_text("not a zip")

        assert _read_docx_headers_footers(plain) == []
        assert _read_docx_headers_footers(not_zip) == []
        assert _format_docx_headers_footers([]) == ""

    def test_text_lists_headers_after_body_and_before_comments(self, tmp_path, monkeypatch):
        path = tmp_path / "memo.docx"
        _write_docx_with_sections(path, [[("headerReference", "default", "header1.xml")]], {"header1.xml": _PRIVILEGED})
        monkeypatch.setattr(
            "lab_core.evaluation.scoring.subprocess.run",
            lambda _cmd, **_kwargs: SimpleNamespace(returncode=0, stdout="Body text.\n", stderr=""),
        )
        monkeypatch.setattr(
            "lab_core.evaluation.scoring._read_docx_comments",
            lambda _path: [_DocxComment(comment_id="0", author="Buyer Counsel", text="Cap at 12 months.", passage=None)],
        )

        assert read_file_as_text(path) == (
            "Body text.\n"
            "\n\n## Headers and footers\n\n- Header: PRIVILEGED AND CONFIDENTIAL"
            "\n\n## Margin comments\n\n- [Buyer Counsel] Cap at 12 months."
        )

    @pytest.mark.skipif(shutil.which("pandoc") is None, reason="docx conversion needs pandoc")
    def test_pandoc_text_gains_header_and_footer_once(self, tmp_path):
        path = tmp_path / "memo.docx"
        _write_docx_with_sections(
            path,
            [[("headerReference", "default", "header1.xml"), ("footerReference", "default", "footer1.xml")]],
            {"header1.xml": _PRIVILEGED, "footer1.xml": _PAGE_FOOTER},
            body=_paragraph(_INDEMNITY),
        )

        text = read_file_as_text(path)

        assert _INDEMNITY in text
        assert text.count("PRIVILEGED AND CONFIDENTIAL") == 1
        assert text.endswith("- Header: PRIVILEGED AND CONFIDENTIAL\n- Footer: Page 1")


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="docx conversion needs pandoc")
def test_docx_leading_metadata_styles_preserved_by_scorer_and_sandbox_parser(tmp_path):
    """Issue #258: Title, Subtitle, Author, Date, and Abstract (including stacked repeats) survive pandoc."""
    from lab_core.sandbox.parsers.parse_doc import parse_docx

    def _styled_p(style: str, text: str) -> str:
        return f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'

    body = "".join([
        _styled_p("Title", "PRIMARY TITLE ONE"),
        _styled_p("Title", "STACKED TITLE TWO"),
        _styled_p("Subtitle", "TENANT-SIDE ISSUES MEMO"),
        _styled_p("Subtitle", "CONFIDENTIAL DRAFT"),
        _styled_p("Author", "Jane Counsel"),
        _styled_p("Date", "December 23, 2026"),
        _styled_p("Abstract", "Executive abstract summary."),
        _paragraph("Body paragraph follows."),
    ])
    path = tmp_path / "cover_styles.docx"
    _write_docx_with_sections(path, sections=[[]], parts={}, body=body)

    expected = [
        "PRIMARY TITLE ONE",
        "STACKED TITLE TWO",
        "TENANT-SIDE ISSUES MEMO",
        "CONFIDENTIAL DRAFT",
        "Jane Counsel",
        "December 23, 2026",
        "Executive abstract summary.",
        "Body paragraph follows.",
    ]
    for extractor in (read_file_as_text, lambda p: parse_docx(str(p))):
        out = extractor(path)
        for snippet in expected:
            assert snippet in out, f"Missing {snippet!r} in output: {out[:400]!r}"


def test_xlsx_uncached_formulas_and_equals_notes_recovered_without_nan(tmp_path):
    """Uncached openpyxl formulas evaluate cleanly and `=`-prefixed prose/banners stay readable."""
    import openpyxl
    from lab_core.sandbox.parsers.parse_doc import parse_xlsx

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Summary"
    ws["A1"], ws["B1"], ws["C1"] = "Item", "Amount", "Notes"
    ws["A2"], ws["B2"], ws["C2"] = "=== REVENUE SECTION ===", None, None
    ws["A3"], ws["B3"], ws["C3"] = "Base Fee", 1200, "= $1,200 × 65% = $780 net after limitation"
    ws["A4"], ws["B4"], ws["C4"] = "Adjustment", 300, "Standard"
    ws["A5"], ws["B5"], ws["C5"] = "Total", "=SUM(B3:B4)", '=IF(B5>1000,"Above threshold","Below")'
    ws["A6"], ws["B6"], ws["C6"] = "Rounded 65%", "=ROUND(B5*65%, 2)", "=XIRR(B3:B4, A3:A4)"

    path = tmp_path / "uncached.xlsx"
    wb.save(path)

    for extractor in (read_deliverable_as_text, lambda p: parse_xlsx(str(p))):
        out = extractor(path)
        assert "=== REVENUE SECTION ===" in out
        assert "$1,200 × 65% = $780 net after limitation" in out
        assert "1500" in out
        assert "Above threshold" in out
        assert "975" in out
        assert "=XIRR(B3:B4, A3:A4)" in out


@pytest.mark.skipif(shutil.which("pandoc") is None, reason="docx conversion needs pandoc")
def test_docx_word_numbering_materialized_on_headings_and_composite_clauses(tmp_path):
    """Issue #210: Word w:numPr heading numbers (including style-linked, isLgl, and deleted-heading skips)
    and composite/custom-label clause numbers survive pandoc in both scorer and sandbox parser."""
    from lab_core.sandbox.parsers.parse_doc import parse_docx

    xml_decl = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    styles_xml = (
        f'{xml_decl}<w:styles xmlns:w="{_W_NS}">'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
        '<w:pPr><w:outlineLvl w:val="0"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/>'
        '<w:pPr><w:outlineLvl w:val="1"/><w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr></w:pPr></w:style>'
        "</w:styles>"
    )
    numbering_xml = (
        f'{xml_decl}<w:numbering xmlns:w="{_W_NS}">'
        '<w:abstractNum w:abstractNumId="10">'
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="upperRoman"/><w:lvlText w:val="ARTICLE %1"/></w:lvl>'
        '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:isLgl/><w:lvlText w:val="Section %1.%2"/></w:lvl>'
        "</w:abstractNum>"
        '<w:abstractNum w:abstractNumId="20">'
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="Clause %1."/></w:lvl>'
        '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1.%2"/></w:lvl>'
        "</w:abstractNum>"
        '<w:num w:numId="1"><w:abstractNumId w:val="10"/></w:num>'
        '<w:num w:numId="2"><w:abstractNumId w:val="20"/></w:num>'
        "</w:numbering>"
    )
    doc_xml = (
        f'{xml_decl}<w:document xmlns:w="{_W_NS}"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>REPRESENTATIONS</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Organization.</w:t></w:r></w:p>'
        # Deleted Heading2 must NOT consume Section 1.2 in accept mode!
        f'<w:p><w:pPr><w:pStyle w:val="Heading2"/><w:rPr><w:del w:id="1" w:author="A" {_W_DATE}/></w:rPr></w:pPr>'
        f'<w:del w:id="2" w:author="A" {_W_DATE}><w:r><w:delText>Deleted Section.</w:delText></w:r></w:del></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Authority.</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr><w:r><w:t>Primary obligation.</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="1"/><w:numId w:val="2"/></w:numPr></w:pPr><w:r><w:t>First sub-obligation.</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="1"/><w:numId w:val="2"/></w:numPr></w:pPr><w:r><w:t>Second sub-obligation.</w:t></w:r></w:p>'
        "</w:body></w:document>"
    )

    path = tmp_path / "numbered.docx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            f'{xml_decl}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            f'{xml_decl}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_REL_TYPE}/officeDocument" Target="word/document.xml"/></Relationships>',
        )
        zf.writestr(
            "word/_rels/document.xml.rels",
            f'{xml_decl}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_REL_TYPE}/styles" Target="styles.xml"/>'
            f'<Relationship Id="rId2" Type="{_REL_TYPE}/numbering" Target="numbering.xml"/></Relationships>',
        )
        zf.writestr("word/styles.xml", styles_xml)
        zf.writestr("word/numbering.xml", numbering_xml)
        zf.writestr("word/document.xml", doc_xml)

    for extractor in (read_deliverable_as_text, lambda p: parse_docx(str(p))):
        out = extractor(path)
        assert "# ARTICLE I REPRESENTATIONS" in out
        assert "## Section 1.1 Organization." in out
        assert "## Section 1.2 Authority." in out
        assert "Clause 1. Primary obligation." in out
        assert "1.1 First sub-obligation." in out
        assert "1.2 Second sub-obligation." in out


def test_score_rubric_warms_each_deliverable_group_before_the_rest_and_converts_once(tmp_path, monkeypatch):
    """Cache-friendly scheduling: one criterion per deliverable set runs first; files convert once."""
    import threading
    from lab_core.evaluation import scoring

    run_dir = tmp_path / "run"
    (run_dir / "output").mkdir(parents=True)
    (run_dir / "output" / "memo.md").write_text("Memo body.", encoding="utf-8")
    (run_dir / "output" / "summary.md").write_text("Summary body.", encoding="utf-8")
    criteria = [
        {"id": f"C-{i:03d}", "title": f"T{i}", "match_criteria": "PASS if x. FAIL if not.",
         "deliverables": ["memo.md"] if i % 2 else ["summary.md"]}
        for i in range(1, 9)
    ]
    reads: list[str] = []
    real_read = scoring.read_deliverable_as_text
    monkeypatch.setattr(scoring, "read_deliverable_as_text",
                        lambda p, **kw: (reads.append(p.name), real_read(p, **kw))[1])

    order: list[str] = []
    lock = threading.Lock()

    class _Judge:
        supports_cache_marker = True

        def evaluate_from_file(self, prompt_name, variables, cache_marker=None):
            assert cache_marker == "## Criterion"
            with lock:
                order.append(variables["criterion_title"])
            return {"verdict": "pass", "reasoning": "ok"}

    result = score_rubric(criteria, run_dir, _Judge(), "Task", parallel=4)

    assert [c["id"] for c in result.criteria_results] == [c["id"] for c in criteria]
    assert set(order[:2]) == {"T1", "T2"}  # first criterion of each deliverable group
    assert sorted(reads) == ["memo.md", "summary.md"]
    assert result.score == 1.0


def test_decisions_register_isolated_from_deliverables_and_audits_failures_only(tmp_path):
    """decisions_register.md never hijacks deliverable matching, never alters primary score,
    and runs two-step audit calls only on failed criteria over real deliverables."""
    from lab_core.evaluation.scoring import _match_deliverables_with_methods

    run_dir = tmp_path / "run"
    out_dir = run_dir / "output"
    out_dir.mkdir(parents=True)
    (out_dir / "memo.md").write_text("Primary legal memo.", encoding="utf-8")
    (out_dir / "decisions_register.md").write_text(
        "# Decisions Register\n"
        "- **Section 14.2 Limitation of Liability:** Reviewed MSA § 14.2 and Schedule C. "
        "Chose carve-out framing over total cap exclusion due to Delaware precedent.",
        encoding="utf-8",
    )

    # 1. Deliverable matching must NOT match decisions_register.md to a missing .md deliverable.
    matches = _match_deliverables_with_methods(
        {"memo.md": "memo.md", "missing_register.md": "missing_register.md"},
        ["memo.md", "decisions_register.md"],
        output_dir=out_dir,
    )
    assert matches["memo.md"] == {"file": "memo.md", "method": "exact"}
    assert matches["missing_register.md"] == {"file": None, "method": "missing"}

    # 2. Scoring: 4 criteria (1 pass, 2 fail on memo.md, 1 fail due to missing annex.md).
    criteria = [
        {"id": "C-001", "title": "C1", "match_criteria": "PASS if ok. FAIL if not.", "deliverables": ["memo.md"]},
        {"id": "C-002", "title": "C2", "match_criteria": "PASS if cap. FAIL if not.", "deliverables": ["memo.md"]},
        {"id": "C-003", "title": "C3", "match_criteria": "PASS if fee. FAIL if not.", "deliverables": ["memo.md"]},
        {"id": "C-004", "title": "C4", "match_criteria": "PASS if annex. FAIL if not.", "deliverables": ["annex.md"]},
    ]
    calls: list[tuple[str, str, str | None]] = []

    class _AuditJudge:
        supports_cache_marker = True
        supports_custom_schema = True

        def evaluate_from_file(
            self, prompt_name, variables, *, cache_marker=None, schema=None, schema_name="verdict", parser=None
        ):
            calls.append((prompt_name, variables["criterion_title"], cache_marker))
            if prompt_name == "rubric_criterion":
                assert "Decisions Register" not in variables["agent_output"]
                if variables["criterion_title"] == "C1":
                    return {"verdict": "pass", "reasoning": "satisfied"}
                return {"verdict": "fail", "reasoning": f"missed {variables['criterion_title']}"}
            assert prompt_name == "decisions_register_check"
            assert cache_marker == "## Failed Criterion"
            assert schema_name == "decision_register_audit"
            assert "Section 14.2" in variables["decisions_register"]
            if variables["criterion_title"] == "C2":
                return {"decision_status": "considered_justified", "reasoning": "Logged § 14.2 trade-off."}
            return {"decision_status": "considered_unjustified", "reasoning": "Fee math contradicted."}

    result = score_rubric(criteria, run_dir, _AuditJudge(), "Test task", parallel=2)

    # Primary score stays strictly unadjusted: 1/4 = 0.25.
    assert result.score == pytest.approx(0.25)
    assert result.decisions_register == {
        "file": "decisions_register.md",
        "n_failed": 3,
        "n_considered": 2,
        "n_justified": 1,
        "n_considered_unjustified": 1,
        "n_unconsidered": 1,
        "n_errors": 0,
    }
    by_id = {c["id"]: c for c in result.criteria_results}
    assert "decision_status" not in by_id["C-001"]  # passing criteria untouched
    assert by_id["C-002"]["decision_status"] == "considered_justified"
    assert by_id["C-003"]["decision_status"] == "considered_unjustified"
    assert by_id["C-004"]["decision_status"] == "unconsidered"
    assert "required deliverable missing" in by_id["C-004"]["decision_reasoning"]
    # Step 2 only called for C2 and C3 (never C1 pass or C4 missing deliverable).
    dr_calls = [title for pname, title, _ in calls if pname == "decisions_register_check"]
    assert sorted(dr_calls) == ["C2", "C3"]


def test_decisions_register_symlink_outside_output_is_ignored(tmp_path):
    """A symlinked decisions_register.md pointing outside output/ is never read."""
    secret = tmp_path / "secret.md"
    secret.write_text("CONFIDENTIAL OUTSIDE OUTPUT", encoding="utf-8")
    run_dir = tmp_path / "run"
    out_dir = run_dir / "output"
    out_dir.mkdir(parents=True)
    (out_dir / "memo.md").write_text("Memo.", encoding="utf-8")
    (out_dir / "decisions_register.md").symlink_to(secret)

    criteria = [{"id": "C-001", "title": "C1", "match_criteria": "PASS if x. FAIL if not."}]
    prompts_seen: list[str] = []

    class _Judge:
        def evaluate_from_file(self, prompt_name, variables):
            prompts_seen.append(prompt_name)
            assert "CONFIDENTIAL OUTSIDE OUTPUT" not in json.dumps(variables)
            return {"verdict": "fail", "reasoning": "missed"}

    result = score_rubric(criteria, run_dir, _Judge(), "Task", parallel=1)
    assert result.decisions_register is None
    assert prompts_seen == ["rubric_criterion"]
