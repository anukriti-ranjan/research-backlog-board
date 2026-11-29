#!/usr/bin/env python3
"""Research backlog: one global markdown-driven kanban for all research ideas.

Source of truth:
  ideas/*.md      one file per idea (frontmatter + prose)
  sources/*.md    one file per source (paper, blog, feature, docs, repo, ...)
  board.md        optional board title

Usage:
  research-board build
  research-board list
  research-board sources
  research-board show IDEA
  research-board serve
  research-board move IDEA STATUS
  research-board status STATUS
  research-board fetch IDEA [--to DIR]
  research-board export IDEA --to ../experiment-dir
  research-board prompt [IDEA]
  research-board prompt-source FOLDER
  research-board use /path/to/backlog
  research-board where
  research-board new-source SLUG --title "Paper title"
  research-board new-idea IDEA --source SLUG --title "One-line claim"
  research-board init --title "My research backlog"
  research-board --root /path/to/backlog build

The board folder is found from, in order: --root, $RESEARCH_BOARD_ROOT, the
nearest `.research-board` pointer in the current dir or a parent, the nearest
current-or-parent folder that contains ideas/, the global config written by
`research-board use`, then this script's folder. A fetched experiment repo
carries its own `.research-board`, so `research-board status active` works from
inside it with no flags. A clone with its own ideas/ is therefore never
overridden by the global config, even when you are in a subfolder of it.

No third-party dependencies.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import http.server
import json
import os
import re
import shutil
import string
import subprocess
import sys
from pathlib import Path


def _config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".config"
    return root / "research-board" / "config"


def _config_root() -> Path | None:
    """Read `root:` from the global config written by `research-board use`."""
    try:
        for line in _config_path().read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition(":")
            if sep and key.strip() == "root" and value.strip():
                root = Path(value.strip()).expanduser()
                if (root / "ideas").is_dir():
                    return root.resolve()
    except OSError:
        return None
    return None


def _pointer(start: Path | None = None) -> dict:
    """Find the nearest .research-board pointer in cwd or a parent dir."""
    here = (start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        f = d / ".research-board"
        if f.is_file():
            meta: dict = {"_dir": str(d)}
            try:
                for line in f.read_text(encoding="utf-8").splitlines():
                    key, sep, value = line.partition(":")
                    if sep:
                        meta[key.strip()] = value.strip()
            except OSError:
                continue
            return meta
    return {}


def _default_root() -> Path:
    """Resolve the board folder: env, pointer, cwd, config, script folder."""
    env = os.environ.get("RESEARCH_BOARD_ROOT")
    if env:
        root = Path(env).expanduser()
        if (root / "ideas").is_dir():
            return root.resolve()
    pointed = _pointer().get("root")
    if pointed:
        root = Path(pointed).expanduser()
        if (root / "ideas").is_dir():
            return root.resolve()
    cwd = Path.cwd()
    for d in (cwd, *cwd.parents):
        if (d / "ideas").is_dir():
            return d
    configured = _config_root()
    if configured is not None:
        return configured
    here = Path(__file__).resolve().parent
    if (here / "ideas").is_dir():
        return here
    return cwd


ROOT = _default_root()
IDEAS = ROOT / "ideas"
SOURCES = ROOT / "sources"
VERSION = "0.8.0"

STATUSES = ["backlog", "active", "killed-feasibility", "killed-impact", "done"]
LABELS = {
    "backlog": "Backlog",
    "active": "Active",
    "killed-feasibility": "Killed / feasibility",
    "killed-impact": "Killed / low impact",
    "done": "Done",
}
IMPACT = {"high": 3, "medium": 2, "low": 1}
FEASIBILITY = {"high": 3, "medium": 2, "low": 1}
RISK = {"low": 1.00, "medium": 0.85, "high": 0.65}
REQUIRED = [
    "id", "title", "source", "status", "priority", "impact", "feasibility",
    "assumption_risk", "experiments", "hours", "data_status", "data",
    "compute", "min_viable_evidence", "resource_requirement", "kill_criterion",
    "depends_on", "kill_reason", "one_liner",
]
SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


# ------------------------------------------------------------------ parsing ---
def parse_md(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        raise ValueError(f"{path.name}: missing YAML frontmatter")
    meta: dict = {}
    for line in m.group(1).splitlines():
        line = line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key, value = key.strip(), value.strip()
        if value.startswith("[") and value.endswith("]"):
            inner = value[1:-1].strip()
            meta[key] = (
                [x.strip().strip('"').strip("'") for x in inner.split(",") if x.strip()]
                if inner else []
            )
        elif value.startswith('"') and value.endswith('"'):
            meta[key] = json.loads(value)
        elif value.lower() in ("true", "false"):
            meta[key] = value.lower() == "true"
        else:
            try:
                meta[key] = int(value)
            except ValueError:
                meta[key] = value
    return meta, m.group(2).strip()


def validate(idea: dict) -> list[str]:
    errs = [f"missing '{k}'" for k in REQUIRED if k not in idea]
    if idea.get("status") not in STATUSES:
        errs.append(f"bad status '{idea.get('status')}'")
    for key, table in (("impact", IMPACT), ("feasibility", FEASIBILITY), ("assumption_risk", RISK)):
        if idea.get(key) not in table:
            errs.append(f"bad {key} '{idea.get(key)}'")
    if not isinstance(idea.get("hours"), int) or idea.get("hours", 0) < 0:
        errs.append("hours must be a non-negative int")
    if not isinstance(idea.get("experiments"), int) or idea.get("experiments", 0) < 0:
        errs.append("experiments must be a non-negative int")
    return errs


def score(idea: dict) -> float:
    """Transparent priority score: impact * feasibility * confidence / effort."""
    raw = IMPACT[idea["impact"]] * FEASIBILITY[idea["feasibility"]] * RISK[idea["assumption_risk"]]
    effort = 1.0 / (1.0 + idea["hours"] / 60.0)
    return round(raw * effort * 10, 1)


def read_title(path: Path) -> str:
    try:
        meta, _ = parse_md(path)
    except (OSError, ValueError):
        return ""
    return str(meta.get("title", "")).strip()


def project_title() -> str:
    return read_title(ROOT / "board.md") or "Research backlog"


def sort_key(idea: dict):
    if idea["status"] == "backlog":
        return (0, idea.get("priority", 99), -score(idea), idea["id"])
    if idea["status"] == "active":
        return (1, idea.get("priority", 99), -score(idea), idea["id"])
    return (2, idea.get("priority", 99), -score(idea), idea["id"])


def stamp() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


# ------------------------------------------------------------------ loading ---
def load_sources() -> dict:
    sources: dict = {}
    if not SOURCES.is_dir():
        return sources
    for path in sorted(SOURCES.glob("*.md")):
        if path.name.startswith(("_", ".")) or path.stem.lower() == "readme":
            continue
        meta, body = parse_md(path)
        sid = str(meta.get("id") or path.stem)
        sources[sid] = {
            "id": sid,
            "title": str(meta.get("title") or sid),
            "short": str(meta.get("short") or meta.get("title") or sid),
            "kind": str(meta.get("kind") or "other"),
            "url": str(meta.get("url") or meta.get("pdf_url") or ""),
            "author": str(meta.get("author") or ""),
            "date": str(meta.get("date") or ""),
            "local_dir": str(meta.get("local_dir") or ""),
            "arxiv": str(meta.get("arxiv") or ""),
            "pdf_url": str(meta.get("pdf_url") or ""),
            "body": body,
        }
    return sources


def load_ideas(sources: dict) -> list[dict]:
    ideas, problems, missing = [], [], set()
    if not IDEAS.is_dir():
        raise SystemExit(f"no ideas/ folder in {ROOT}")
    for path in sorted(IDEAS.glob("*.md")):
        if path.name.startswith(("_", ".")):
            continue
        meta, body = parse_md(path)
        meta["_body"] = body
        meta["_path"] = path
        errs = validate(meta)
        if errs:
            problems.append(f"{path.name}: " + "; ".join(errs))
        src = str(meta.get("source", ""))
        if src and src not in sources:
            missing.add(src)
            sources[src] = {
                "id": src, "title": src, "short": src,
                "kind": "other", "url": "", "author": "", "date": "",
                "local_dir": "", "arxiv": "", "pdf_url": "", "body": "",
            }
        ideas.append(meta)
    if problems:
        print(f"Validation problems in {IDEAS}:", file=sys.stderr)
        for p in problems:
            print("  -", p, file=sys.stderr)
        raise SystemExit(1)
    if missing:
        print("warning: ideas reference sources with no sources/<id>.md:", file=sys.stderr)
        for s in sorted(missing):
            print("  -", s, file=sys.stderr)
    return ideas


def clean_body(idea: dict) -> str:
    return re.sub(r"^#\s+.*\n+", "", idea["_body"], count=1).strip()


# -------------------------------------------------------------- markdown -> HTML
def _inline(text: str) -> str:
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    return text


def md_to_html(body: str) -> str:
    """Small renderer for the five sections used by ideas. No dependency."""
    body = re.sub(r"^#\s+.*\n+", "", body, count=1).strip()
    out: list[str] = []
    para: list[str] = []
    list_type: str | None = None

    def flush_para() -> None:
        nonlocal para
        if para:
            out.append("<p>" + " ".join(_inline(x) for x in para) + "</p>")
            para = []

    def close_list() -> None:
        nonlocal list_type
        if list_type:
            out.append(f"</{list_type}>")
            list_type = None

    for raw in body.splitlines():
        line = raw.rstrip()
        if not line:
            flush_para()
            close_list()
            continue
        m = re.match(r"^(#{2,4})\s+(.*)$", line)
        if m:
            flush_para()
            close_list()
            level = min(len(m.group(1)) + 1, 5)
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            continue
        m = re.match(r"^\s*[-*]\s+(.*)$", line)
        if m:
            flush_para()
            if list_type != "ul":
                close_list()
                out.append("<ul>")
                list_type = "ul"
            out.append(f"<li>{_inline(m.group(1))}</li>")
            continue
        m = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if m:
            flush_para()
            if list_type != "ol":
                close_list()
                out.append("<ol>")
                list_type = "ol"
            out.append(f"<li>{_inline(m.group(1))}</li>")
            continue
        if list_type:
            close_list()
        para.append(line)
    flush_para()
    close_list()
    return "\n".join(out) or "<p></p>"


# ---------------------------------------------------------------- BOARD.md ---
def build_markdown(ideas: list[dict], sources: dict, title: str) -> str:
    order = {s: i for i, s in enumerate(STATUSES)}
    ideas = sorted(ideas, key=lambda i: (order[i["status"]],) + sort_key(i)[1:])
    counts = {s: sum(1 for i in ideas if i["status"] == s) for s in STATUSES}
    backlog = [i for i in ideas if i["status"] == "backlog"]
    backlog_hours = sum(i["hours"] for i in backlog)
    backlog_exp = sum(i["experiments"] for i in backlog)

    out = [
        f"# {title}",
        "",
        f"Generated {stamp()} from `ideas/*.md` and `sources/*.md`. Edit the files, then run `research-board build`.",
        "",
        "## Summary",
        "",
        "| status | count |",
        "|---|---|",
    ]
    for s in STATUSES:
        out.append(f"| {LABELS[s]} | {counts[s]} |")
    out += [
        "",
        f"Initial-investigation load: **{backlog_exp} experiment cells, {backlog_hours} h** "
        "(budgets, not publication commitments).",
        "",
        "Priority score = impact x feasibility x confidence / effort, scaled to ~0-10. "
        "Confidence discounts shaky assumptions (low 1.00, medium 0.85, high 0.65); "
        "effort uses `1 / (1 + hours/60)`. It is a sorting aid, not a decision rule.",
        "",
        "## Sources",
        "",
        "| source | kind | ideas | backlog | hours |",
        "|---|---|---|---|---|",
    ]
    for sid in sorted(sources, key=lambda s: sources[s].get("short", s).lower()):
        group = [i for i in ideas if i["source"] == sid]
        n_backlog = sum(1 for i in group if i["status"] == "backlog")
        hrs = sum(i["hours"] for i in group if i["status"] == "backlog")
        label = sources.get(sid, {}).get("short", sid)
        kind = sources.get(sid, {}).get("kind", "other")
        out.append(f"| {label} (`{sid}`) | {kind} | {len(group)} | {n_backlog} | {hrs} |")

    out += [
        "",
        "## Board",
        "",
        "| id | source | title | status | impact | feas. | risk | exp | hours | score | prio |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i in sorted(ideas, key=sort_key):
        label = sources.get(i["source"], {}).get("short", i["source"])
        out.append(
            f"| {i['id']} | {label} | {i['title']} | {LABELS[i['status']]} | {i['impact']} | "
            f"{i['feasibility']} | {i['assumption_risk']} | {i['experiments']} | "
            f"{i['hours']} | {score(i)} | {i.get('priority', '')} |"
        )

    for status in ["active", "backlog", "killed-feasibility", "killed-impact", "done"]:
        group = [i for i in ideas if i["status"] == status]
        if not group:
            continue
        out += ["", f"## {LABELS[status]}", ""]
        for i in sorted(group, key=sort_key):
            label = sources.get(i["source"], {}).get("short", i["source"])
            out += [
                f"### {i['id']} — {i['title']}",
                "",
                f"*{i['one_liner']}*",
                "",
                f"`source {label} · impact {i['impact']} · feasibility {i['feasibility']} · "
                f"assumption risk {i['assumption_risk']} · {i['experiments']} experiment cells · "
                f"{i['hours']} h · data {i['data_status']} · score {score(i)} · priority {i.get('priority')}`",
                "",
                f"**Minimum viable evidence:** {i['min_viable_evidence']}",
                "",
                f"**Resource requirement:** {i['resource_requirement']}",
                "",
                f"**Kill criterion:** {i['kill_criterion']}",
                "",
            ]
            if i["status"].startswith("killed") and i.get("kill_reason"):
                out += [f"**Kill reason:** {i['kill_reason']}", ""]
            out += [clean_body(i), ""]
    return "\n".join(out).rstrip() + "\n"


# -------------------------------------------------------------- board.html ---
CSS = """
:root {
  --bg: #0e1014; --panel: #161a21; --card: #1d222b; --ink: #e7e9ee;
  --muted: #9aa3b2; --line: #2a303b; --accent: #7aa2ff;
  --high: #ff7a7a; --med: #ffc46b; --low: #7fd1a0;
  --kill: #6b3a3a; --active: #2f5d8a;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--ink);
  font: 14px/1.45 ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
}
header {
  position: sticky; top: 0; z-index: 5; background: rgba(14,16,20,.94);
  border-bottom: 1px solid var(--line); padding: 14px 18px;
  display: flex; gap: 12px; align-items: center; flex-wrap: wrap;
}
h1 { font-size: 16px; margin: 0; font-weight: 650; letter-spacing: .01em; }
.sub { color: var(--muted); font-size: 12px; }
.spacer { flex: 1; }
input#q, select#src {
  background: var(--panel); color: var(--ink); border: 1px solid var(--line);
  border-radius: 8px; padding: 7px 10px; outline: none; font: inherit; font-size: 13px;
}
input#q { width: 230px; }
input#q:focus, select#src:focus { border-color: var(--accent); }
.board {
  display: grid; grid-template-columns: repeat(5, minmax(250px, 1fr));
  gap: 12px; padding: 14px 18px 40px; align-items: start;
}
.col { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 10px; min-height: 120px; }
.col.over { border-color: var(--accent); }
.col h2 { font-size: 12px; text-transform: uppercase; letter-spacing: .08em; color: var(--muted); margin: 2px 4px 10px; display: flex; justify-content: space-between; }
.col[data-status="killed-feasibility"], .col[data-status="killed-impact"] { opacity: .8; }
.col[data-status="active"] h2 { color: var(--accent); }
.card {
  background: var(--card); border: 1px solid var(--line); border-left: 3px solid var(--muted);
  border-radius: 9px; padding: 10px 11px; margin-bottom: 9px; cursor: pointer;
  transition: border-color .15s, transform .15s;
}
.card:hover { border-color: var(--accent); transform: translateY(-1px); }
.card:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.card.dragging { opacity: .45; }
.card[data-status="active"] { border-left-color: var(--accent); }
.card[data-status="killed-feasibility"], .card[data-status="killed-impact"] { border-left-color: var(--kill); }
.card-top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.id { font-size: 11px; color: var(--muted); letter-spacing: .04em; }
.score { font-size: 13px; font-weight: 650; color: var(--accent); }
.src { font-size: 10px; color: var(--accent); text-transform: uppercase; letter-spacing: .06em; margin: 2px 0 0; }
.card h3 { font-size: 13.5px; margin: 6px 0 4px; line-height: 1.3; font-weight: 600; }
.card p { margin: 0 0 8px; color: var(--muted); font-size: 12px; }
.badges { display: flex; gap: 5px; flex-wrap: wrap; margin-bottom: 7px; }
.b { font-size: 10px; padding: 2px 6px; border-radius: 99px; border: 1px solid var(--line); color: var(--muted); }
.b.high { color: var(--high); border-color: #5a2f2f; }
.b.medium { color: var(--med); border-color: #59462a; }
.b.low { color: var(--low); border-color: #2f4a3a; }
.meta { font-size: 10.5px; color: var(--muted); display: flex; gap: 8px; flex-wrap: wrap; }
.prio { font-size: 10px; color: var(--muted); }
.hint { margin-left: auto; color: var(--muted); }
footer { color: var(--muted); font-size: 11px; padding: 0 18px 26px; }
#toast {
  position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%) translateY(20px);
  background: #262d39; color: var(--ink); padding: 9px 14px; border-radius: 8px;
  opacity: 0; pointer-events: none; transition: .2s; border: 1px solid var(--line); z-index: 60;
}
#toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
.modal {
  position: fixed; inset: 0; z-index: 50; background: rgba(5,7,10,.72);
  display: flex; align-items: flex-start; justify-content: center;
  padding: 40px 18px; overflow-y: auto;
}
.modal[hidden] { display: none; }
.modal-card {
  position: relative; width: 100%; max-width: 780px; background: var(--panel);
  border: 1px solid var(--line); border-radius: 14px; padding: 24px 28px 30px;
  box-shadow: 0 20px 60px rgba(0,0,0,.45);
}
.modal-card h3 { font-size: 15px; margin: 18px 0 6px; }
.modal-card h4 { font-size: 14px; margin: 16px 0 6px; }
.modal-card p, .modal-card li { color: #cfd5df; font-size: 13.5px; }
.modal-card ul, .modal-card ol { margin: 6px 0 10px; padding-left: 22px; }
.modal-card code { background: #0f1217; border: 1px solid var(--line); border-radius: 4px; padding: 1px 4px; font-size: 12px; }
.modal-head .id { font-size: 11px; color: var(--muted); }
.modal-head h2 { margin: 2px 0 4px; font-size: 20px; }
.modal-head .src { font-size: 11px; color: var(--accent); text-transform: none; letter-spacing: .02em; margin-bottom: 12px; }
#modal-close {
  position: absolute; top: 8px; right: 12px; background: transparent; color: var(--muted);
  border: 0; font-size: 26px; line-height: 1; cursor: pointer;
}
#modal-close:hover { color: var(--ink); }
body.modal-open { overflow: hidden; }
@media (max-width: 1100px) { .board { grid-template-columns: repeat(2, minmax(240px, 1fr)); } }
@media (max-width: 620px) { .board { grid-template-columns: 1fr; } input#q { width: 100%; } }
"""

JS = """
(function(){
  var SERVED = __SERVED__;
  var q = document.getElementById('q');
  var src = document.getElementById('src');
  function apply(){
    var v = (q && q.value ? q.value : '').toLowerCase();
    var s = src ? src.value : '';
    document.querySelectorAll('.card').forEach(function(c){
      var ok = c.dataset.search.indexOf(v) >= 0 && (!s || c.dataset.source === s);
      c.style.display = ok ? '' : 'none';
    });
  }
  if (q) q.addEventListener('input', apply);
  if (src) src.addEventListener('change', apply);

  var modal = document.getElementById('modal');
  var content = document.getElementById('modal-content');
  var closeBtn = document.getElementById('modal-close');
  var lastFocus = null;
  function openModal(card){
    var detail = card.querySelector('.detail');
    if (!detail) return;
    var clone = detail.cloneNode(true);
    clone.hidden = false;
    var head = document.createElement('div');
    head.className = 'modal-head';
    var idEl = document.createElement('div'); idEl.className = 'id'; idEl.textContent = card.dataset.id;
    var h = document.createElement('h2'); h.textContent = card.querySelector('h3').textContent;
    var s = document.createElement('div'); s.className = 'src'; s.textContent = card.querySelector('.src').textContent + ' · ' + card.dataset.source;
    head.appendChild(idEl); head.appendChild(h); head.appendChild(s);
    content.replaceChildren(head, clone);
    lastFocus = document.activeElement;
    modal.hidden = false;
    document.body.classList.add('modal-open');
    if (closeBtn) closeBtn.focus();
  }
  function closeModal(){
    modal.hidden = true;
    content.replaceChildren();
    document.body.classList.remove('modal-open');
    if (lastFocus) lastFocus.focus();
  }
  document.querySelectorAll('.card').forEach(function(c){
    c.addEventListener('click', function(){
      if (c.dataset.dragged === '1') { c.dataset.dragged = '0'; return; }
      openModal(c);
    });
    c.addEventListener('keydown', function(e){
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openModal(c); }
    });
  });
  if (closeBtn) closeBtn.addEventListener('click', closeModal);
  if (modal) modal.addEventListener('click', function(e){ if (e.target === modal) closeModal(); });
  document.addEventListener('keydown', function(e){
    if (e.key === 'Escape' && modal && !modal.hidden) closeModal();
  });

  if (!SERVED) return;
  var dragged = null;
  document.querySelectorAll('.card').forEach(function(c){
    c.setAttribute('draggable', 'true');
    c.addEventListener('dragstart', function(e){
      dragged = c; c.classList.add('dragging'); c.dataset.dragged = '1';
      e.dataTransfer.setData('text/plain', c.dataset.id);
    });
    c.addEventListener('dragend', function(){
      c.classList.remove('dragging');
      setTimeout(function(){ c.dataset.dragged = '0'; }, 50);
      dragged = null;
    });
  });
  document.querySelectorAll('.col').forEach(function(col){
    col.addEventListener('dragover', function(e){ e.preventDefault(); col.classList.add('over'); });
    col.addEventListener('dragleave', function(){ col.classList.remove('over'); });
    col.addEventListener('drop', function(e){
      e.preventDefault(); col.classList.remove('over');
      if (!dragged) return;
      var id = dragged.dataset.id, status = col.dataset.status;
      fetch('/move', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({id: id, status: status})
      }).then(function(r){ return r.json(); }).then(function(j){
        if (j.ok) location.reload(); else toast(j.error || 'move failed');
      }).catch(function(){ toast('Server not running: research-board serve'); });
    });
  });
  function toast(msg){
    var t = document.getElementById('toast');
    if (!t) return;
    t.textContent = msg; t.classList.add('show');
    setTimeout(function(){ t.classList.remove('show'); }, 2400);
  }
})();
"""

PAGE = string.Template("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>$title</title>
<style>$CSS</style>
</head>
<body>
<header>
  <div>
    <h1>$title</h1>
    <div class="sub">$summary</div>
  </div>
  <div class="spacer"></div>
  <select id="src" aria-label="filter by source">
    <option value="">all sources</option>
    $options
  </select>
  <input id="q" type="search" placeholder="filter ideas…" aria-label="filter ideas">
</header>
<main class="board">
$columns
</main>
<footer>
  Source of truth: <code>ideas/*.md</code> and <code>sources/*.md</code>.
  Click a card for the full hypothesis. Rebuild with <code>research-board build</code>.
  $hint
</footer>
<div class="modal" id="modal" hidden>
  <div class="modal-card" role="dialog" aria-modal="true" aria-label="Idea details">
    <button id="modal-close" aria-label="close">×</button>
    <div id="modal-content"></div>
  </div>
</div>
<div id="toast"></div>
<script>$JS</script>
</body>
</html>
""")


def decision_html(idea: dict) -> str:
    """The three decision fields, rendered into the card's detail/modal."""
    return (
        "<h4>Minimum viable evidence</h4>"
        f"<p>{_inline(str(idea['min_viable_evidence']))}</p>"
        "<h4>Resource requirement</h4>"
        f"<p>{_inline(str(idea['resource_requirement']))}</p>"
        "<h4>Kill criterion</h4>"
        f"<p>{_inline(str(idea['kill_criterion']))}</p>"
    )


def card_html(idea: dict, sources: dict) -> str:
    sid = idea["source"]
    meta = sources.get(sid, {})
    short = meta.get("short") or sid
    kill = (
        f'<span class="kill" title="{html.escape(str(idea.get("kill_reason", "")))}">killed</span>'
        if idea["status"].startswith("killed") and idea.get("kill_reason") else ""
    )
    search = html.escape(
        " ".join([idea["id"], sid, str(short), idea["title"], idea["one_liner"]]).lower()
    )
    return f"""<article class="card" data-id="{html.escape(idea['id'])}" data-status="{html.escape(idea['status'])}" data-source="{html.escape(sid)}" data-search="{search}" tabindex="0" role="button" aria-label="Open {html.escape(idea['title'])}">
  <div class="card-top"><span class="id">{html.escape(idea['id'])}</span><span class="score">{score(idea)}</span></div>
  <div class="src" title="{html.escape(sid)}">{html.escape(str(short))}</div>
  <h3>{html.escape(idea['title'])}</h3>
  <p>{html.escape(idea['one_liner'])}</p>
  <div class="badges">
    <span class="b {html.escape(idea['impact'])}">impact {html.escape(idea['impact'])}</span>
    <span class="b {html.escape(idea['feasibility'])}">feas {html.escape(idea['feasibility'])}</span>
    <span class="b {html.escape(idea['assumption_risk'])}">risk {html.escape(idea['assumption_risk'])}</span>
    <span class="b">{idea['experiments']} exp</span>
    <span class="b">{idea['hours']} h</span>
    <span class="b">data {html.escape(idea['data_status'])}</span>
  </div>
  <div class="meta"><span class="prio">priority {idea.get('priority', '')}</span>{kill}<span class="hint">details</span></div>
  <div class="detail" hidden>{md_to_html(idea['_body'])}{decision_html(idea)}</div>
</article>"""


def build_html(ideas: list[dict], sources: dict, title: str, served: bool) -> str:
    counts = {s: sum(1 for i in ideas if i["status"] == s) for s in STATUSES}
    total_hours = sum(i["hours"] for i in ideas if i["status"] == "backlog")
    total_exp = sum(i["experiments"] for i in ideas if i["status"] == "backlog")
    used = sorted({i["source"] for i in ideas}, key=lambda s: sources.get(s, {}).get("short", s).lower())

    options = []
    for sid in used:
        meta = sources.get(sid, {})
        label = html.escape(str(meta.get("short") or sid))
        n = sum(1 for i in ideas if i["source"] == sid)
        options.append(f'<option value="{html.escape(sid)}">{label} ({n})</option>')

    columns = []
    for status in STATUSES:
        group = sorted([i for i in ideas if i["status"] == status], key=sort_key)
        cards = "".join(card_html(i, sources) for i in group)
        columns.append(
            f'<section class="col" data-status="{status}">'
            f'<h2><span>{LABELS[status]}</span><span>{len(group)}</span></h2>{cards}</section>'
        )

    summary = (
        f"{len(ideas)} ideas · {len(used)} sources · "
        + " · ".join(f"{LABELS[s]} {counts[s]}" for s in STATUSES)
        + f" · backlog {total_hours} h / {total_exp} experiment cells"
    )
    hint = (
        "Drag cards between columns to change status; click for details."
        if served else
        "Run <code>research-board serve</code> to drag cards between columns."
    )
    return PAGE.substitute(
        CSS=CSS,
        title=html.escape(title),
        summary=html.escape(summary),
        options="\n    ".join(options),
        columns="\n".join(columns),
        hint=hint,
        JS=JS.replace("__SERVED__", "true" if served else "false"),
    )


def build(served: bool = False) -> None:
    sources = load_sources()
    ideas = load_ideas(sources)
    live: dict[str, int] = {}
    for i in ideas:
        if i["status"] in ("backlog", "active"):
            live[i["source"]] = live.get(i["source"], 0) + 1
    for sid, n in sorted(live.items()):
        if n > 4:
            print(f"warning: {sid} has {n} live ideas; the rule is 3-4", file=sys.stderr)
    title = project_title()
    (ROOT / "BOARD.md").write_text(build_markdown(ideas, sources, title), encoding="utf-8")
    page = build_html(ideas, sources, title, served=served)
    (ROOT / "board.html").write_text(page, encoding="utf-8")
    (ROOT / "index.html").write_text(page, encoding="utf-8")
    print(f"built BOARD.md, board.html, index.html from {len(ideas)} ideas, {len(sources)} sources")


# ------------------------------------------------------------------ actions ---
def move(idea_id: str, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    path = IDEAS / f"{idea_id.lower()}.md"
    if not path.exists():
        raise ValueError(f"no idea file for {idea_id}: {path.name}")
    text = path.read_text(encoding="utf-8")
    quote = ""
    if re.search(r'(?m)^status:\s*"', text):
        quote = '"'
    elif re.search(r"(?m)^status:\s*'", text):
        quote = "'"
    new, n = re.subn(r"(?m)^status:.*$", f"status: {quote}{status}{quote}", text, count=1)
    if n != 1:
        raise ValueError(f"{path.name}: could not find a status field")
    path.write_text(new, encoding="utf-8")
    print(f"{idea_id}: {status}")


def cmd_list() -> None:
    sources = load_sources()
    ideas = sorted(load_ideas(sources), key=sort_key)
    rows = [("ID", "SOURCE", "STATUS", "IMPACT", "FEAS", "RISK", "EXP", "HRS", "SCORE", "TITLE")]
    for i in ideas:
        label = sources.get(i["source"], {}).get("short", i["source"])
        rows.append((i["id"], label[:22], i["status"], i["impact"], i["feasibility"],
                     i["assumption_risk"], str(i["experiments"]), str(i["hours"]),
                     str(score(i)), i["title"][:40]))
    widths = [max(len(r[c]) for r in rows) for c in range(len(rows[0]))]
    for r in rows:
        print("  ".join(v.ljust(widths[c]) for c, v in enumerate(r)))


def cmd_sources() -> None:
    sources = load_sources()
    ideas = load_ideas(sources)
    rows = [("SOURCE", "KIND", "TITLE", "IDEAS", "BACKLOG", "HOURS")]
    for sid in sorted(sources, key=lambda s: sources[s]["short"].lower()):
        group = [i for i in ideas if i["source"] == sid]
        rows.append((sid, str(sources[sid].get("kind", "other")), sources[sid]["short"][:32],
                     str(len(group)),
                     str(sum(1 for i in group if i["status"] == "backlog")),
                     str(sum(i["hours"] for i in group if i["status"] == "backlog"))))
    widths = [max(len(r[c]) for r in rows) for c in range(len(rows[0]))]
    for r in rows:
        print("  ".join(v.ljust(widths[c]) for c, v in enumerate(r)))


def _idea_path(idea_id: str) -> Path:
    path = IDEAS / f"{idea_id.lower()}.md"
    if not path.exists():
        raise SystemExit(f"no idea file for {idea_id}: {path.name}")
    return path


def cmd_show(idea_id: str, as_json: bool = False) -> None:
    """Print one idea verbatim, so another directory or repo can fetch it."""
    path = _idea_path(idea_id)
    if as_json:
        meta, body = parse_md(path)
        payload = {k: v for k, v in meta.items() if not k.startswith("_")}
        payload["body"] = body
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        sys.stdout.write(path.read_text(encoding="utf-8"))


def cmd_use(root_arg: str) -> None:
    """Register the canonical board globally, so any cwd finds it."""
    root = Path(root_arg).expanduser().resolve()
    if not (root / "ideas").is_dir():
        raise SystemExit(f"{root} is not a board (no ideas/ folder)")
    cfg = _config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(f"root: {root}\n", encoding="utf-8")
    print(f"default board -> {root}")
    print(f"config written: {cfg}")
    print("now any directory can run: research-board show/move/fetch <id>")


def cmd_where() -> None:
    print(f"board root : {ROOT}")
    print(f"ideas      : {IDEAS}")
    print(f"config     : {_config_path()}")
    ptr = _pointer()
    ancestor = next((d for d in (Path.cwd(), *Path.cwd().parents) if (d / "ideas").is_dir()), None)
    if os.environ.get("RESEARCH_BOARD_ROOT"):
        print("resolved by : $RESEARCH_BOARD_ROOT")
    elif ptr.get("root") and Path(ptr["root"]).expanduser().resolve() == ROOT:
        print(f"resolved by : .research-board pointer in {ptr.get('_dir')}")
    elif ancestor == ROOT:
        print("resolved by : current or parent directory")
    elif _config_root() == ROOT:
        print("resolved by : global config (`research-board use`)")
    else:
        print("resolved by : script folder / fallback")
    if ptr:
        print(f"pointer id : {ptr.get('id', '(none)')}")


def cmd_status(status: str) -> None:
    """Set this repo's idea status using its local .research-board pointer."""
    ptr = _pointer()
    idea_id = ptr.get("id", "")
    if not idea_id:
        raise SystemExit("no .research-board pointer here; use `research-board move <id> <status>`")
    move(idea_id, status)
    build()
    print(f"this repo: {idea_id} -> {status}")


def cmd_prompt(idea_id: str = "") -> None:
    """Emit a ready-to-paste handoff for a research/coding agent."""
    ptr = _pointer()
    idea_id = idea_id or ptr.get("id", "")
    if not idea_id:
        raise SystemExit("usage: research-board prompt <idea-id>")
    _idea_path(idea_id)
    print(f"Fetch idea `{idea_id}` from my research backlog and work on it.\n")
    print(f"  research-board fetch {idea_id} --git")
    print(f"  cd {idea_id}")
    print("  # read IDEA.md and AGENTS.md, then run the experiment they describe")
    print(f"  research-board status active")
    print(f"  research-board status done    # when finished")
    print()
    print(f"The board is at {ROOT}; each step updates ideas/{idea_id}.md and rebuilds.")


def cmd_prompt_source(folder: str) -> None:
    """Emit a ready-to-paste handoff for framing hypotheses from a folder."""
    target = Path(folder).expanduser().resolve()
    if not target.is_dir():
        raise SystemExit(f"not a folder: {target}")
    guide = ROOT / "prompts" / "frame-source.md"
    if not guide.is_file():
        guide = ROOT / "AGENTS.md"
    print(f"Work on the research board at {ROOT}.\n")
    print(f"Read {guide} and follow it exactly for this folder:")
    print(f"  {target}\n")
    print("Start with `research-board where` to confirm the board, then read")
    print("AGENTS.md, board.md, sources/_template.md, and ideas/_template.md.")
    print("Ingest the folder as one or more sources, frame at most 3-4 live ideas")
    print("per source (with min_viable_evidence, resource_requirement, and")
    print("kill_criterion), then run `research-board build` and show the cards.\n")
    print("Do not edit BOARD.md, board.html, index.html, or board.md.")


def cmd_serve(port: int) -> None:
    build(served=True)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(ROOT), **k)

        def do_GET(self):
            if self.path in ("/", "/index.html", "/board.html"):
                data = (ROOT / "board.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                super().do_GET()

        def do_POST(self):
            if self.path != "/move":
                self.send_error(404)
                return
            n = int(self.headers.get("Content-Length", "0"))
            try:
                payload = json.loads(self.rfile.read(n) or b"{}")
                move(payload["id"], payload["status"])
                build(served=True)
                body = json.dumps({"ok": True}).encode()
                self.send_response(200)
            except Exception as exc:  # noqa: BLE001 - report to the UI
                body = json.dumps({"ok": False, "error": str(exc)}).encode()
                self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    print(f"board: http://127.0.0.1:{port}  (Ctrl-C to stop; click for details, drag to move)")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


# ------------------------------------------------------------------ scaffold ---
IDEA_TEMPLATE = """---
id: idea-id
title: "One-line claim"
source: source-slug
status: backlog
priority: 9
impact: medium
feasibility: medium
assumption_risk: medium
experiments: 4
hours: 40
data_status: partial
data: "Name the dataset and what is missing"
compute: "Hardware or dollar estimate"
min_viable_evidence: "Smallest result that would justify continuing."
resource_requirement: "Data: ...; GPU: ...; API/model: ...; tokens: ...; cost: ..."
kill_criterion: "Kill this direction if ..."
depends_on: []
kill_reason: ""
one_liner: "The claim in one sentence."
---

# idea-id — One-line claim

## Hypothesis
A falsifiable statement. If the result is negative, say what that would mean.

## Why it is open
Name the fixed variable or untested conjecture. Cite the paper and the competing work it does not cover.

## Minimal experiment
Conditions, metrics, seeds, and the control.

## Feasibility
- Data: available / partial / create.
- Compute: hardware or dollar estimate.
- Time: hours, including analysis and writing.

## Assumptions that could break
1. The shakiest link in the design.
2. The result that would falsify the plan.
3. The confound that would make a positive result uninterpretable.
"""

SOURCE_TEMPLATE = """---
id: source-slug
title: "Paper, post, or feature title"
short: "Short label"
kind: other
url: ""
author: ""
date: ""
local_dir: ""
arxiv: ""
pdf_url: ""
status: active
---

# Paper, post, or feature title

## Documents
- `sources/source-slug/` local copies, if any

## What it claims

## Limitations and follow-ups

## Why these ideas
"""

WORKFLOW_YML = """name: Build research backlog

on:
  push:
    branches: [main]
    paths:
      - "ideas/**"
      - "sources/**"
      - "board.md"
      - "board.py"
      - ".github/workflows/board.yml"
  workflow_dispatch:

permissions:
  contents: read
  pages: write
  id-token: write

concurrency:
  group: pages
  cancel-in-progress: true

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python board.py build
      - run: mkdir -p _site && cp index.html _site/ && cp board.html _site/
      - uses: actions/upload-pages-artifact@v3
        with:
          path: _site

  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - id: deployment
        uses: actions/deploy-pages@v4
"""

GITIGNORE = """__pycache__/
*.pyc
_site/
.DS_Store
.venv/
dist/
build/
*.egg-info/
sources/*.pdf
"""


def _check_id(value: str, what: str) -> None:
    if not SAFE_ID.match(value):
        raise SystemExit(f"{what} must be lowercase letters, digits, dot, dash, underscore: {value}")


def init_here(title: str, directory: Path) -> None:
    if directory.exists() and any(directory.iterdir()):
        raise SystemExit(f"{directory} is not empty; pick an empty folder")
    (directory / "ideas").mkdir(parents=True, exist_ok=True)
    (directory / "sources").mkdir(parents=True, exist_ok=True)
    (directory / "board.md").write_text(
        "---\n"
        f"title: {json.dumps(title)}\n"
        f"created: {dt.date.today().isoformat()}\n"
        "---\n\n"
        f"# {title}\n\n"
        "One board for every research idea. Each idea names its `source`; "
        "`sources/` holds one metadata file per paper or project.\n",
        encoding="utf-8",
    )
    (directory / "ideas" / "_template.md").write_text(IDEA_TEMPLATE, encoding="utf-8")
    (directory / "sources" / "_template.md").write_text(SOURCE_TEMPLATE, encoding="utf-8")
    (directory / "README.md").write_text(
        f"# {title}\n\n"
        "One global kanban for all research ideas. Each idea carries a `source` "
        "identifier pointing at a file in `sources/`.\n\n"
        "```bash\n"
        "research-board build\n"
        "research-board list\n"
        "research-board sources\n"
        "research-board serve\n"
        "research-board new-source my-paper --title \"Paper title\"\n"
        "research-board new-idea my-idea --source my-paper --title \"One-line claim\"\n"
        "```\n\n"
        "Click any card in the board for the full hypothesis. Drag cards in "
        "`serve` mode to change status.\n\n"
        "PDFs go in `sources/` and are git-ignored; record `arxiv` and `pdf_url` "
        "in the source file instead.\n",
        encoding="utf-8",
    )
    wf = directory / ".github" / "workflows"
    wf.mkdir(parents=True, exist_ok=True)
    (wf / "board.yml").write_text(WORKFLOW_YML, encoding="utf-8")
    (directory / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
    src = Path(__file__).resolve()
    if src.is_file():
        shutil.copy2(src, directory / "board.py")
    print(f"created {directory}")
    print("next: research-board new-source <slug> --title \"...\"")


def new_source(slug: str, title: str, short: str = "", arxiv: str = "",
               pdf_url: str = "", kind: str = "other", url: str = "",
               author: str = "", date: str = "", local_dir: str = "",
               files: list[str] | None = None) -> None:
    _check_id(slug, "source slug")
    SOURCES.mkdir(exist_ok=True)
    path = SOURCES / f"{slug}.md"
    if path.exists():
        raise SystemExit(f"{path} already exists")
    art_dir = SOURCES / slug
    copied: list[str] = []
    for f in files or []:
        src = Path(f).expanduser()
        if not src.is_file():
            raise SystemExit(f"no such file: {src}")
        art_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, art_dir / src.name)
        copied.append(src.name)
    if not local_dir and art_dir.is_dir():
        local_dir = f"sources/{slug}"
    docs = ""
    if copied:
        docs = "## Documents\n" + "\n".join(f"- `sources/{slug}/{n}`" for n in copied) + "\n\n"
    path.write_text(
        "---\n"
        f"id: {slug}\n"
        f"title: {json.dumps(title)}\n"
        f"short: {json.dumps(short or title)}\n"
        f"kind: {json.dumps(kind)}\n"
        f"url: {json.dumps(url)}\n"
        f"author: {json.dumps(author)}\n"
        f"date: {json.dumps(date)}\n"
        f"local_dir: {json.dumps(local_dir)}\n"
        f"arxiv: {json.dumps(arxiv)}\n"
        f"pdf_url: {json.dumps(pdf_url)}\n"
        "status: active\n"
        "---\n\n"
        f"# {title}\n\n"
        f"{docs}"
        "## What it claims\n\n"
        "## Limitations and follow-ups\n\n"
        "## Why these ideas\n",
        encoding="utf-8",
    )
    print(f"created {path}")
    if copied:
        print(f"copied {len(copied)} file(s) into {art_dir}")


def new_idea(idea_id: str, source: str, title: str) -> None:
    _check_id(idea_id, "idea id")
    IDEAS.mkdir(exist_ok=True)
    path = IDEAS / f"{idea_id}.md"
    if path.exists():
        raise SystemExit(f"{path} already exists")
    if source not in load_sources():
        print(f"warning: no sources/{source}.md yet", file=sys.stderr)
    text = IDEA_TEMPLATE.replace("idea-id", idea_id).replace("source-slug", source)
    text = re.sub(r'^title: ".*"$', f"title: {json.dumps(title)}", text, count=1, flags=re.M)
    text = text.replace("# idea-id — One-line claim", f"# {idea_id} — {title}")
    path.write_text(text, encoding="utf-8")
    print(f"created {path}")
    print("edit the five sections, then research-board build")


EXPERIMENT_AGENTS = """# Agent contract — {title}

This repository implements research idea `{idea_id}` (source: `{source}`)
from the research backlog board. The board is the source of truth for the
idea's hypothesis, scope, and status; this repository is where the work
happens.

## Read the spec
`IDEA.md` is a verbatim copy of the board's `ideas/{idea_id}.md`. If the two
ever disagree, the board wins (`research-board show {idea_id}`, or with
`RESEARCH_BOARD_ROOT="{root}"` if the board was never registered).

## Report status back to the board
This folder carries a `.research-board` pointer, so from anywhere inside it:

    research-board status active
    research-board status done

`status` reads the idea id and board path from the pointer, edits
`ideas/{idea_id}.md`, and rebuilds. If the pointer is missing or the board
moved, run it explicitly (the env var and `--root` are equivalent):

    RESEARCH_BOARD_ROOT="{root}" research-board move {idea_id} active
    RESEARCH_BOARD_ROOT="{root}" research-board move {idea_id} done

Valid statuses: backlog, active, killed-feasibility, killed-impact, done.
`move` rewrites `ideas/{idea_id}.md` and regenerates the board in one step.

If the board lives on another machine, clone its repo instead, edit the
`status:` line in `ideas/{idea_id}.md`, then commit and push (or open a PR):

    board remote: {remote}

## Rules
- One writer per idea. Do not hand-edit generated board files
  (`BOARD.md`, `board.html`, `index.html`); they are rebuilt from `ideas/`.
- Change only `status:` on the board. If the scope genuinely changed, edit
  this repo's `IDEA.md` first and mirror the same edit to the board file.
- Keep the idea id stable: `{idea_id}`.
"""


def cmd_export(idea_id: str, to: Path, remote: str = "", git_init: bool = False) -> None:
    """Scaffold a standalone experiment repo that implements one idea.

    Writes IDEA.md (a verbatim copy), AGENTS.md (how to report status back to
    this board), and .research-board (a pointer to the canonical board root).
    """
    path = _idea_path(idea_id)
    meta, _ = parse_md(path)
    dest = Path(to).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "IDEA.md").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    source = str(meta.get("source", ""))
    title = str(meta.get("title", idea_id))
    remote_line = remote or "(not set — run `git remote add origin <url>` once the board repo is pushed)"
    (dest / ".research-board").write_text(
        f"root: {ROOT}\nid: {idea_id}\nsource: {source}\nremote: {remote}\n",
        encoding="utf-8",
    )
    (dest / "AGENTS.md").write_text(
        EXPERIMENT_AGENTS.format(
            idea_id=idea_id, title=title, source=source or "(unknown)",
            root=ROOT, remote=remote_line,
        ),
        encoding="utf-8",
    )
    if git_init:
        subprocess.run(["git", "init", "-q"], cwd=dest, check=True)
    print(f"exported {idea_id} -> {dest}")
    print("  IDEA.md          hypothesis, experiment, and feasibility (verbatim)")
    print("  AGENTS.md        how this repo reports status back to the board")
    print(f"  .research-board  pointer to {ROOT}")
    print("next: work in the repo; run the status command in AGENTS.md when the state changes")


def cmd_fetch(idea_id: str, to: str = "", remote: str = "",
              git_init: bool = False, force: bool = False) -> None:
    """Pull one idea into a working folder (default ./<id>), ready to build on."""
    dest = Path(to).expanduser() if to else Path.cwd() / idea_id
    if not force:
        if (dest / "IDEA.md").exists():
            raise SystemExit(f"{dest}/IDEA.md already exists; pass --force to overwrite")
        if (dest / "AGENTS.md").exists():
            raise SystemExit(
                f"{dest}/AGENTS.md already exists and is not from the board; "
                "pass --force or fetch into a subfolder"
            )
    cmd_export(idea_id, dest, remote, git_init)


def main() -> None:
    global ROOT, IDEAS, SOURCES
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None,
                   help="backlog folder containing ideas/ (default: current folder or script folder)")
    p.add_argument("--version", action="version", version=f"research-board {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    sub.add_parser("list")
    sub.add_parser("sources")
    sh = sub.add_parser("show")
    sh.add_argument("id")
    sh.add_argument("--json", action="store_true", help="emit parsed fields + body as JSON")
    us = sub.add_parser("use")
    us.add_argument("root", help="board folder to register as the global default")
    sub.add_parser("where")
    fe = sub.add_parser("fetch")
    fe.add_argument("id")
    fe.add_argument("--to", default="", help="target folder (default: ./<id>)")
    fe.add_argument("--remote", default="", help="board git remote URL for off-machine updates")
    fe.add_argument("--git", action="store_true", help="run `git init` in the target folder")
    fe.add_argument("--force", action="store_true", help="overwrite an existing IDEA.md")
    m = sub.add_parser("move")
    m.add_argument("id")
    m.add_argument("status", choices=STATUSES)
    st = sub.add_parser("status")
    st.add_argument("status", choices=STATUSES)
    pr = sub.add_parser("prompt")
    pr.add_argument("id", nargs="?", default="")
    psrc = sub.add_parser("prompt-source")
    psrc.add_argument("folder")
    ex = sub.add_parser("export")
    ex.add_argument("id")
    ex.add_argument("--to", required=True, help="experiment folder to create or populate")
    ex.add_argument("--remote", default="", help="board git remote URL for off-machine updates")
    ex.add_argument("--git", action="store_true", help="run `git init` in the new folder")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8765)
    ns = sub.add_parser("new-source")
    ns.add_argument("slug")
    ns.add_argument("--title", required=True)
    ns.add_argument("--short", default="")
    ns.add_argument("--kind", default="other",
                    choices=["paper", "blog", "feature", "docs", "repo", "talk", "dataset", "other"])
    ns.add_argument("--url", default="", help="canonical link for a blog, feature, docs, or repo")
    ns.add_argument("--author", default="")
    ns.add_argument("--date", default="")
    ns.add_argument("--local-dir", default="", help="folder of local artifacts (default: sources/<slug>)")
    ns.add_argument("--file", action="append", default=[], dest="files",
                    help="copy a local file into sources/<slug>/ (repeatable)")
    ns.add_argument("--arxiv", default="")
    ns.add_argument("--pdf-url", default="")
    ni = sub.add_parser("new-idea")
    ni.add_argument("id")
    ni.add_argument("--source", required=True)
    ni.add_argument("--title", required=True)
    ip = sub.add_parser("init")
    ip.add_argument("--title", required=True)
    ip.add_argument("--dir", default=".", help="empty folder to scaffold (default: current)")
    args = p.parse_args()
    if args.root:
        ROOT = Path(args.root).expanduser().resolve()
        IDEAS = ROOT / "ideas"
        SOURCES = ROOT / "sources"
    if args.cmd == "build":
        build()
    elif args.cmd == "list":
        cmd_list()
    elif args.cmd == "sources":
        cmd_sources()
    elif args.cmd == "show":
        cmd_show(args.id, args.json)
    elif args.cmd == "use":
        cmd_use(args.root)
    elif args.cmd == "where":
        cmd_where()
    elif args.cmd == "fetch":
        cmd_fetch(args.id, args.to, args.remote, args.git, args.force)
    elif args.cmd == "move":
        move(args.id, args.status)
        build()
    elif args.cmd == "status":
        cmd_status(args.status)
    elif args.cmd == "prompt":
        cmd_prompt(args.id)
    elif args.cmd == "prompt-source":
        cmd_prompt_source(args.folder)
    elif args.cmd == "export":
        cmd_export(args.id, Path(args.to), args.remote, args.git)
    elif args.cmd == "serve":
        cmd_serve(args.port)
    elif args.cmd == "new-source":
        new_source(args.slug, args.title, args.short, args.arxiv, args.pdf_url,
                   args.kind, args.url, args.author, args.date, args.local_dir, args.files)
        build()
    elif args.cmd == "new-idea":
        new_idea(args.id, args.source, args.title)
        build()
    elif args.cmd == "init":
        init_here(args.title, Path(args.dir).expanduser().resolve())


if __name__ == "__main__":
    main()
