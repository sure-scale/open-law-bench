# LAB 2.0 Sample Tasks Attribution

The two sample tasks in this directory (`litigation-sample` and
`transactional-sample`) are adapted from Harvey AI's public
[`harveyai/legalagentbenchmark-2.0`](https://huggingface.co/datasets/harveyai/legalagentbenchmark-2.0)
Hugging Face dataset under the **MIT License**.

- **Copyright:** Copyright (c) 2026 Harvey AI
- **Upstream Dataset:** `harveyai/legalagentbenchmark-2.0` (released December 2026, ungated, `license: mit`)
- **Adaptations:** Converted `data/train.jsonl` rows into `lab-core` `task.json`
  format (`work_type`, `tags`, `source`, `deliverables` dict, and numbered
  `C-001`..`C-NNN` criterion IDs). All matter files under `documents/` are
  copied unmodified from the upstream dataset.

Note: These are the **2 public sample tasks** released by Harvey AI. The
remaining 98 LAB 2.0 tasks, lawyer-calibrated Generative Reward Models (GRMs),
and the Parallel Lookback snapshotted web-search tool are not publicly released.
