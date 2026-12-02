"""Reading and writing the JSONL store, atomically and portably.

One record per line, sorted by arXiv id, with a header on the first line. The
line-per-record format is chosen so the file stays diffable and a single
corrupt line costs one paper rather than the whole library.

Windows specifics handled here, since this is the only module that touches
these files:

  * every read and write names its encoding - the default on a Chinese Windows
    install is cp936, which would mangle the Chinese notes
  * reads use utf-8-sig, so a BOM added by Notepad does not become part of the
    first field
  * writes use newline="\\n", so the files do not pick up CRLF and compare
    unequal across machines
  * os.replace is retried, because antivirus, cloud sync clients and editors
    all hold brief locks on Windows and the first attempt can lose the race
"""
import json
import time

from . import record
from .util import log

HEADER_KIND = "header"
_RETRIES = (0.1, 0.2, 0.4)


def _header(count=None, extra=None):
    h = {
        "_kind": HEADER_KIND,
        "schema": record.SCHEMA,
        "exported": record.now(),
        "device": record.device_id(),
    }
    if count is not None:
        h["count"] = count
    h.update(extra or {})
    return h


def write(path, recs, extra=None):
    """Write records deterministically, atomically, LF-terminated.

    Returns the bytes written. The temp file lands in the same directory so the
    replace stays on one filesystem and therefore stays atomic.
    """
    recs = sorted((record.normalize(r) for r in recs if (r.get("arxiv_id") or "").strip()),
                  key=lambda r: r["arxiv_id"])
    lines = [json.dumps(_header(len(recs), extra), ensure_ascii=False, sort_keys=True,
                        separators=(",", ":"))]
    lines += [record.dumps(r) for r in recs]
    body = "\n".join(lines) + "\n"

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    _replace(tmp, path)
    return len(body.encode("utf-8"))


def _replace(tmp, path):
    last = None
    for delay in (0,) + _RETRIES:
        if delay:
            time.sleep(delay)
        try:
            tmp.replace(path)
            return
        except PermissionError as e:   # Windows: the target is held open
            last = e
    try:
        tmp.unlink()
    except OSError:
        pass
    raise RuntimeError(
        f"could not write {path.name}: it may be open in another program "
        f"(editor, antivirus or a cloud sync client). Close it and retry. ({last})"
    )


def read(path):
    """Return ({arxiv_id: record}, header). Missing file -> ({}, {}).

    Bad lines are skipped with a warning rather than aborting: losing one paper
    to a truncated copy is recoverable, losing the library is not.
    """
    if not path.exists():
        return {}, {}
    recs, header, bad = {}, {}, 0
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as e:
        log(f"  warning: cannot read {path.name} ({e})")
        return {}, {}

    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            if bad <= 3:
                log(f"  warning: {path.name} line {n} is not valid JSON; skipped")
            continue
        if not isinstance(obj, dict):
            bad += 1
            continue
        if obj.get("_kind") == HEADER_KIND:
            header = obj
            continue
        aid = (obj.get("arxiv_id") or "").strip()
        if not aid:
            bad += 1
            continue
        recs[aid] = record.normalize(obj)
    if bad > 3:
        log(f"  warning: {bad} unreadable line(s) in {path.name} skipped in total")
    if header and header.get("schema", record.SCHEMA) > record.SCHEMA:
        log(f"  warning: {path.name} was written by a newer version "
            f"(schema {header['schema']} > {record.SCHEMA}); unknown fields are ignored")
    return recs, header
