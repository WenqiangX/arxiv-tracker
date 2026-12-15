"""The canonical store: data/library.jsonl, plus sync across two machines.

One record per paper, holding everything in one place - arXiv metadata, the
submission date, your Chinese note, the tags, and the accept/reject decision.
That last part is the change from the old layout: decisions used to live in
labels.json, which meant a paper had two homes and neither file could be
synced on its own.

Three files, same format:

  papers.jsonl         the exchange file. Copy this between machines.
  data/library.jsonl   this machine's authority. Never hand-replaced.
  data/synced.jsonl    the last merge's snapshot - the common ancestor.

Reconciliation rules:

  new in the txt            -> added to the library
  removed from the txt      -> kept. The txt is an input channel, not the
                               authority on scope; it does not travel between
                               machines, so following its deletions would read
                               "still present over there" as "deleted here".
  note edited in the txt    -> the txt wins
  tags edited by hand       -> never overwritten, not by a retag and not by a merge
  deleted on purpose        -> `drop()` writes a tombstone, which does travel
"""
import datetime as dt

from . import arxiv_api, config, history, jsonl, merge, record, store, tagger, vocab
from .util import log

SCHEMA = record.SCHEMA


# ---------- load / save ----------

def load_records():
    """{arxiv_id: record} from this machine's authoritative file."""
    recs, _ = jsonl.read(config.library_path())
    return recs


def save_records(recs, also_exchange=True):
    """Persist locally and refresh the exchange file so it is always ready to copy.

    Both files carry the vocabulary version, so a sync can tell you the two
    machines disagree on the tag set instead of silently producing tags the
    other side cannot reproduce.
    """
    extra = {"vocab_version": vocab_version()}
    jsonl.write(config.library_path(), recs.values(), extra=extra)
    if also_exchange:
        jsonl.write(config.exchange_path(), recs.values(), extra=extra)


def load(lib=None):
    """Legacy-shaped view: {"schema", "updated", "papers"} of visible papers.

    Keeps the callers in server.py and cli.py working unchanged. Only `saved`
    papers are exposed - rejects and tombstones are decisions, not reading list
    entries, and nothing that renders should see them.

    A side-branch paper (`adjacent`) IS exposed, flag and all. That is what
    keeps it in the tag cloud and in the trend windows, which both read the
    library through this one gate. Sinking it in the listing and skipping its
    PDF are decisions for the renderer and the downloader, which read the flag
    themselves; filtering it out here would take it out of the trends too.
    """
    if lib is not None:
        return lib
    recs = load_records()
    papers = {a: record.with_url(r) for a, r in recs.items()
              if r.get("status") == record.SAVED}
    path = config.library_path()
    updated = None
    if path.exists():
        updated = dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
    return {"schema": SCHEMA, "updated": updated, "papers": papers}


def save(lib):
    """Write back a legacy-shaped dict, preserving records it does not show.

    The UI hands back only the visible papers, so the rejects and tombstones
    already on disk have to be carried over rather than dropped.
    """
    recs = load_records()
    for aid, p in lib.get("papers", {}).items():
        merged = dict(recs.get(aid) or record.blank(aid))
        for f in record.FIELDS:
            if f in p:
                merged[f] = p[f]
        merged["status"] = record.SAVED
        recs[aid] = record.normalize(merged)
    save_records(recs)
    return lib


def papers(lib=None):
    return list(load(lib)["papers"].values())


# ---------- tagging ----------

def _apply_tags(rec, meta=None):
    """Refresh auto tags while preserving anything hand-edited."""
    title = (meta or rec).get("title", "") or ""
    abstract = (meta or rec).get("abstract", "") or ""
    primary = tagger.pick(title, abstract)
    scores = tagger.score_tags(title, abstract)
    secondary = sorted(n for n, s in scores.items()
                       if s >= vocab.MIN_SCORE and n not in primary)

    old_auto = rec.get("tags_auto")
    hand_edited = (
        rec.get("tags_source") == "manual"
        or (old_auto not in (None, []) and list(rec.get("tags") or []) != list(old_auto))
    )
    rec["tags_auto"] = primary
    rec["tags_secondary"] = secondary
    if hand_edited:
        rec["tags_source"] = "manual"
        if not rec.get("tags"):
            rec["tags"] = primary
    else:
        rec["tags"] = primary
        rec["tags_source"] = "auto"
    return rec


def retag(recs, force=False):
    """Recompute derived tags locally. Returns the ids whose tags changed.

    Always run after a merge: tags_auto/tags_secondary are a pure function of
    vocab.py, so they are recomputed rather than merged, and the two machines
    can run different vocabulary versions without contaminating each other.
    """
    changed = []
    for aid, r in recs.items():
        if not r.get("title"):
            continue
        before = list(r.get("tags") or [])
        if force or not r.get("tags") or not r.get("tags_auto"):
            _apply_tags(r)
            if list(r.get("tags") or []) != before:
                changed.append(aid)
    return changed


# ---------- absorbing Paper_Reading.txt ----------

def _absorb_txt(recs, max_fetch=None):
    """Fold new txt entries in, and let the txt win on notes.

    Deletions in the txt are deliberately ignored - see the module docstring.
    """
    try:
        entries = history.parse()
    except OSError as e:
        log(f"  note: cannot read {config.HISTORY_TXT.name} ({e}); skipping txt import")
        return [], []

    txt = {e["arxiv_id"]: e for e in entries}
    need = [a for a in txt if a not in recs]
    meta = store.load_meta()
    missing = [a for a in need if not meta.get(a, {}).get("title")]
    if missing:
        if max_fetch is not None:
            missing = missing[:max_fetch]
        log(f"  fetching metadata for {len(missing)} new paper(s) from the txt")
        try:
            meta = store.update_meta(arxiv_api.fetch_metadata(missing))
        except RuntimeError as e:
            log(f"  warning: metadata fetch failed ({e}); those papers are deferred")

    added, noted = [], []
    for aid, e in sorted(txt.items()):
        if aid in recs:
            r = recs[aid]
            # The txt is the authority on notes, but only for papers still in
            # the reading list. On a reject the note is the reason you gave,
            # and on a tombstone it is why you deleted it; letting a stale txt
            # line overwrite either would destroy the record of the decision
            # and bump its timestamp, which the merge then reads as a fresh
            # edit on this machine.
            if r.get("status") == record.SAVED and r.get("note") != e["note"]:
                r["note"] = e["note"]
                record.touch(r)
                noted.append(aid)
            if not r.get("source"):
                r["source"] = "txt"
            # A reject is NOT reversed by the paper's presence in the txt. This
            # pass cannot tell a line pasted in just now from one that has been
            # there for a year, and almost every paper you reject in the UI is
            # already in the txt - treating that as a reversal would make
            # rejecting such a paper impossible, since the next sync would undo
            # it. To un-reject, accept it in the UI.
            continue
        m = meta.get(aid)
        if not m or not m.get("title"):
            continue
        rec = record.from_meta(aid, m, status=record.SAVED, note=e["note"],
                               added=e["date"], decided=record.now(), source="txt")
        _apply_tags(rec)
        recs[aid] = rec
        added.append(aid)
    deferred = [a for a in need if a not in recs]
    if deferred:
        log(f"  {len(deferred)} txt paper(s) still have no metadata; "
            f"they will be picked up on the next sync")
    return added, noted


# ---------- sync ----------

def sync(retag_all=False, max_fetch=None, dry_run=False):
    """Absorb the txt, merge the exchange file, retag, write all three files.

    The retag keyword is spelled `retag_all` rather than `retag` on purpose:
    a parameter named `retag` would shadow the module-level retag() function
    this very body calls.
    """
    mine = load_records()
    before = {a: record.human_view(r) for a, r in mine.items()}

    txt_added, txt_noted = _absorb_txt(mine, max_fetch)

    base, _ = jsonl.read(config.synced_path())
    theirs, their_header = jsonl.read(config.exchange_path())

    exchange_is_foreign = bool(theirs) and their_header.get("device") not in (
        None, "", record.device_id())

    if theirs:
        merged, report = merge.merge(base, mine, theirs)
    else:
        merged, report = mine, {
            "merged_at": record.now(), "device": record.device_id(),
            "total": len(mine), "incoming_new": [], "locally_updated": [],
            "unchanged": len(mine), "conflicts": [],
            "status_counts": _status_counts(mine),
        }

    retagged = retag(merged, force=retag_all)

    report.update({
        "txt_added": txt_added,
        "txt_notes_updated": sorted(set(txt_noted)),
        "retagged": retagged,
        "exchange_from_other_machine": exchange_is_foreign,
        "vocab_version": vocab_version(),
        "dry_run": bool(dry_run),
    })
    if their_header.get("vocab_version") and their_header["vocab_version"] != vocab_version():
        report["vocab_mismatch"] = True
        log("  note: the other machine's tag vocabulary differs from this one; "
            "tags were recomputed locally")

    changed = sorted(a for a, v in ((a, record.human_view(r)) for a, r in merged.items())
                     if before.get(a) != v)
    report["changed_total"] = len(changed)

    # Tombstones are reported explicitly because they are the one status whose
    # effect is entirely indirect: nothing renders them, but they count as
    # rejects everywhere a decision is read (the review queue, the re-rank, the
    # ranker's explicit negatives). Without a line in the report you cannot tell
    # from a sync whether a deletion took effect.
    report["tombstones"] = sum(1 for r in merged.values()
                               if r.get("status") == record.DROPPED)

    if dry_run:
        report["would_write"] = len(merged)
        return report

    save_records(merged)
    # The merge result becomes the next common ancestor. Writing it only after
    # the library and the exchange file have landed means a crash mid-sync
    # leaves an older base, which re-merges harmlessly, rather than a newer one
    # that would mistake unmerged edits for agreed state.
    jsonl.write(config.synced_path(), merged.values(),
                extra={"vocab_version": vocab_version()})
    store.write_json(config.merge_report_path(), report)

    log(f"  library: {len(merged)} records "
        f"(+{len(txt_added)} from txt, +{len(report['incoming_new'])} incoming, "
        f"{len(retagged)} retagged, {len(report['conflicts'])} conflicts)")
    return report


def _status_counts(recs):
    out = {}
    for r in recs.values():
        out[r["status"]] = out.get(r["status"], 0) + 1
    return out


def vocab_version():
    """A short hash of the controlled vocabulary.

    Lets a sync notice that the two machines disagree on the tag set and say so,
    instead of silently producing tags the other side cannot reproduce.
    """
    import hashlib
    blob = "\n".join(sorted(vocab.all_tag_names()))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def export_snapshot():
    """Refresh papers.jsonl from the local library, without merging."""
    recs = load_records()
    size = jsonl.write(config.exchange_path(), recs.values(),
                       extra={"vocab_version": vocab_version()})
    return {"records": len(recs), "bytes": size, "path": str(config.exchange_path())}


# ---------- explicit deletion ----------

def drop(arxiv_id, reason=""):
    """Write a tombstone so the deletion travels to the other machine.

    The metadata is cleared: a tombstone only has to say "this id is gone", and
    keeping the abstract would bloat the exchange file with text nothing renders.
    """
    recs = load_records()
    r = recs.get(arxiv_id)
    if r is None:
        return None
    was = r.get("status")
    tomb = record.blank(arxiv_id)
    tomb.update({
        "status": record.DROPPED,
        "added": r.get("added", ""),
        "source": r.get("source", ""),
        "note": reason or "",
        "decided": record.now(),
    })
    record.touch(tomb)
    recs[arxiv_id] = tomb
    save_records(recs)
    return {"arxiv_id": arxiv_id, "was": was}


def set_adjacent(arxiv_id, flag=True):
    """Mark a paper as a side branch - 旁支 - or clear the mark.

    Interesting, but not on the line of work you are on now. This is not a
    decision about the paper: the status stays `saved`, so it stays in the
    reading list, keeps counting in the tag cloud and the trend windows, and
    stays a positive example for the ranker. What it changes is that the library
    listing sinks it to the bottom and the downloader skips its PDF.

    Returns None when the id is unknown, so the caller can answer 404 rather
    than inventing a record for a paper nobody has.
    """
    recs = load_records()
    r = recs.get(arxiv_id)
    if r is None:
        return None
    flag = bool(flag)
    if r.get("status") != record.SAVED:
        # Setting it on a reject or a tombstone would store a value nothing
        # reads. Report the refusal rather than succeeding silently.
        return {"arxiv_id": arxiv_id, "adjacent": False, "changed": False,
                "status": r.get("status"), "refused": "not in the reading list"}
    if bool(r.get("adjacent")) == flag:
        # Nothing to do. Returning early matters: touch() would otherwise stamp
        # a fresh timestamp, which the next merge reads as an edit on this
        # machine and could use to win a conflict it should have lost.
        return {"arxiv_id": arxiv_id, "adjacent": flag, "changed": False,
                "status": r.get("status")}
    r = dict(r)
    r["adjacent"] = flag
    record.touch(r)
    recs[arxiv_id] = record.normalize(r)
    save_records(recs)
    return {"arxiv_id": arxiv_id, "adjacent": flag, "changed": True,
            "status": recs[arxiv_id]["status"]}


def set_status(arxiv_id, status, note=None, meta=None, source="ui"):
    """Record a decision, copying metadata in so the record stands alone.

    Self-containment is what lets the other machine render everything with no
    network and no metadata cache: the record carries its own title, abstract,
    authors and submission date.
    """
    if status not in record.STATUSES:
        raise ValueError(f"status must be one of {record.STATUSES}")
    recs = load_records()
    r = recs.get(arxiv_id)
    if r is None:
        m = meta if meta is not None else store.load_meta().get(arxiv_id, {})
        r = record.from_meta(arxiv_id, m, source=source)
        r["added"] = dt.date.today().isoformat()
    else:
        r = dict(r)
        if meta:
            for f in record.META_FIELDS:
                src = "updated" if f == "revised" else f
                if not r.get(f) and meta.get(src):
                    r[f] = meta[src]
    r["status"] = status
    r["decided"] = record.now()
    if note is not None:
        r["note"] = note
    if status == record.SAVED and r.get("title"):
        _apply_tags(r)
    record.touch(r)
    recs[arxiv_id] = record.normalize(r)
    save_records(recs)
    return recs[arxiv_id]


# ---------- queries ----------

def ids_with_status(status, recs=None):
    recs = load_records() if recs is None else recs
    return {a for a, r in recs.items() if r.get("status") == status}


def tag_index(lib=None, include_secondary=True):
    """{tag: [arxiv_id, ...]} across the library."""
    idx = {}
    for p in papers(lib):
        tags = list(p.get("tags") or [])
        if include_secondary:
            tags += list(p.get("tags_secondary") or [])
        for t in dict.fromkeys(tags):
            idx.setdefault(t, []).append(p["arxiv_id"])
    return idx
