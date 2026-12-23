"""Validation tests for the curated tasks/verified-v1.json manifest."""

import json
from pathlib import Path

BENCH_ROOT = Path(__file__).resolve().parent.parent
TASKS_DIR = BENCH_ROOT / "tasks"
MANIFEST_PATH = TASKS_DIR / "verified-v1.json"


def _load_manifest() -> dict:
    assert MANIFEST_PATH.is_file(), f"Missing manifest at {MANIFEST_PATH}"
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def test_verified_manifest_structure_and_sorting():
    manifest = _load_manifest()
    for key in ("manifest_version", "subset_id", "updated_at", "description", "tasks"):
        assert key in manifest, f"Missing top-level key {key!r}"
    assert manifest["subset_id"] == "verified-v1"
    entries = manifest["tasks"]
    assert isinstance(entries, list) and len(entries) >= 20
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids)), "Duplicate task IDs in verified-v1.json"
    assert ids == sorted(ids), "verified-v1.json tasks must be sorted by id"


def test_verified_manifest_matches_disk_tasks_and_counts():
    manifest = _load_manifest()
    for entry in manifest["tasks"]:
        tid = entry["id"]
        tdir = TASKS_DIR / tid
        cfg_path = tdir / "task.json"
        assert cfg_path.is_file(), f"Verified task missing task.json: {tid}"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        docs_dir = (tdir / cfg["docs_dir"]).resolve() if cfg.get("docs_dir") else (tdir / "documents")
        assert docs_dir.is_dir(), f"Verified task missing docs dir: {tid} ({docs_dir})"
        doc_count = sum(1 for f in docs_dir.rglob("*") if f.is_file())
        assert entry["criteria_count"] == len(cfg["criteria"]), (
            f"{tid}: criteria_count mismatch ({entry['criteria_count']} != {len(cfg['criteria'])})"
        )
        assert entry["document_count"] == doc_count, (
            f"{tid}: document_count mismatch ({entry['document_count']} != {doc_count})"
        )
        assert entry["origin"] in {"lab-1.0-audited", "lab-2.0-sample"}
        assert entry["verification_notes"].strip()


def test_verified_manifest_includes_lab2_samples_and_excludes_warn_issue_255():
    ids = {e["id"] for e in _load_manifest()["tasks"]}
    assert "lab2-samples/litigation-sample" in ids
    assert "lab2-samples/transactional-sample" in ids
    # Issue #255 is irreconcilable in git history and must remain excluded.
    assert "employment-labor/identify-issues-in-warn-act-notice" not in ids
    # Manifest remains a strict curated subset, not the full ~2,012-task corpus.
    total_tasks = sum(1 for p in TASKS_DIR.rglob("task.json") if len(p.relative_to(TASKS_DIR).parts) >= 2)
    assert len(ids) < total_tasks / 5
