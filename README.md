# research-board

A local-first research backlog: markdown ideas in, a scored kanban out. Each
idea carries a `source` identifier, so one board tracks every paper and project
together and filters by where the idea came from. The rule is 3-4 live ideas per
source; everything else is killed or archived with a reason.

This repo is the tool **and an empty skeleton**. Personal content is
git-ignored, so a clone gives you a clean board to fill with your own work;
only `board.py`, the templates, and the docs are versioned here. That makes a
clone immediately usable and safe to publish.

## What is here

```
ideas/_template.md     idea skeleton (tracked); real ideas/*.md are git-ignored
sources/_template.md   source skeleton; real sources/*.md + sources/<slug>/ are git-ignored
archive/               dropped ideas (git-ignored)
board.md               board title and policy (tracked)
board.py               parser + scorer + static board + local server
pyproject.toml         pip/uv packaging; console command `research-board`
BOARD.md               generated reading view (git-ignored)
board.html, index.html generated visual board (git-ignored)
.github/workflows/     rebuild + deploy to GitHub Pages on push
```

No third-party dependencies. Python 3.9+.

## Quick start (clone and go)

```bash
git clone <repo> my-backlog && cd my-backlog
research-board new-source my-paper --title "Paper title"
research-board new-idea my-idea --source my-paper --title "One-line claim"
# edit ideas/my-idea.md, then:
research-board build
research-board serve            # http://127.0.0.1:8765
```

Install the CLI once per machine with `uv tool install git+https://github.com/<you>/<repo>.git`
(or `pipx install ...`); otherwise run `python3 board.py ...` in place. Edit
`ideas/*.md` and rebuild — `BOARD.md`, `board.html`, `index.html` are generated.
`index.html` opens read-only; in `serve` mode you can drag cards between
columns, which rewrites the `status:` line.

### Why personal content is ignored

`ideas/*.md`, `sources/*.md`, `archive/`, and the generated board are
git-ignored, so this repo stays a clean, publishable tool and a clone never
leaks your notes: your board lives only on disk. If you want to version or host
your own board, either fork this repo and drop those `.gitignore` lines, or keep
the board in its own repo and install the CLI there
(`uv tool install git+https://github.com/<you>/<repo>.git`).

## Adding a source and an idea

A source can be a paper, blog post, feature launch, docs page, repo, talk, or
dataset. Give it a `kind` and, where relevant, a canonical `url`; local
artifacts go in `sources/<slug>/`.

```bash
# a paper
research-board new-source causal-memory \
  --kind paper --title "Causal memory for agents" --short "Causal memory" --arxiv "2601.00000"

# a blog post or feature launch, with local copies
research-board new-source code-mode \
  --kind feature --title "Code Mode: agents that write code instead of calling tools" \
  --short "Code Mode" --url "https://example.com/code-mode" \
  --file ~/Downloads/cloudflare-code-mode.pdf

research-board new-idea mem-write-policy \
  --source causal-memory \
  --title "Does write-time selection beat read-time retrieval?"
```

`--file` copies each file into `sources/<slug>/` and records `local_dir`. Edit
`ideas/mem-write-policy.md`, then `research-board build`. The idea is not on the
board until it has a `source` that exists in `sources/`.

## Multi-agent workflow

One board, many agents, many directories. The tool finds the board from, in
order: `--root`, `$RESEARCH_BOARD_ROOT`, the nearest `.research-board` pointer
in the current dir or a parent, the global config written by
`research-board use`, the current folder, or the script's folder.

Register the board once (needed only for agents started in arbitrary empty
directories):

```bash
research-board use /home/dell/anukriti_p/research-backlog
research-board where
```

Then any agent, started anywhere with no env var and no flags, can fetch one
idea and start:

```bash
research-board fetch ctx-calibration --git    # -> ./ctx-calibration/
# or populate the current directory itself:
research-board fetch ctx-calibration --to .
```

The fetched folder holds `IDEA.md` (the spec), `AGENTS.md` (its status
contract), and `.research-board` (the pointer back). From inside it the pointer
is enough — no config, no env, no flags:

```bash
cd ctx-calibration
research-board status active
research-board status done
```

### Framing ideas from a folder

When you have a folder of papers, blogs, or feature docs and want new ideas
instead of starting an existing one:

```bash
research-board prompt-source /path/to/folder
```

That prints a handoff telling the agent to read `prompts/frame-source.md`,
ingest the folder as one or more sources, keep at most 3-4 ideas per source,
fill the three decision fields, and rebuild the board. Paste it into any agent,
from any directory.

`status` reads the idea id and board path from `.research-board`, edits
`ideas/<id>.md`, and rebuilds. From anywhere else, use
`research-board move <id> <status>`.

To print a ready-to-paste handoff instead of typing one:

```bash
research-board prompt ctx-calibration
```

The full loop is:

1. Paper in: drop the PDF in `sources/`, add `sources/<slug>.md`
   (`new-source`), and have a research agent turn it into 3-4 ideas in
   `ideas/` (`new-idea`). The board updates on `build`.
2. Pick one idea and fetch it into a fresh directory/repo (`fetch`, above).
3. Start the experiment agent there. It reads `AGENTS.md`, does the work, and
   calls `research-board status active` / `research-board status done`.
4. Off-machine: push the board repo, then have the experiment agent clone it,
   edit only the `status:` line, and push or open a PR. CI rebuilds the board.

To scaffold a repo explicitly pointed at a hosted board:

```bash
research-board export ctx-calibration --to ../ctx-calibration-experiments --git \
  --remote git@github.com:<you>/research-backlog.git
```

Agents working directly on the board should read `AGENTS.md` at the root. Keep
generated files (`BOARD.md`, `board.html`, `index.html`) out of hand edits.

## The 3-4 rule

Each source gets at most 3-4 live ideas. This is deliberate: ten candidates per paper is a reading list, not a plan. Generate broadly if you want, then keep the best few and move the rest to `archive/` with a one-line reason.

When several ideas share infrastructure, order them by prerequisite, not by
score. A small P0 testbed often comes before the experiments that depend on it;
set `priority` accordingly and record the link in `depends_on`. A cheap P0 that
tests the weakest assumption is worth more than a large P2 that assumes it away.

## Data model

Idea frontmatter:

| field | meaning |
|---|---|
| `id` | stable key, e.g. `ctx-calibration` |
| `title` | one line |
| `source` | id of a file in `sources/`, e.g. `nvidia-context-2611.34147` |
| `status` | `backlog`, `active`, `killed-feasibility`, `killed-impact`, `done` |
| `priority` | manual rank within backlog (1 = next) |
| `impact` | `high`, `medium`, `low` |
| `feasibility` | `high`, `medium`, `low` |
| `assumption_risk` | `low`, `medium`, `high` — how likely the hypothesis is wrong or the design is confounded |
| `experiments` | condition-cells before seeds |
| `hours` | total solo hours, including analysis and writing |
| `data_status` | `available`, `partial`, `create` |
| `data` | exact datasets and what is missing |
| `compute` | hardware or dollar estimate |
| `min_viable_evidence` | smallest result that would justify continuing |
| `resource_requirement` | dataset, GPU, API/model, token budget, cost |
| `kill_criterion` | pre-registered condition that would kill the idea |
| `depends_on` | ids that must land first |
| `kill_reason` | required when killed |
| `one_liner` | the claim in one sentence |

Source frontmatter:

| field | meaning |
|---|---|
| `id` | slug used by `source:` in ideas |
| `title` | full title |
| `short` | label on cards and in filters |
| `kind` | `paper`, `blog`, `feature`, `docs`, `repo`, `talk`, `dataset`, `other` |
| `url` | canonical link (blog/feature/docs/repo); optional for papers |
| `author` | person or org |
| `date` | publication or launch date |
| `local_dir` | folder of local artifacts, e.g. `sources/code-mode` |
| `arxiv` | optional arXiv id |
| `pdf_url` | optional canonical PDF |
| `status` | free text (`active`, `paused`, `done`) |

## Status rules

- **Backlog** — plausible, not started; ordered by `priority`.
- **Active** — at most two at a time. The board is a focus tool.
- **Killed / feasibility** — good idea, wrong resources. Keep the file.
- **Killed / low impact** — feasible but crowded, covered, or not a new claim.
- **Done** — shipped or written up.

Score is a sorting aid, not a verdict:

```
impact x feasibility x confidence / effort
confidence = 1.00 (low risk), 0.85 (medium), 0.65 (high)
effort     = 1 / (1 + hours / 60)
```

Manual `priority` wins for backlog; the score breaks ties and exposes bad estimates. If a high-score idea keeps losing to a lower-score one, either the estimate is wrong or the priority is dishonest — that mismatch is the useful signal.

## Budget and ordering

Estimates are initial-investigation budgets, not publication commitments. Keep
the whole backlog under roughly 90 h and 20 experiment cells until the weakest
assumption has been tested; per idea, 12-30 h is a first pass. `priority`
encodes execution order, so prerequisites (P0) come first even when a later
experiment scores higher; `depends_on` records that prerequisite explicitly.
Each idea's `min_viable_evidence` is the continue-or-stop gate, and
`kill_criterion` is pre-registered so sunk cost cannot rewrite it.

## Sharing and packaging

Three levels:

1. Reader: send `index.html` or host it. No install, no Python.
2. Collaborator: send the folder. `board.py` is stdlib-only.
3. Reuse across projects: install the CLI.

From this repo:

```bash
uv tool install .
research-board --version
```

On another machine:

```bash
uv tool install git+https://github.com/<you>/research-backlog.git
# or: pipx install git+https://github.com/<you>/research-backlog.git
```

Then scaffold a clean backlog anywhere:

```bash
mkdir my-backlog && cd my-backlog
research-board init --title "My research backlog"
research-board new-source my-paper --title "Paper title"
research-board new-idea my-idea --source my-paper --title "One-line claim"
research-board build
```

The wheel contains only `board.py` and metadata. Ideas, sources, PDFs, and generated HTML are not packaged. To publish, `uv build` then `uv publish` to TestPyPI first; pick a unique distribution name.

## Hosting

The board is a static page. For GitHub Pages:

1. Push this directory to a GitHub repo.
2. `Settings -> Pages -> Build and deployment -> Source: GitHub Actions`.
3. Push to `main`; `.github/workflows/board.yml` rebuilds and deploys.

Local alternative: `python3 board.py serve`. For a quick read-only share, `python3 -m http.server` and open `board.html`.

## Local artifacts

Artifacts live in `sources/<slug>/` (PDFs, saved HTML, screenshots, notes) and
are git-ignored. The metadata file carries `kind`, `url`, `arxiv`, and
`pdf_url`, so the board stays reproducible without binaries. `new-source --file`
copies a file in and records `local_dir`.

If you need artifacts versioned (private corpus, no stable URL), use Git LFS and
remove the `sources/*` ignore rule. Do not commit binaries directly to a code
repo.

## Why files, not Trello/Notion/GitHub Projects

- Diffs are reviewable: a status change is a one-line commit.
- The hypothesis prose and its metadata live together, so the board cannot drift from the argument.
- No account, no vendor, no sync conflict; works offline.
- Scoring, validation, and the HTML view are ~600 lines you own.

A hosted tracker is the zero-code alternative when comments and a hosted drag UI matter more than auditable history. Do not split the prose and the metadata across systems.

## Caveats on the estimates

Dollar figures assume open-weight models served through a cheap API. Frontier API prices are 5-20x higher and are not assumed anywhere. GPU-hours assume one 24-48 GB card. `experiments` counts condition-cells, not seeds; multiply by 3-5 for actual runs.
