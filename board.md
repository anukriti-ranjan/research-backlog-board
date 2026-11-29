---
title: "Research backlog"
created: 2026-11-28
---

# Research backlog

One board for every research idea. Each idea names its `source`; `sources/` holds
one metadata file per source (paper, blog post, feature launch, docs, repo,
talk, or dataset).

Policy:

- Keep 3-4 live ideas per source. Everything else is killed or archived with a
  reason, not deleted.
- Every live idea must carry `min_viable_evidence`, `resource_requirement`, and
  `kill_criterion`.
- Estimates are initial-investigation budgets, not publication commitments.
  Target at most ~90 h and ~20 experiment cells until the weakest assumption is
  tested.
- Order by prerequisites, not by score alone: infrastructure first (P0), then
  dependent experiments. `priority` encodes execution order; `depends_on`
  encodes prerequisites.
- Pre-register the kill criterion. When it is met, move the idea to `killed-*`
  with a `kill_reason`; do not rationalize sunk cost.
- Prefer the smallest experiment that can confirm or falsify the hypothesis
  before scaling.
- Generated files (`BOARD.md`, `board.html`, `index.html`) are built from
  `ideas/`; never hand-edit them.
