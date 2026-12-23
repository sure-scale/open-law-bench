"""Loaders for the curated task manifests under tasks/.

- `verified-v1.json`: tasks audited against primary matter files and legal authority.
- `quarantined-v1.json`: tasks whose documents and rubric are irreconcilable.

A missing manifest loads as empty, so checkouts or test roots without one keep working.
"""

from __future__ import annotations

import json

from lab_core import paths

VERIFIED_MANIFEST = "verified-v1.json"
QUARANTINED_MANIFEST = "quarantined-v1.json"


def _load_entries(filename: str) -> list[dict]:
    manifest_path = paths.tasks_dir() / filename
    if not manifest_path.is_file():
        return []
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return list(manifest.get("tasks", []))


def verified_task_ids() -> list[str]:
    """Task IDs in tasks/verified-v1.json, in manifest order."""
    return [entry["id"] for entry in _load_entries(VERIFIED_MANIFEST)]


def quarantined_tasks() -> dict[str, dict]:
    """Map each quarantined task ID to its manifest entry (issue, reason, evidence)."""
    return {entry["id"]: entry for entry in _load_entries(QUARANTINED_MANIFEST)}
