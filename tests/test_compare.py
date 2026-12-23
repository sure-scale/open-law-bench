import json
from pathlib import Path
import subprocess
import sys

import pytest

from tests.reporting_helpers import reporting_env, write_scores

from lab_core.evaluation import charts
from lab_core.evaluation.compare import (
    MODEL_INFO,
    _aggregate_across_tasks,
    _comparison_scores,
    _compute_cost,
    _model_info,
    _pretty_label,
    collect_runs,
)


@pytest.mark.parametrize("scope", [["--task", "test/task"], ["--area", "test"], ["--all"]])
def test_comparison_cli_without_scores_fails(tmp_path, scope):
    result = subprocess.run(
        [sys.executable, "-m", "lab_core.evaluation.compare", *scope],
        cwd=Path(__file__).resolve().parents[1],
        env=reporting_env(tmp_path),
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert "No scored runs found" in result.stdout
    assert result.returncode != 0
    assert not list(tmp_path.rglob("comparison.html"))


@pytest.mark.parametrize("scope", [["--task", "wanted/task"], ["--area", "wanted"]])
@pytest.mark.parametrize("stale", [False, True])
def test_comparison_cli_does_not_use_unrelated_scores(tmp_path, scope, stale):
    write_scores(tmp_path, "unrelated/task")
    dashboard = tmp_path / "results/comparisons" / scope[1] / "comparison.html"
    if stale:
        dashboard.parent.mkdir(parents=True)
        dashboard.write_text("previous dashboard", encoding="utf-8")
    before = {p: p.read_bytes() for p in tmp_path.rglob("comparison.html")}

    result = subprocess.run(
        [sys.executable, "-m", "lab_core.evaluation.compare", *scope],
        cwd=Path(__file__).resolve().parents[1], env=reporting_env(tmp_path),
        capture_output=True, encoding="utf-8", timeout=60,
    )

    assert result.returncode == 1, result.stderr
    assert f"No scored runs found for {scope[0][2:]}: {scope[1]}" in result.stdout
    assert "HTML written" not in result.stdout
    assert {p: p.read_bytes() for p in tmp_path.rglob("comparison.html")} == before


def test_specific_model_variant_uses_its_own_pricing():
    assert _pretty_label("gpt-5.4-mini", None) == "GPT-5.4 Mini"
    assert _compute_cost("gpt-5.4-mini", 1_000_000, 1_000_000) == 5.25


@pytest.mark.parametrize(
    ("model", "label", "cost"),
    [
        ("claude-opus-5-5", "Opus 5.5", 24.0),
        ("claude-opus-5", "Opus 5", 30.0),
        ("claude-sonnet-5-5", "Sonnet 5.5", 12.0),
        ("claude-fable-5-1", "Fable 5.1", 60.0),
        ("gpt-6-astra", "GPT-6 Astra", 60.0),
        ("gpt-6.1-sol", "GPT-6.1 Sol", 12.0),
        ("gpt-6-sol", "GPT-6 Sol", 12.0),
        ("gpt-6-luna", "GPT-6 Luna", 0.6),
        ("claude-fable-5-2", "Fable 5.2", 48.0),
        ("claude-haiku-5-5", "Haiku 5.5", 0.6),
        ("gpt-6.2-astra", "GPT-6.2 Astra", 48.0),
        ("gpt-6.2-sol", "GPT-6.2 Sol", 12.0),
        ("gpt-6.1-terra", "GPT-6.1 Terra", 6.0),
        ("gemini-4-neon", "Gemini 4 Neon", 18.0),
        ("gemini-4-hydrogen", "Gemini 4 Hydrogen", 9.0),
        ("gemini-4-carbon", "Gemini 4 Carbon", 24.0),
        ("gemini-3.8-flash", "Gemini 3.8 Flash", 9.0),
        ("mistral-large-4", "Mistral Large 4", 2.8),
        ("meta/muse-spark-1.3", "Muse Spark 1.3", 5.5),
        ("meta/muse-spark-1.3-contributor", "Muse Spark 1.3 Contributor", 0.3),
        ("meta/muse-ember-1.0", "Muse Ember 1.0", 0.6),
        ("meta/muse-wonder-1.0", "Muse Wonder 1.0", 24.0),
        ("baseten/zai-org/GLM-5.4", "GLM 5.4 (Baseten)", 5.8),
        ("baseten/zai-org/GLM-5.3-Fast", "GLM 5.3 Fast (Baseten)", 8.7),
        ("baseten/moonshotai/Kimi-K3", "Kimi K3 (Baseten)", 18.0),
        ("baseten/moonshotai/Kimi-K3.1-Pro", "Kimi K3.1 Pro (Baseten)", 12.0),
        ("baseten/deepseek-ai/DeepSeek-V4.1-Flash", "DeepSeek V4.1 Flash (Baseten)", 1.5),
    ],
)
def test_newer_model_ids_resolve_to_their_own_entry(model, label, cost):
    assert _pretty_label(model, None) == label
    assert _compute_cost(model, 1_000_000, 1_000_000) == pytest.approx(cost)


def test_dated_snapshot_uses_family_pricing():
    assert _compute_cost("claude-haiku-4-5-20251001", 1_000_000, 1_000_000) == 6.0


def test_longest_hosted_model_match_wins():
    assert _pretty_label("GLM-5.2", None) == "GLM 5.2 (Baseten)"
    assert _compute_cost("GLM-5.2", 1_000_000, 1_000_000) == 6.0


def test_unknown_model_requires_metadata():
    with pytest.raises(ValueError, match="No model metadata configured"):
        _compute_cost("model-from-the-future", 100, 200)


def _is_registered(model: str) -> bool:
    """True if MODEL_INFO can resolve display name and pricing for the model."""
    try:
        _model_info(model)
    except ValueError:
        return False
    return True


def test_every_sweep_matrix_model_has_comparison_metadata():
    """A model the sweep can run must be costable, or comparisons raise on its results.

    Model metadata is declared separately from model selection, so a model can
    reach SWEEP_MATRIX without ever gaining a MODEL_INFO entry. Unknown models
    are fatal, so the failure surfaces only once someone compares a scored run.
    """
    # Imported here, not at module scope: lab_core.utils.sweep pulls in
    # lab_core.harness.run, which eagerly imports every adapter and the sandbox.
    from lab_core.utils.sweep import SWEEP_MATRIX

    unregistered = sorted(
        {e["model"] for e in SWEEP_MATRIX if not _is_registered(e["model"])}  # ty: ignore[invalid-argument-type]
    )
    assert not unregistered, (
        f"SWEEP_MATRIX models missing a MODEL_INFO entry: {unregistered}. "
        "Add display name and pricing in lab_core/evaluation/compare.py."
    )


def test_anthropic_capability_models_have_comparison_metadata():
    """A model the Anthropic adapter configures must be costable too.

    TEMPERATURE_MODELS, NON_ADAPTIVE_MODELS and MAX_OUTPUT name the models whose
    request shape differs from the default. A model can be configured there and
    run with --model without ever gaining a MODEL_INFO entry, and the failure
    then surfaces only once someone compares a scored run.
    """
    from lab_core.harness.adapters.anthropic import (
        NON_ADAPTIVE_MODELS,
        TEMPERATURE_MODELS,
        AnthropicAdapter,
    )

    declared = (
        set(TEMPERATURE_MODELS)
        | set(NON_ADAPTIVE_MODELS)
        | set(AnthropicAdapter.MAX_OUTPUT)
    )
    unregistered = sorted(m for m in declared if not _is_registered(m))
    assert not unregistered, (
        f"Anthropic capability entries missing a MODEL_INFO entry: {unregistered}. "
        "Either register the model in lab_core/evaluation/compare.py, or drop it "
        "from the capability lists if it is no longer supported."
    )


def _has_own_entry(model: str) -> bool:
    """True if MODEL_INFO has a key for this exact model, not just a family prefix.

    `_is_registered` is satisfied by a prefix match, so an unregistered variant such
    as gpt-5.4-nano passes it while silently taking gpt-5.4's name and price. These
    lists name exact model IDs, so each one needs its own entry.
    """
    return model in MODEL_INFO


def test_openai_capability_models_have_their_own_metadata():
    """A model the OpenAI adapter configures must be labelled and priced as itself."""
    from lab_core.harness.adapters.openai import TEMPERATURE_MODELS

    missing = sorted(m for m in TEMPERATURE_MODELS if not _has_own_entry(m))
    assert not missing, (
        f"OpenAI capability entries without their own MODEL_INFO entry: {missing}. "
        "Without one, a variant silently inherits its family's name and price."
    )


def test_mistral_reasoning_models_have_their_own_metadata():
    """A model the Mistral adapter configures must be labelled and priced as itself."""
    # The Mistral SDK is an optional extra, but REASONING_MODELS is a plain module
    # constant, so importing it does not need the extra installed.
    from lab_core.harness.adapters.mistral import REASONING_MODELS

    missing = sorted(m for m in REASONING_MODELS if not _has_own_entry(m))
    assert not missing, (
        f"Mistral capability entries without their own MODEL_INFO entry: {missing}. "
        "Without one, a variant silently inherits its family's name and price."
    )


@pytest.mark.parametrize(
    ("profile", "expected_profile"),
    [
        ("custom-dual", "custom-dual"),
        (None, "lab-standard-dual-v1"),
    ],
)
def test_dual_comparison_preserves_profile_with_legacy_fallback(
    tmp_path,
    profile,
    expected_profile,
):
    scores = {
        "run_id": "run",
        "task": "area/task",
        "scored_at": "2026-08-24T12:00:00+00:00",
        "judges": ["claude-opus-4-8", "gpt-5.5"],
        "per_judge": {
            "claude-opus-4-8": {
                "n_passed": 1,
                "n_criteria": 1,
                "criteria_results": [
                    {
                        "id": "C-01",
                        "title": "Criterion 1",
                        "verdict": "pass",
                        "reasoning": "passed",
                    }
                ],
            },
            "gpt-5.5": {
                "n_passed": 0,
                "n_criteria": 1,
                "criteria_results": [
                    {
                        "id": "C-01",
                        "title": "Criterion 1",
                        "verdict": "fail",
                        "reasoning": "failed",
                    }
                ],
            },
        },
        "dual_criterion_pass": 0.5,
        "dual_all_pass_rate": 0.5,
        "all_pass": False,
    }
    if profile is not None:
        scores["judge_profile"] = profile

    scores_path = tmp_path / "scores_dual.json"
    scores_path.write_text(json.dumps(scores))

    comparison = _comparison_scores(scores_path)

    assert comparison["judge_profile"] == expected_profile


def test_compare_keeps_distinct_judge_panels(tmp_path, monkeypatch):
    monkeypatch.setattr("lab_core.evaluation.compare.paths.results_dir", lambda: tmp_path)
    # Standard artifacts can predate the explicit judge_profile field.
    panels = [
        (None, ["a", "b"]),
        ("lab-standard-dual-v1", ["b", "a"]),
        ("custom-dual", ["a", "c"]),
        ("custom-dual", ["c", "a"]),
        ("custom-dual", ["d", "a"]),
    ]
    for index, (profile, judges) in enumerate(panels):
        run_dir = tmp_path / f"run-{index}"
        run_dir.mkdir()
        (run_dir / "config.json").write_text(json.dumps({"model": "gpt-5.5"}))
        scores = {
            "task": "area/task",
            "run_id": run_dir.name,
            "judges": judges,
            "per_judge": {judge: {} for judge in judges},
        }
        if profile:
            scores["judge_profile"] = profile
        (run_dir / "scores_dual.json").write_text(json.dumps(scores))

    rows = collect_runs()
    assert {row["run_id"] for row in rows} == {"run-1", "run-3", "run-4"}
    assert len(_aggregate_across_tasks(rows, ["area/task"])) == 3
    assert next(r for r in rows if r["run_id"] == "run-1")["pretty_label"] == "GPT-5.5 [dual]"


def test_aggregate_reports_macro_pooled_and_dual_all_pass():
    common = {
        "pretty_label": "Test Model [dual]",
        "model": "gpt-5.5",
        "effort": "high",
        "judge_profile": "lab-standard-dual-v1",
        "doc_coverage": 0,
        "doc_total": 0,
        "total_tokens": 0,
        "wall_clock": 0,
        "cost": 0,
    }
    runs = [
        {
            **common,
            "task": "area/task-a",
            "score": 1.0,
            "passed": 2,
            "total_criteria": 2,
            "criterion_pass_fraction": 1.0,
            "all_pass": True,
            "all_pass_score": 1.0,
        },
        {
            **common,
            "task": "area/task-b",
            "score": 0.5,
            "passed": 2,
            "total_criteria": 8,
            "criterion_pass_fraction": 0.25,
            "all_pass": False,
            "all_pass_score": 0.5,
        },
    ]

    [aggregate] = _aggregate_across_tasks(
        runs,
        ["area/task-a", "area/task-b"],
    )

    assert aggregate["criterion_pass_rate_pooled"] == pytest.approx(0.4)
    assert aggregate["criterion_pass_rate_macro"] == pytest.approx(0.625)
    assert aggregate["criterion_pass_rate"] == pytest.approx(0.4)
    assert aggregate["all_pass_count"] == pytest.approx(1.5)
    assert aggregate["all_pass_rate"] == pytest.approx(0.75)
    assert aggregate["all_pass_both_agree_count"] == 1
    assert aggregate["all_pass_both_agree_rate"] == pytest.approx(0.5)

    figure = charts.rubric_vs_allpass_bars([aggregate])
    legend_labels = [
        text.get_text()
        for text in figure.axes[0].get_legend().get_texts()  # ty: ignore[missing-union-attribute]
    ]
    assert legend_labels == [
        "All-pass rate (standard)",
        "All-pass rate (both agree)",
        "Criterion pass (pooled)",
        "Criterion pass (macro)",
    ]
    charts.plt.close(figure)


def test_single_judge_aggregate_and_chart_remain_backward_compatible():
    run = {
        "pretty_label": "GPT-5.5",
        "model": "gpt-5.5",
        "effort": "high",
        "judge_profile": "single",
        "task": "area/task-a",
        "score": 1.0,
        "passed": 2,
        "total_criteria": 2,
        "criterion_pass_fraction": 1.0,
        "all_pass": True,
        "all_pass_score": 1.0,
        "doc_coverage": 0,
        "doc_total": 0,
        "total_tokens": 0,
        "wall_clock": 0,
        "cost": 0,
    }

    [aggregate] = _aggregate_across_tasks([run], ["area/task-a"])

    assert aggregate["all_pass_count"] == 1
    assert type(aggregate["all_pass_count"]) is int
    assert aggregate["criterion_pass_rate"] == 1.0

    figure = charts.rubric_vs_allpass_bars([aggregate])
    legend_labels = [
        text.get_text()
        for text in figure.axes[0].get_legend().get_texts()  # ty: ignore[missing-union-attribute]
    ]
    assert legend_labels == [
        "All-pass rate (share of tasks)",
        "Criterion pass rate (diagnostic)",
    ]
    charts.plt.close(figure)


def test_collect_runs_ignores_same_named_deliverables(tmp_path, monkeypatch):
    monkeypatch.setattr("lab_core.evaluation.compare.paths.results_dir", lambda: tmp_path)
    run = tmp_path / "area" / "task" / "config" / "20260101-120000"
    output = run / "output" / "report"
    output.mkdir(parents=True)
    (run / "config.json").write_text('{"model":"gpt-5.5"}')
    (run / "scores.json").write_text('{"task":"area/task","run_id":"real"}')
    (output / "scores.json").write_text('{"customer_score":42}')
    (output / "config.json").write_text('{"currency":"USD"}')

    assert [row["run_id"] for row in collect_runs()] == ["real"]


def test_leaderboard_ranks_distinct_rates_that_round_to_the_same_value():
    rows = []
    tasks = [f"area/task-{i}" for i in range(203)]
    for label, wins, count in [("lower", 100, 201), ("higher", 101, 203)]:
        for index, task in enumerate(tasks[:count]):
            passed = index < wins
            rows.append({
                "pretty_label": label, "model": "gpt-5.5", "effort": "none",
                "task": task, "score": float(passed), "all_pass": passed,
                "all_pass_score": float(passed), "passed": int(passed),
                "total_criteria": 1, "criterion_pass_fraction": float(passed),
                "total_tokens": 0, "wall_clock": 0, "cost": 0,
                "doc_coverage": 0, "doc_total": 0,
            })

    ranked = _aggregate_across_tasks(rows, tasks)
    assert ranked[0]["pretty_label"] == "higher"
    assert ranked[0]["score"] > ranked[1]["score"]


def test_mixed_comparison_displays_agreement_only_for_dual_rows():
    common = {"model": "gpt-5.5", "all_pass_rate": 1.0, "criterion_pass_rate": 1.0}
    single = dict(common, pretty_label="Single", all_pass_both_agree_rate=1.0)
    dual = dict(
        common, pretty_label="Dual", judge_profile="custom-dual",
        all_pass_both_agree_rate=0.0,
    )
    figure = charts.rubric_vs_allpass_bars([single, dual])
    try:
        axis = figure.axes[0]
        bars = next(
            b for b in axis.containers if b.get_label() == "All-pass rate (both agree)"
        )
        assert [bar.get_height() for bar in bars] == [0.0]
        assert sum(text.get_text() == "0%" for text in axis.texts) == 1
    finally:
        charts.plt.close(figure)


def test_comparison_accumulates_subcent_run_costs(tmp_path, monkeypatch):
    from lab_core.evaluation import compare

    monkeypatch.setattr(compare.paths, "results_dir", lambda: tmp_path)
    tasks = ["finance/task-a", "finance/task-b", "finance/task-c"]
    for task in tasks:
        run_dir = tmp_path / task / "gpt-5.5" / "20260101-120000"
        run_dir.mkdir(parents=True)
        (run_dir / "config.json").write_text(json.dumps({"model": "openai/gpt-5.5"}))
        scores = {
            "task": task,
            "run_id": str(run_dir.relative_to(tmp_path)),
            "criteria_results": [{"id": "c1", "verdict": "pass"}],
            "cost": {"input_tokens": 500, "output_tokens": 60},
        }
        (run_dir / "scores.json").write_text(json.dumps(scores))

    runs = compare.collect_runs()
    [row] = compare._aggregate_across_tasks(runs, tasks)
    assert row["cost"] == pytest.approx(compare._compute_cost("gpt-5.5", 1500, 180))


def test_global_rubric_pareto_uses_criterion_pass_rate(monkeypatch):
    from pathlib import Path
    from lab_core.evaluation import compare

    calls = []

    def fake_pareto(**kwargs):
        calls.append(kwargs)
        return None

    monkeypatch.setattr(compare.charts, "pareto_scatter", fake_pareto)
    monkeypatch.setattr(compare.charts, "task_heatmap", lambda *a, **k: None)
    monkeypatch.setattr(compare.charts, "bump_chart", lambda *a, **k: None)
    monkeypatch.setattr(compare.charts, "radar_plot", lambda *a, **k: None)
    monkeypatch.setattr(compare.charts, "all_pass_distribution", lambda *a, **k: None)
    monkeypatch.setattr(compare.charts, "rubric_vs_allpass_bars", lambda *a, **k: None)
    monkeypatch.setattr(compare.charts.plt, "close", lambda *a, **k: None)

    runs = [
        {
            "pretty_label": "Model A",
            "model": "gpt-5.5",
            "effort": "medium",
            "task": "area/task-1",
            "score": 0.0,
            "all_pass": False,
            "all_pass_score": 0.0,
            "passed": 3,
            "total_criteria": 4,
            "criterion_pass_fraction": 0.75,
            "total_tokens": 100,
            "wall_clock": 10.0,
            "cost": 0.05,
            "doc_coverage": 1,
            "doc_total": 1,
        }
    ]
    monkeypatch.setattr(compare, "collect_runs", lambda *a, **k: runs)
    monkeypatch.setattr(compare, "_write_html", lambda **k: Path("out.html"))
    compare.compare_all(save_images=False)
    rubric_calls = [c for c in calls if "Rubric score vs." in c["title"]]
    assert len(rubric_calls) == 2
    assert all(c["y_field"] == "criterion_pass_rate" for c in rubric_calls)


def test_task_heatmap_distinguishes_unscored_from_zero():
    """Issue #260: missing/unscored tasks render as em-dash with coverage, never 0.00."""
    from lab_core.evaluation import charts

    figure = charts.task_heatmap(
        model_scores={
            "partial": {"a": 0.9},
            "both": {"a": 0.6, "b": 0.6},
            "zero": {"a": 0.4, "b": 0.0},
        },
        task_labels=["a", "b"],
    )
    try:
        ax = figure.axes[0]
        cell_texts = [t.get_text() for t in ax.texts]
        assert "—" in cell_texts
        assert cell_texts.count("0.00") == 1  # only zero/b, not partial/b
        ylabels = [t.get_text() for t in ax.get_yticklabels()]
        assert ylabels[0] == "partial (1/2)"
        assert "both" in ylabels and "zero" in ylabels
    finally:
        charts.plt.close(figure)


def test_compare_verified_filters_to_manifest_and_writes_dashboard(tmp_path, monkeypatch):
    from lab_core.evaluation import compare

    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    (tasks_dir / "verified-v1.json").write_text(
        json.dumps({"tasks": [{"id": "tax/draft-tax-court-petition"}, {"id": "lab2-samples/litigation-sample"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(compare.paths, "tasks_dir", lambda: tasks_dir)
    monkeypatch.setattr(compare.paths, "results_dir", lambda: tmp_path / "results")

    captured: dict = {}
    monkeypatch.setattr(compare.charts, "leaderboard_table", lambda *, runs, title: captured.setdefault("leaderboard", (runs, title)))
    monkeypatch.setattr(compare.charts, "task_heatmap", lambda **k: captured.setdefault("heatmap", k))
    monkeypatch.setattr(compare.charts, "bump_chart", lambda **k: None)
    monkeypatch.setattr(compare.charts, "radar_plot", lambda **k: None)
    monkeypatch.setattr(compare.charts, "all_pass_distribution", lambda **k: None)
    monkeypatch.setattr(compare.charts, "rubric_vs_allpass_bars", lambda **k: None)
    monkeypatch.setattr(compare.charts, "pareto_scatter", lambda **k: None)
    monkeypatch.setattr(compare.charts.plt, "close", lambda *a, **k: None)
    monkeypatch.setattr(
        compare,
        "_write_html",
        lambda *, figs, out_dir, title: (
            captured.setdefault("html", (out_dir, title)),
            (out_dir / "comparison.html").write_text(title, encoding="utf-8"),
            out_dir / "comparison.html",
        )[-1],
    )

    def _run(task_id: str) -> dict:
        return {
            "pretty_label": "Model A",
            "model": "gpt-5.5",
            "effort": "medium",
            "task": task_id,
            "score": 1.0,
            "all_pass": True,
            "all_pass_score": 1.0,
            "passed": 4,
            "total_criteria": 4,
            "criterion_pass_fraction": 1.0,
            "total_tokens": 100,
            "wall_clock": 10.0,
            "cost": 0.05,
            "doc_coverage": 1,
            "doc_total": 1,
        }

    monkeypatch.setattr(
        compare,
        "collect_runs",
        lambda *a, **k: [_run("tax/draft-tax-court-petition"), _run("unaudited/excluded-task")],
    )

    out_dir = compare.compare_verified(save_images=False)
    assert out_dir == tmp_path / "results" / "comparisons" / "_verified"
    assert out_dir is not None
    assert (out_dir / "comparison.html").is_file()
    assert captured["html"][1] == "Verified Subset Comparison (verified-v1)"
    assert list(captured["leaderboard"][0][0]["task_scores"].keys()) == ["tax/draft-tax-court-petition"]
    assert "heatmap" not in captured  # only 1 verified task present


def test_compare_verified_returns_none_when_no_matching_runs(tmp_path, monkeypatch, capsys):
    from lab_core.evaluation import compare

    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    (tasks_dir / "verified-v1.json").write_text(
        json.dumps({"tasks": [{"id": "tax/draft-tax-court-petition"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(compare.paths, "tasks_dir", lambda: tasks_dir)
    monkeypatch.setattr(compare, "collect_runs", lambda *a, **k: [{"task": "unaudited/other"}])

    assert compare.compare_verified() is None
    assert "No scored runs found for verified-v1" in capsys.readouterr().out


def _write_custom_run(root: Path, task: str, model: str) -> None:
    run_dir = root / task / "custom" / "20260101-120000"
    run_dir.mkdir(parents=True)
    (run_dir / "config.json").write_text(json.dumps({"model": model}))
    (run_dir / "scores.json").write_text(json.dumps({
        "task": task,
        "run_id": str(run_dir.relative_to(root)),
        "criteria_results": [{"id": "c1", "verdict": "pass"}],
        "cost": {"input_tokens": 2_000_000, "output_tokens": 1_000_000},
    }))


def test_unknown_custom_model_is_rejected_unless_allowed(tmp_path, monkeypatch):
    from lab_core.evaluation import compare

    monkeypatch.delenv("LAB_MODEL_PRICING", raising=False)
    monkeypatch.delenv("LAB_ALLOW_UNKNOWN_MODELS", raising=False)
    monkeypatch.setattr(compare.paths, "results_dir", lambda: tmp_path)
    _write_custom_run(tmp_path, "area/task", "chat-completions/Qwen/Qwen3-32B")

    with pytest.raises(ValueError, match="No model metadata configured"):
        compare.collect_runs()

    [row] = compare.collect_runs(allow_unknown_models=True)
    assert row["pretty_label"] == "Qwen3-32B"
    assert row["cost"] == 0.0 and row["cost_known"] is False
    [agg] = compare._aggregate_across_tasks([row], ["area/task"])
    assert agg["cost_known"] is False


def test_lab_model_pricing_env_prices_custom_models(tmp_path, monkeypatch):
    from lab_core.evaluation import compare

    monkeypatch.setenv("LAB_MODEL_PRICING", json.dumps({"Qwen3-32B": ["Qwen3 32B (local)", 0.5, 1.5]}))
    monkeypatch.setattr(compare.paths, "results_dir", lambda: tmp_path)
    _write_custom_run(tmp_path, "area/task", "chat-completions/Qwen/Qwen3-32B")

    [row] = compare.collect_runs()
    assert row["pretty_label"] == "Qwen3 32B (local)"
    assert row["cost"] == pytest.approx(2 * 0.5 + 1 * 1.5)
    assert row["cost_known"] is True


def test_invalid_lab_model_pricing_raises(monkeypatch):
    from lab_core.evaluation import compare

    monkeypatch.setenv("LAB_MODEL_PRICING", "{not json")
    with pytest.raises(ValueError, match="LAB_MODEL_PRICING"):
        compare._model_info("anything")


def test_near_pass_and_deliverable_match_rates_single_and_dual(tmp_path, monkeypatch):
    from lab_core.evaluation import compare, report

    monkeypatch.setattr(compare.paths, "results_dir", lambda: tmp_path)

    # Single-judge model across 3 tasks: 0 misses, 1 miss, 2 misses.
    single_specs = [
        (
            "area/t1",
            ["pass", "pass", "pass"],
            {"a.docx": {"file": "a.docx", "method": "exact"}},
        ),
        (
            "area/t2",
            ["pass", "pass", "fail"],
            {"b.docx": {"file": "b_draft.docx", "method": "fuzzy"}},
        ),
        (
            "area/t3",
            ["pass", "fail", "fail"],
            {
                "c.docx": {"file": "c.docx", "method": "exact"},
                "d.xlsx": {"file": None, "method": "missing"},
            },
        ),
    ]
    for task, verdicts, deliv in single_specs:
        run_dir = tmp_path / task / "single" / "20260101-120000"
        run_dir.mkdir(parents=True)
        (run_dir / "config.json").write_text(json.dumps({"model": "gpt-5.5"}))
        (run_dir / "scores.json").write_text(
            json.dumps({
                "task": task,
                "run_id": str(run_dir.relative_to(tmp_path)),
                "criteria_results": [
                    {"id": f"C-{i:03d}", "title": f"C{i}", "verdict": v, "reasoning": v}
                    for i, v in enumerate(verdicts, 1)
                ],
                "deliverable_matches": deliv,
                "cost": {"input_tokens": 100, "output_tokens": 20},
            })
        )

    # Dual-judge run: judge A misses 1, judge B misses 2 -> near_pass_1=0.5, near_pass_2=1.0.
    dual_dir = tmp_path / "area/t1" / "dual" / "20260101-130000"
    dual_dir.mkdir(parents=True)
    (dual_dir / "config.json").write_text(json.dumps({"model": "claude-sonnet-4-6"}))
    dual_deliv = {
        "a.docx": {"file": "a.docx", "method": "exact"},
        "b.xlsx": {"file": "out.xlsx", "method": "only_file_with_extension"},
    }
    (dual_dir / "scores_dual.json").write_text(
        json.dumps({
            "task": "area/t1",
            "run_id": str(dual_dir.relative_to(tmp_path)),
            "judges": ["claude-sonnet-4-6", "gpt-5.5"],
            "per_judge": {
                "claude-sonnet-4-6": {
                    "n_passed": 2,
                    "n_criteria": 3,
                    "deliverable_matches": dual_deliv,
                    "criteria_results": [
                        {"id": "C-001", "title": "C1", "verdict": "pass", "reasoning": "ok"},
                        {"id": "C-002", "title": "C2", "verdict": "pass", "reasoning": "ok"},
                        {"id": "C-003", "title": "C3", "verdict": "fail", "reasoning": "miss"},
                    ],
                },
                "gpt-5.5": {
                    "n_passed": 1,
                    "n_criteria": 3,
                    "deliverable_matches": dual_deliv,
                    "criteria_results": [
                        {"id": "C-001", "title": "C1", "verdict": "pass", "reasoning": "ok"},
                        {"id": "C-002", "title": "C2", "verdict": "fail", "reasoning": "miss"},
                        {"id": "C-003", "title": "C3", "verdict": "fail", "reasoning": "miss"},
                    ],
                },
            },
            "dual_criterion_pass": 0.5,
            "dual_all_pass_rate": 0.0,
            "all_pass": False,
        })
    )

    runs = compare.collect_runs()
    agg = {row["pretty_label"]: row for row in compare._aggregate_across_tasks(runs, ["area/t1", "area/t2", "area/t3"])}

    single = agg["GPT-5.5"]
    assert single["all_pass_count"] == 1
    assert single["near_pass_1_count"] == 2
    assert single["near_pass_1_rate"] == pytest.approx(2 / 3)
    assert single["near_pass_2_count"] == 3
    assert single["near_pass_2_rate"] == pytest.approx(1.0)
    assert single["deliverable_match_counts"] == {"exact": 2, "fallback": 1, "missing": 1, "total": 4}
    assert single["deliverable_exact_rate"] == pytest.approx(0.5)
    assert single["deliverable_fallback_rate"] == pytest.approx(0.25)

    dual = agg["Sonnet 4.6 [dual]"]
    assert dual["near_pass_1_count"] == pytest.approx(0.5)
    assert dual["near_pass_1_rate"] == pytest.approx(0.5)
    assert dual["near_pass_2_count"] == pytest.approx(1.0)
    assert dual["near_pass_2_rate"] == pytest.approx(1.0)
    assert dual["deliverable_match_counts"] == {"exact": 1, "fallback": 1, "missing": 0, "total": 2}
    assert dual["deliverable_exact_rate"] == pytest.approx(0.5)
    assert dual["deliverable_fallback_rate"] == pytest.approx(0.5)

    # Leaderboard table renders macro/micro labels, near-pass columns, and deliverable exact/fuzzy share.
    fig = charts.leaderboard_table(list(agg.values()), title="Leaderboard (macro criterion score)")
    try:
        table = fig.axes[0].tables[0]
        headers = [table[0, col].get_text().get_text() for col in range(len(table.get_celld()) // (len(agg) + 1))]
        assert "Score (macro)" in headers
        assert "All-pass (macro)" in headers
        assert "≤1 Miss" in headers
        assert "≤2 Miss" in headers
        assert "Passed (micro)" in headers
        assert "Deliv. Exact/Fuzzy" in headers
        all_cells = [cell.get_text().get_text() for cell in table.get_celld().values()]
        assert "50% / 25%" in all_cells
        assert "50% / 50%" in all_cells
    finally:
        charts.plt.close(fig)

    # Per-run HTML report includes deliverable matching summary for dual-judge runs too.
    monkeypatch.setattr(report.paths, "results_dir", lambda: tmp_path)
    report_path = report.generate_report(str(dual_dir.relative_to(tmp_path)))
    html = report_path.read_text(encoding="utf-8")
    assert "Deliverable Matching" in html
    assert "Exact: 1/2 (50%)" in html
    assert "Fallback/fuzzy: 1/2 (50%)" in html
    assert "only_file_with_extension" in html


def test_macro_micro_axis_labels_on_global_charts(monkeypatch):
    from lab_core.evaluation import compare

    pareto_calls: list[dict] = []
    monkeypatch.setattr(compare.charts, "pareto_scatter", lambda **k: pareto_calls.append(k))
    monkeypatch.setattr(compare.charts, "leaderboard_table", lambda **k: None)
    monkeypatch.setattr(compare.charts, "task_heatmap", lambda **k: None)
    monkeypatch.setattr(compare.charts, "bump_chart", lambda **k: None)
    monkeypatch.setattr(compare.charts, "radar_plot", lambda **k: None)
    monkeypatch.setattr(compare.charts, "all_pass_distribution", lambda **k: None)
    monkeypatch.setattr(compare.charts, "rubric_vs_allpass_bars", lambda **k: None)
    monkeypatch.setattr(compare.charts.plt, "close", lambda *a, **k: None)
    monkeypatch.setattr(compare, "_write_html", lambda **k: Path("out.html"))
    monkeypatch.setattr(
        compare,
        "collect_runs",
        lambda *a, **k: [
            {
                "pretty_label": "Model A",
                "model": "gpt-5.5",
                "effort": "medium",
                "task": "area/task-1",
                "score": 1.0,
                "all_pass": True,
                "all_pass_score": 1.0,
                "passed": 4,
                "total_criteria": 4,
                "criterion_pass_fraction": 1.0,
                "total_tokens": 100,
                "wall_clock": 10.0,
                "cost": 0.05,
                "doc_coverage": 1,
                "doc_total": 1,
            }
        ],
    )

    compare.compare_all(save_images=False)
    headline_calls = [c for c in pareto_calls if c.get("y_field") == "score"]
    micro_calls = [c for c in pareto_calls if c.get("y_field") == "criterion_pass_rate"]
    macro_calls = [c for c in pareto_calls if c.get("y_field") == "all_pass_rate"]
    assert headline_calls and all("macro" in c["y_label"] for c in headline_calls)
    assert micro_calls and all("micro" in c["y_label"] for c in micro_calls)
    assert macro_calls and all("macro" in c["y_label"] for c in macro_calls)

    monkeypatch.undo()
    bar_fig = charts.rubric_vs_allpass_bars([
        {
            "pretty_label": "Model A",
            "model": "gpt-5.5",
            "all_pass_rate": 1.0,
            "criterion_pass_rate": 1.0,
        }
    ])
    try:
        ylabel = bar_fig.axes[0].get_ylabel()
        assert "macro" in ylabel and "micro" in ylabel
    finally:
        charts.plt.close(bar_fig)


def test_leaderboard_ranks_by_continuous_macro_criterion_score_over_binary_all_pass(tmp_path, monkeypatch):
    """Consistent 59/60 + 58/60 (97.5% macro) outranks brittle 60/60 + 12/60 (60.0% macro, 50% all-pass)."""
    from lab_core.evaluation import compare

    monkeypatch.setattr(compare.paths, "results_dir", lambda: tmp_path)
    specs = [
        ("claude-opus-4-7", "area/t1", 59, 60),
        ("claude-opus-4-7", "area/t2", 58, 60),
        ("gpt-5.5", "area/t1", 60, 60),
        ("gpt-5.5", "area/t2", 12, 60),
    ]
    for model, task, passed, total in specs:
        run_dir = tmp_path / task / model / "20260101-120000"
        run_dir.mkdir(parents=True)
        (run_dir / "config.json").write_text(json.dumps({"model": model}))
        verdicts = ["pass"] * passed + ["fail"] * (total - passed)
        (run_dir / "scores.json").write_text(
            json.dumps({
                "task": task,
                "run_id": str(run_dir.relative_to(tmp_path)),
                "criteria_results": [
                    {"id": f"C-{i:03d}", "title": f"C{i}", "verdict": v, "reasoning": v}
                    for i, v in enumerate(verdicts, 1)
                ],
                "cost": {"input_tokens": 1000, "output_tokens": 200},
            })
        )

    runs = compare.collect_runs()
    ranked = compare._aggregate_across_tasks(runs, ["area/t1", "area/t2"])

    assert [r["pretty_label"] for r in ranked] == ["Opus 4.7", "GPT-5.5"]
    assert ranked[0]["score"] == pytest.approx(0.975)
    assert ranked[0]["all_pass_rate"] == pytest.approx(0.0)
    assert ranked[0]["near_pass_1_rate"] == pytest.approx(0.5)
    assert ranked[0]["near_pass_2_rate"] == pytest.approx(1.0)
    assert ranked[1]["score"] == pytest.approx(0.6)
    assert ranked[1]["all_pass_rate"] == pytest.approx(0.5)
