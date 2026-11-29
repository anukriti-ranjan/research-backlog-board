# Sources

Two things live here.

1. `<slug>.md` — one metadata file per paper or project. Every idea points at it with `source: <slug>`. Fields: `id`, `title`, `short` (label on cards), `arxiv`, `pdf_url`, `status`, plus notes on claims, limitations, and why the ideas exist.
2. Local PDFs — git-ignored via `sources/*.pdf`. Name them `<arxiv-id>.pdf`, for example `2611.34147.pdf`.

The board reads the metadata, not the PDF. Anyone can reproduce the source from `pdf_url`.

If you need PDFs versioned (private corpus, no stable URL), use Git LFS and remove `sources/*.pdf` from `.gitignore`. Do not commit PDFs directly to a code repo.

## Current

- `nvidia-context-2611.34147.md` — Letting Models Manage Their Own Context: Where We Stand (NVIDIA, 2026)
- `2611.34147.pdf` — local copy, ignored by git
