"""Parse Paper_Reading.txt into structured records.

Expected block format:
    --- [36] 2026-01-08 22:25 | 张三 ---
    [https://arxiv.org/abs/2510.07773](https://arxiv.org/abs/2510.07773)
    <one-line Chinese summary>
    (已编辑)            <- optional noise line

See Paper_Reading.example.txt for a fuller sample.
"""
import re

from . import config
from .util import norm_id

HEADER = re.compile(r"^---\s*\[(\d+)\]\s*([\d-]+)\s+([\d:]+)\s*\|\s*(.*?)\s*---\s*$")
NOISE = re.compile(r"^\(已编辑\)$|^=+$|^\s*$")


def parse(path=None):
    """Return [{arxiv_id, url, note, date, author, idx}] in file order, de-duplicated."""
    path = path or config.HISTORY_TXT
    # utf-8-sig: the file is edited by hand on both machines, and a Windows
    # editor may add a BOM, which would otherwise end up inside the first
    # header line and stop it matching.
    text = path.read_text(encoding="utf-8-sig", errors="replace")

    blocks, cur = [], None
    for line in text.splitlines():
        m = HEADER.match(line)
        if m:
            if cur:
                blocks.append(cur)
            cur = {"idx": int(m.group(1)), "date": m.group(2), "time": m.group(3),
                   "author": m.group(4), "lines": []}
        elif cur is not None:
            cur["lines"].append(line)
    if cur:
        blocks.append(cur)

    out, seen = [], set()
    for b in blocks:
        aid, note_lines = None, []
        for line in b["lines"]:
            s = line.strip()
            if NOISE.match(s):
                continue
            got = norm_id(s) if ("arxiv.org/abs/" in s or s.startswith("arXiv:")) else None
            if got and aid is None:
                aid = got
                # a summary occasionally trails the link on the same line
                tail = re.sub(r"[\[\(]?https?://\S+[\]\)]?", " ", s).strip()
                if len(tail) > 10:
                    note_lines.append(tail)
            elif not got:
                note_lines.append(s)
        if not aid or aid in seen:
            continue
        seen.add(aid)
        out.append({
            "arxiv_id": aid,
            "url": f"https://arxiv.org/abs/{aid}",
            "note": " ".join(note_lines).strip(),
            "date": b["date"],
            "author": b["author"],
            "idx": b["idx"],
        })
    return out


def append_entry(rec, path=None):
    """Append an accepted paper back into Paper_Reading.txt using the same format."""
    path = path or config.HISTORY_TXT
    existing = parse(path)
    next_idx = max([e["idx"] for e in existing], default=0) + 1
    note = rec.get("note") or rec.get("title") or ""
    block = (
        f"\n--- [{next_idx}] {rec.get('date', '')} {rec.get('time', '00:00')} "
        f"| {rec.get('author', 'arxiv-tracker')} ---\n"
        f"[{rec['url']}]({rec['url']})\n{note}\n"
    )
    # newline="\n" so appending on Windows does not mix CRLF into a file whose
    # existing lines are LF.
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(block)
    return next_idx
