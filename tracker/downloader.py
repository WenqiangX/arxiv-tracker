"""Download the PDFs of papers you kept, politely and resumably.

Standalone by design: nothing else in the tracker reads the PDFs, so this
module only ever reads the library and writes into pdfs/. Deleting that whole
directory costs nothing but time.

What gets downloaded
--------------------
Papers with status `saved`. A `rejected` paper and a `dropped` tombstone are
both skipped - they are decisions that you do not want this paper, and a
tombstone carries no metadata to download anyway.

A file already downloaded before you changed your mind is left alone. You said
you would clear those out yourself; `stale()` lists them so you can see which
they are without this module deleting anything.

Respecting arXiv
----------------
From https://arxiv.org/robots.txt:

    # Indiscriminate automated downloads from this site are not permitted
    User-agent: *
    Crawl-delay: 15
    Allow: /pdf

So: 15 seconds between requests (config.PDF_SLEEP), PDFs from arxiv.org/pdf,
and the project's real User-Agent rather than a browser's. `export.arxiv.org`
is `Disallow: /` - it serves the API, not PDFs, so it is never used here.

Resuming
--------
Two levels, because an interrupted 7-hour run has to pick up cleanly:

  within a file   a partial download is kept as <id>.pdf.part and continued
                  with `Range: bytes=N-`. `If-Range: <etag>` makes the server
                  send the whole file again instead of a continuation if the
                  paper was revised in the meantime, so bytes from two
                  different versions can never be spliced together.
  across a run    a paper counts as downloaded when <id>.pdf exists. No
                  completion list to go stale: the disk is the record.

A .part is only promoted to .pdf once the bytes are all there and the result
looks like a PDF (see `_verify`). Half a paper under a final name would be
indistinguishable from a complete one on the next run, and would stay broken.
"""
import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, library, record
from .util import UA, log

PART_SUFFIX = ".part"

# A complete PDF starts with %PDF- and ends with %%EOF (possibly followed by a
# newline or a little trailing whitespace). Checking both ends catches the
# common failure that matters: a truncated transfer that arrived with a
# plausible length.
_MAGIC = b"%PDF-"
_EOF = b"%%EOF"
_EOF_WINDOW = 2048


def _utcnow():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- selection

def _sort_key(rec):
    """Newest arXiv submission first, undated last."""
    return (0 if rec.get("published") else 1,
            _desc(rec.get("published") or ""),
            rec.get("arxiv_id", ""))


def _desc(s):
    """Invert an ISO date so a plain ascending sort yields newest-first."""
    return tuple(-int(p) for p in s.replace("-", " ").split()) if s else ()


def select(recs=None, tags=None, ids=None, directory=None, limit=None,
           include_adjacent=False):
    """Which papers to download, newest first.

    `ids` names papers explicitly and is the one path that will look past the
    reading list - but still not past a decision: a rejected or deleted paper
    named by id is reported as skipped rather than silently fetched.

    A side-branch paper (`adjacent`) is skipped the same way. It is still in the
    reading list, so this is not a decision being enforced - it is that you said
    the paper is off your current line of work, and a 24 MB PDF you will not
    open is the one concrete cost of keeping it around. `include_adjacent=True`
    fetches them anyway, for when you do want the batch.
    """
    recs = library.load_records() if recs is None else recs
    directory = directory or config.pdf_dir()

    wanted = None
    if ids:
        wanted = {i.strip() for i in ids if i and i.strip()}

    todo, skipped, done = [], [], []
    for aid, r in recs.items():
        if wanted is not None and aid not in wanted:
            continue
        status = r.get("status")
        if status != record.SAVED:
            if wanted is not None:
                skipped.append({"arxiv_id": aid, "reason": f"status is {status}"})
            continue
        if r.get("adjacent") and not include_adjacent:
            # Named explicitly, so say why nothing happened. Silently returning
            # an empty batch for an id you typed looks like a bug.
            if wanted is not None:
                skipped.append({"arxiv_id": aid,
                                "reason": "marked 旁支 (side branch); "
                                          "--include-adjacent fetches it anyway"})
            continue
        if tags:
            have = set(r.get("tags") or []) | set(r.get("tags_secondary") or [])
            if not have & set(tags):
                continue
        if existing_pdf(aid, directory):
            done.append(aid)
            continue
        todo.append(r)

    todo.sort(key=_sort_key)
    unknown = sorted(wanted - set(recs)) if wanted is not None else []
    if limit is not None:
        todo = todo[:limit]
    return {"todo": todo, "already": sorted(done),
            "skipped": sorted(skipped, key=lambda s: s["arxiv_id"]),
            "unknown": unknown}


def pdf_path(arxiv_id, directory=None, title=None):
    """Where a paper is stored: `<arxiv_id>-<title>.pdf`.

    The id comes first so the files sort by paper rather than by wording, and
    so the id can be read back off the name (see `id_of`). The title is there
    because a directory of bare ids is unreadable in a file browser, which is
    where these actually get opened.
    """
    name = _safe(arxiv_id)
    slug = _slug(title)
    if slug:
        name = f"{name}-{slug}"
    return (directory or config.pdf_dir()) / f"{name}.pdf"


def part_path(arxiv_id, directory=None):
    """A partial download, keyed on the id alone.

    Deliberately title-free: a resume has to find the partial file, and the
    title can change under it when arXiv metadata is refreshed. The final name
    gets the title at promotion time.
    """
    return (directory or config.pdf_dir()) / f"{_safe(arxiv_id)}.pdf{PART_SUFFIX}"


def existing_pdf(arxiv_id, directory=None):
    """Any downloaded file for this paper, whatever title it was saved under.

    This, not a constructed filename, is what decides "already downloaded".
    Otherwise re-titling a paper - an arXiv revision, a refreshed metadata
    cache - would change the expected name and fetch all 24 MB of it again.
    """
    directory = directory or config.pdf_dir()
    if not directory.exists():
        return None
    safe = _safe(arxiv_id)
    exact = directory / f"{safe}.pdf"
    if exact.exists():
        return exact
    for p in sorted(directory.glob(f"{glob_escape(safe)}-*.pdf")):
        return p
    return None


def glob_escape(s):
    """Quote the glob metacharacters an arXiv id can contain."""
    return s.replace("[", "[[]").replace("?", "[?]").replace("*", "[*]")


def id_of(path):
    """The arXiv id a downloaded file belongs to, read back off its name.

    Splitting on the first '-' works because `_safe` leaves an id as digits, a
    dot and underscores: new-style ids (2510.07773) contain no dash, and an
    old-style one (math/0211159) becomes math_0211159.
    """
    return path.name[:-4].split("-", 1)[0] if path.name.endswith(".pdf") else path.name


# Long enough to recognise a paper, short enough that id + title + suffix stays
# well inside the 255-byte name limit on macOS, Linux and Windows alike.
TITLE_MAX = 80

# Characters no filesystem in play here accepts in a name, plus the ones that
# make a path awkward to pass to a shell.
_BAD_CHARS = '<>:"/\\|?*'


def _slug(title):
    """A filename-safe fragment of a title, or "" if there is nothing usable."""
    t = " ".join((title or "").split())
    if not t:
        return ""
    out = []
    for ch in t:
        if ch in _BAD_CHARS or ord(ch) < 32:
            out.append(" ")
        else:
            out.append(ch)
    # Spaces rather than underscores would be legal, but a name with spaces has
    # to be quoted in every shell command you later run on it.
    s = "_".join("".join(out).split())
    if len(s) > TITLE_MAX:
        # Cut at a word boundary when one is close, so the truncation reads as
        # a shortened title rather than a corrupted one.
        s = s[:TITLE_MAX]
        cut = s.rfind("_")
        if cut >= TITLE_MAX * 0.6:
            s = s[:cut]
    # A trailing dot or space is silently dropped by Windows, which would make
    # the name we wrote differ from the name on disk.
    return s.strip("._ ")


def _safe(arxiv_id):
    """An arXiv id is digits, a dot and sometimes a slash (old style).

    Only the separator needs replacing, but the check is written as a filter
    rather than a substitution so an id from a hand-edited library file cannot
    walk out of the download directory.
    """
    keep = [c if (c.isalnum() or c in "._-") else "_" for c in (arxiv_id or "")]
    name = "".join(keep).lstrip(".")
    if not name:
        raise ValueError(f"unusable arxiv id: {arxiv_id!r}")
    return name


# ---------------------------------------------------------------- transport

_last_hit = [0.0]       # list, so the throttle is shared and patchable in tests


class Throttled(RuntimeError):
    """The server asked us to slow down. Carries how long it wants."""

    def __init__(self, msg, retry_after):
        super().__init__(msg)
        self.retry_after = retry_after


def _wait(sleep):
    """Hold the Crawl-delay since the previous request to arxiv.org."""
    gap = sleep - (time.monotonic() - _last_hit[0])
    if gap > 0:
        time.sleep(gap)


def _open(url, offset=0, etag=None, timeout=None):
    """GET, optionally resuming from `offset`. Returns the open response.

    No Accept-Encoding: a PDF is already compressed, and a gzipped response
    would make the byte offsets in a Range request meaningless.
    """
    headers = {"User-Agent": UA, "Accept": "application/pdf"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
        if etag:
            # Without this, a paper revised since the partial download would
            # continue from the old offset into the new file and splice two
            # versions together. With it the server sends 200 and the whole
            # file instead, which _download handles by restarting.
            headers["If-Range"] = etag
    req = urllib.request.Request(url, headers=headers)
    try:
        return urllib.request.urlopen(req, timeout=timeout or config.PDF_TIMEOUT)
    except urllib.error.HTTPError as e:
        if e.code in (429, 503):
            ra = e.headers.get("Retry-After") if e.headers else None
            try:
                wait = float(ra)
            except (TypeError, ValueError):
                wait = 60.0
            raise Throttled(f"HTTP {e.code} (rate limited)", wait) from e
        if e.code == 416:
            # Requested range not satisfiable: the .part is at least as long as
            # the file. Treat it as a corrupt partial and start over.
            raise RuntimeError("stale partial file (HTTP 416)") from e
        raise RuntimeError(f"HTTP {e.code} {e.reason}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise RuntimeError(str(e)) from e


def _expected_total(resp, offset):
    """Total size of the complete file, from Content-Range or Content-Length."""
    cr = resp.headers.get("Content-Range") or ""
    if "/" in cr:
        tail = cr.rsplit("/", 1)[1].strip()
        if tail.isdigit():
            return int(tail)
    cl = resp.headers.get("Content-Length")
    if cl and str(cl).isdigit():
        return int(cl) + (offset if resp.status == 206 else 0)
    return None


def _verify(path, expected):
    """Is this a whole PDF? Returns (ok, reason).

    Size alone is not enough: an error page or a connection cut at a plausible
    boundary both produce a file. The magic bytes and the trailing %%EOF are
    what distinguish a usable paper from a plausible-looking fragment.
    """
    try:
        size = path.stat().st_size
    except OSError as e:
        return False, f"unreadable ({e})"
    if not size:
        return False, "empty"
    if expected is not None and size != expected:
        return False, f"{size} of {expected} bytes"
    with path.open("rb") as f:
        if f.read(len(_MAGIC)) != _MAGIC:
            return False, "not a PDF (bad magic bytes)"
        f.seek(max(0, size - _EOF_WINDOW))
        if _EOF not in f.read():
            return False, "truncated (no %%EOF)"
    return True, ""


# ---------------------------------------------------------------- one paper

CHUNK = 262144


def fetch_one(arxiv_id, directory=None, sleep=None, etag=None, timeout=None,
              title=None):
    """Download one PDF, resuming a .part if there is one.

    Returns {"status": ..., ...} where status is one of:
      "done"    the file is now on disk under its final name
      "exists"  it already was
      "failed"  something went wrong; any bytes gained are kept in the .part

    Never raises for a transport problem - a 7-hour batch should not die on one
    paper. Throttled is the exception: the caller has to honour it.
    """
    directory = directory or config.pdf_dir()
    sleep = config.PDF_SLEEP if sleep is None else sleep
    part = part_path(arxiv_id, directory)

    have = existing_pdf(arxiv_id, directory)
    if have:
        return {"arxiv_id": arxiv_id, "status": "exists",
                "bytes": have.stat().st_size, "path": str(have)}
    final = pdf_path(arxiv_id, directory, title)

    directory.mkdir(parents=True, exist_ok=True)
    offset = part.stat().st_size if part.exists() else 0
    url = config.PDF_URL.format(arxiv_id=urllib.parse.quote(arxiv_id, safe="./"))

    _wait(sleep)
    try:
        resp = _open(url, offset=offset, etag=etag if offset else None, timeout=timeout)
    except RuntimeError as e:
        _last_hit[0] = time.monotonic()
        if "416" in str(e) and part.exists():
            # The partial is unusable. Drop it so the next attempt starts clean
            # rather than failing the same way for ever.
            part.unlink(missing_ok=True)
        if isinstance(e, Throttled):
            raise
        return {"arxiv_id": arxiv_id, "status": "failed", "error": str(e),
                "resumed_from": offset}

    try:
        # 206 continues the .part; 200 means the server ignored the Range (or
        # If-Range failed because the paper was revised), so start over.
        resuming = resp.status == 206 and offset > 0
        total = _expected_total(resp, offset)
        new_etag = resp.headers.get("ETag") or ""
        if offset and not resuming:
            log(f"    server sent the whole file; restarting {arxiv_id} from 0")
            offset = 0
        mode = "ab" if resuming else "wb"
        got = offset
        try:
            with part.open(mode) as f:
                while True:
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            # The bytes already written stay in the .part and the next run
            # continues from there, which is the whole point of the .part.
            return {"arxiv_id": arxiv_id, "status": "failed", "error": str(e),
                    "bytes": got, "resumed_from": offset}
    finally:
        resp.close()
        _last_hit[0] = time.monotonic()

    ok, why = _verify(part, total)
    if not ok:
        # A short file is kept so the next run can resume it. Anything else is
        # cleared, because resuming it would never terminate: the bytes we have
        # are already all the bytes there are, so every retry would re-verify
        # the same bad file and fail the same way. Starting over at least has a
        # chance - a transfer can be corrupted once and succeed the next time.
        complete = total is not None and got >= total
        if "magic" in why or complete or total is None:
            part.unlink(missing_ok=True)
            why += "; discarded, the next run starts over"
        return {"arxiv_id": arxiv_id, "status": "failed", "error": why,
                "bytes": got, "resumed_from": offset}

    from .jsonl import _replace          # same retrying atomic replace
    _replace(part, final)
    return {"arxiv_id": arxiv_id, "status": "done", "bytes": got,
            "resumed_from": offset, "etag": new_etag,
            "resumed": bool(resuming), "path": str(final),
            "filename": final.name}


# ---------------------------------------------------------------- the index

def load_index(directory=None):
    """Advisory bookkeeping. Never consulted to decide if a paper is downloaded."""
    path = config.pdf_index_path(directory)
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError) as e:
        log(f"  note: ignoring unreadable {path.name} ({e})")
        return {}
    return obj.get("papers", {}) if isinstance(obj, dict) else {}


def save_index(entries, directory=None):
    from .store import write_json
    write_json(config.pdf_index_path(directory),
               {"updated": _utcnow(), "papers": entries})


# ---------------------------------------------------------------- the batch

def run(tags=None, ids=None, directory=None, sleep=None, limit=None,
        on_event=None, include_adjacent=False):
    """Download every selected paper, one at a time, pausing between requests.

    Serial and slow on purpose: at Crawl-delay 15 there is no value in
    concurrency, and a single connection is the politest shape this can take.

    KeyboardInterrupt is left to propagate. The CLI turns it into exit code 130,
    and the current .part survives for the next run to continue.
    """
    directory = directory or config.pdf_dir()
    sleep = config.PDF_SLEEP if sleep is None else sleep
    sel = select(tags=tags, ids=ids, directory=directory, limit=limit,
                 include_adjacent=include_adjacent)
    index = load_index(directory)

    done, failed, consecutive = [], [], 0
    for n, rec in enumerate(sel["todo"], 1):
        aid = rec["arxiv_id"]
        if on_event:
            on_event("start", {"arxiv_id": aid, "n": n, "total": len(sel["todo"]),
                               "title": rec.get("title", "")})
        title = rec.get("title", "")
        try:
            res = fetch_one(aid, directory=directory, sleep=sleep, title=title,
                            etag=(index.get(aid) or {}).get("etag"))
        except Throttled as t:
            # Honour the server's own number rather than our interval, then
            # retry this same paper once before counting it as a failure.
            log(f"    {t}; waiting {t.retry_after:.0f}s as asked")
            time.sleep(t.retry_after)
            try:
                res = fetch_one(aid, directory=directory, sleep=sleep, title=title,
                                etag=(index.get(aid) or {}).get("etag"))
            except Throttled as t2:
                res = {"arxiv_id": aid, "status": "failed", "error": str(t2)}

        if res["status"] in ("done", "exists"):
            consecutive = 0
            done.append(res)
            index[aid] = {"bytes": res.get("bytes", 0), "etag": res.get("etag", ""),
                          "file": res.get("filename", ""), "downloaded": _utcnow()}
            save_index(index, directory)
        else:
            consecutive += 1
            failed.append(res)
        if on_event:
            on_event("end", dict(res, n=n, total=len(sel["todo"]),
                                 title=rec.get("title", "")))

        if consecutive >= config.PDF_MAX_FAILURES:
            log(f"  stopping: {consecutive} failures in a row. Check your network "
                f"or whether arxiv.org is rate limiting, then run it again - "
                f"finished papers are not re-downloaded.")
            break

    return {"done": done, "failed": failed, "already": sel["already"],
            "skipped": sel["skipped"], "unknown": sel["unknown"],
            "selected": len(sel["todo"]), "directory": str(directory)}


# ---------------------------------------------------------------- reporting

def status(recs=None, directory=None):
    """Counts for the `--status` view, plus any leftover partial downloads."""
    recs = library.load_records() if recs is None else recs
    directory = directory or config.pdf_dir()
    saved = {a for a, r in recs.items() if r.get("status") == record.SAVED}
    # Side branches are in the reading list but are not going to be fetched, so
    # counting them in `pending` would promise a batch that never runs and leave
    # the number stuck at a non-zero value for ever.
    adjacent = {a for a in saved if recs[a].get("adjacent")}
    saved -= adjacent

    # Keyed on the id read back off each filename, so the counts do not depend
    # on the title a file happens to carry.
    have = {id_of(p) for p in directory.glob("*.pdf")} if directory.exists() else set()
    parts = sorted(p.name for p in directory.glob(f"*.pdf{PART_SUFFIX}")) \
        if directory.exists() else []
    part_bytes = sum((directory / p).stat().st_size for p in parts)
    total_bytes = sum(p.stat().st_size for p in directory.glob("*.pdf")) \
        if directory.exists() else 0

    return {
        "directory": str(directory),
        "exists": directory.exists(),
        "saved": len(saved),
        "downloaded": len(saved & have),
        "pending": len(saved - have),
        "bytes": total_bytes,
        "files": len(have),
        "partials": parts,
        "partial_bytes": part_bytes,
        "adjacent": len(adjacent),
        "adjacent_downloaded": len(adjacent & have),
        # `stale` means "the paper no longer wants to be on disk". A side branch
        # is still in the reading list, so a PDF already fetched for one is not
        # stale - it just will not be fetched again. Hence `| adjacent` here,
        # undoing the subtraction above for this count only.
        "stale": len(have - (saved | adjacent)),
    }


def rename_existing(recs=None, directory=None, dry_run=False):
    """Bring already-downloaded files onto the `<id>-<title>.pdf` scheme.

    For files downloaded before the title was part of the name, and for any
    whose paper has since been re-titled. Only ever renames - the id is read
    from the old name, so a file whose paper is no longer in the library keeps
    the name it has rather than losing its id to a blank title.
    """
    recs = library.load_records() if recs is None else recs
    directory = directory or config.pdf_dir()
    if not directory.exists():
        return []
    planned = []
    for p in sorted(directory.glob("*.pdf")):
        aid = id_of(p)
        r = recs.get(aid)
        if not r or not r.get("title"):
            continue
        target = pdf_path(aid, directory, r["title"])
        if target.name == p.name:
            continue
        if target.exists():
            # Two files for one paper. Leave both alone and say so: picking one
            # would silently discard a download.
            planned.append({"arxiv_id": aid, "from": p.name, "to": target.name,
                            "done": False, "error": "target already exists"})
            continue
        if not dry_run:
            p.rename(target)
        planned.append({"arxiv_id": aid, "from": p.name, "to": target.name,
                        "done": not dry_run, "error": ""})
    if planned and not dry_run:
        # The index records the filename for display, so keep it in step.
        index = load_index(directory)
        for row in planned:
            if row["done"] and row["arxiv_id"] in index:
                index[row["arxiv_id"]]["file"] = row["to"]
        save_index(index, directory)
    return planned


def stale(recs=None, directory=None):
    """Files on disk whose paper is now rejected or deleted. Read-only.

    Listed, never removed: you said you would clear these out yourself, and a
    downloader that deletes papers you already have is not a downloader.
    """
    recs = library.load_records() if recs is None else recs
    directory = directory or config.pdf_dir()
    if not directory.exists():
        return []
    out = []
    for p in sorted(directory.glob("*.pdf")):
        aid = id_of(p)
        r = recs.get(aid)
        st = (r or {}).get("status")
        if st == record.SAVED:
            continue
        out.append({"arxiv_id": aid, "path": str(p), "filename": p.name,
                    "bytes": p.stat().st_size,
                    "status": st or "not in the library",
                    "title": (r or {}).get("title", "")})
    return out
