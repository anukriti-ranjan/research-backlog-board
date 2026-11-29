# Sources

Two things live here.

1. `<slug>.md` — one metadata file per source. A source can be a paper, blog
   post, feature launch, docs page, repo, talk, or dataset. Every idea points at
   it with `source: <slug>`.
2. `<slug>/` — optional local artifacts (PDFs, saved HTML, screenshots, notes).
   Git-ignored; the board never reads them.

Metadata fields:

| field | meaning |
|---|---|
| `id` | slug used by `source:` in ideas |
| `title` | full title |
| `short` | label on cards and filters |
| `kind` | `paper`, `blog`, `feature`, `docs`, `repo`, `talk`, `dataset`, `other` |
| `url` | canonical link (blog/feature/docs/repo); optional for papers |
| `author` | person or org |
| `date` | publication or launch date |
| `local_dir` | folder of local artifacts, e.g. `sources/code-mode` |
| `arxiv` | optional arXiv id |
| `pdf_url` | optional canonical PDF |
| `status` | free text (`active`, `paused`, `done`) |

Scaffold one:

```bash
# a paper
research-board new-source nvidia-context-2611.34147 \
  --kind paper --title "Letting Models Manage Their Own Context" \
  --short "NVIDIA context mgmt" --arxiv 2611.34147

# a blog post / feature launch, with local copies
research-board new-source code-mode \
  --kind feature --title "Code Mode: agents that write code instead of calling tools" \
  --short "Code Mode" --url "https://example.com/code-mode" \
  --file "~/Downloads/cloudflare-code-mode.pdf" \
  --file "~/Downloads/anthropic-code-execution.pdf"
```

`--file` copies each file into `sources/<slug>/` and records the folder in
`local_dir`. The board reads the metadata, not the artifacts; anyone can
reproduce the source from `url`.

If you need artifacts versioned (private corpus, no stable URL), use Git LFS and
remove the `sources/*` ignore rule. Do not commit binaries directly to a code
repo.
