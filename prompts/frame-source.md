# Frame hypotheses from a folder of sources

Use this when a folder contains papers, blog posts, docs, or launch notes and
you want the board to turn it into a small set of testable ideas.

## 0. Find the board

Run `research-board where` and `cd` to the printed root. If the CLI is missing,
install it (`uv tool install .`) or set `RESEARCH_BOARD_ROOT` to the board path.

Read, in order:

1. `AGENTS.md` — the contract. It wins over this file.
2. `board.md` — board policy.
3. `sources/_template.md` and `ideas/_template.md` — schemas.

## 1. Ingest the folder

One topic (several docs on the same idea): one source. Move or copy the folder
to `sources/<slug>/`, then scaffold the metadata:

```bash
research-board new-source <slug> --kind <paper|blog|feature|docs|repo|talk|dataset|other> \
  --title "..." --short "..." --url "..." --author "..." --date "..."
```

Unrelated documents: one source per document, each with its own
`sources/<slug>.md` and `sources/<slug>/` folder.

Rules:

- Set `url` only when you can verify it from the document; never invent a link.
- Leave `arxiv`/`pdf_url` blank when they do not apply.
- List every local document under `## Documents` in the source file.
- `sources/<slug>/` is git-ignored; it is for local artifacts only.
- If the folder is ambiguous (mixed topics, duplicates), ask before creating
  more than one source.

## 2. Frame the ideas

Read every document. Extract the claim, method, evidence, and open gaps. For each
source, keep at most 3-4 live ideas.

An idea is eligible only if it is:

- High impact: a new, falsifiable claim, not a reading-list item.
- Feasible: testable in roughly 12-30 h with available data and compute.
- Decisive: the first experiment can change your mind.

Every idea needs the full frontmatter from `ideas/_template.md`, including:

- `min_viable_evidence` — the smallest result that justifies continuing.
- `resource_requirement` — dataset, GPU, API/model, token budget, monetary cost.
- `kill_criterion` — a pre-registered stop condition.
- `depends_on` — prerequisites, ordered first.
- `hours` <= 30 for a first pass; split or cut anything larger.

Rank by `impact x feasibility x confidence / effort`, but let prerequisites
override the score: a P0 testbed runs before the ideas that depend on it.

Kill the rest now with a one-line reason. Do not create wish-list cards.

## 3. Finish

```bash
research-board build
```

Show the resulting table and the 3-4 new cards. Do not hand-edit `BOARD.md`,
`board.html`, `index.html`, or `board.md`.
