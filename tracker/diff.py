"""Read-only comparison of an exchange file against this machine's library.

Answers the question you have right after copying papers.jsonl from the other
machine: what is actually in this file, and what would folding it in do to what
I already have? Nothing here writes, fetches, or merges for real.

Why this is not just `sync --dry-run`:

  * `sync` absorbs Paper_Reading.txt first, and that step fetches metadata for
    any new txt entry - so it needs the network and it updates meta_cache.json.
    Reading a file you were handed should not do either.
  * a merge report is written from the merge's point of view (incoming_new,
    locally_updated, conflicts). What you want first is the file's own census -
    how many records, whose machine, how old - and an itemised account of the
    differences, deletions included.

The "would change" numbers come from calling the real merge.merge() on the same
three inputs rather than from re-deriving the rules here. A second
implementation of them would eventually disagree with the first, and a preview
that disagrees with the thing it previews is worse than no preview.

One asymmetry is worth stating plainly, because it is the most common wrong
expectation about this file: a paper that is in your library but absent from
the incoming file is NOT a deletion. It means that machine has never heard of
it. Deletion is only ever an explicit `dropped` tombstone. See merge.py.
"""
from . import merge, record

# Order matters: this is the order the terminal report lists them in, roughly
# most consequential first.
SECTIONS = (
    ("incoming_delete", "deleted over there (will be removed here)"),
    ("incoming_new", "new over there (will be added here)"),
    ("status_change", "decision changed over there"),
    ("field_change", "note or tags changed over there"),
    ("outgoing_delete", "deleted here (will travel over there)"),
    ("local_only", "only here (they have not seen it)"),
    ("incoming_tombstone_unknown", "tombstones for papers you never had"),
)


def _status_counts(recs):
    out = {}
    for r in recs.values():
        out[r.get("status", "")] = out.get(r.get("status", ""), 0) + 1
    return out


def _title(mine, theirs, aid):
    """A tombstone carries no title, so fall back to the live side, then the id."""
    for src in (mine, theirs):
        t = (src.get(aid) or {}).get("title")
        if t:
            return t
    return aid


def file_info(path, recs, header):
    return {
        "path": str(path),
        "name": path.name,
        "exists": path.exists(),
        "bytes": path.stat().st_size if path.exists() else 0,
        "records": len(recs),
        "status_counts": _status_counts(recs),
        "device": header.get("device") or "",
        "exported": header.get("exported") or "",
        "count_claimed": header.get("count"),
        "schema": header.get("schema"),
        "vocab_version": header.get("vocab_version") or "",
    }


#: Human-written fields this report itemises, with the empty value for each.
#: `decided` and `source` are left out on purpose - they differ between machines
#: as a matter of course (the same paper was decided at different moments), so
#: listing them would bury the note and tag edits that actually matter.
_WATCHED = {"note": "", "tags": []}


def _differs(m, t, f):
    return (m.get(f) or _WATCHED[f]) != (t.get(f) or _WATCHED[f])


def _classify(m, t):
    """Which section one id belongs in, or None when the two sides agree.

    Deliberately reported from the incoming file's point of view: you have just
    replaced that file and want to know what it brings.
    """
    if m is None:
        # They have it, we do not. A tombstone for a paper we never had is
        # separated out: it changes nothing here, and listing it as "new" would
        # suggest a paper is arriving when the opposite is true.
        if t.get("status") == record.DROPPED:
            return "incoming_tombstone_unknown"
        return "incoming_new"

    if t is None:
        if m.get("status") == record.DROPPED:
            return "outgoing_delete"
        return "local_only"

    ms, ts = m.get("status"), t.get("status")
    if ms != ts:
        if ts == record.DROPPED:
            return "incoming_delete"
        if ms == record.DROPPED:
            return "outgoing_delete"
        return "status_change"

    # Same status on both sides. A tombstone is stripped to its id, so there is
    # nothing left on it to compare.
    if ms == record.DROPPED:
        return None
    if any(_differs(m, t, f) for f in _WATCHED):
        return "field_change"
    return None


def compare(base, mine, theirs):
    """Classify every id across the three maps. Pure; no I/O.

    Returns {"sections": {name: [item, ...]}, "merge": {...}}. Each item carries
    enough to print a line without the caller going back to the records.
    """
    mine, theirs = mine or {}, theirs or {}
    sections = {name: [] for name, _ in SECTIONS}

    for aid in sorted(set(mine) | set(theirs)):
        m, t = mine.get(aid), theirs.get(aid)
        kind = _classify(m, t)
        if kind is None:
            continue
        item = {
            "arxiv_id": aid,
            "title": _title(mine, theirs, aid),
            "mine_status": (m or {}).get("status", ""),
            "their_status": (t or {}).get("status", ""),
        }
        if kind == "field_change":
            item["fields"] = [f for f in _WATCHED if _differs(m, t, f)]
        if kind in ("incoming_delete", "incoming_tombstone_unknown", "outgoing_delete"):
            src = t if kind != "outgoing_delete" else m
            item["reason"] = (src or {}).get("note", "")
        sections[kind].append(item)

    return {"sections": sections, "merge": _merge_preview(base, mine, theirs)}


def _merge_preview(base, mine, theirs):
    """What a real sync would do, computed by the real merge rather than guessed."""
    if not theirs:
        return None
    merged, report = merge.merge(base or {}, mine or {}, theirs)
    changed = sum(1 for aid, r in merged.items()
                  if record.human_view(r) != record.human_view((mine or {}).get(aid, {})))
    return {
        "total": report["total"],
        "incoming_new": len(report["incoming_new"]),
        "locally_updated": len(report["locally_updated"]),
        "conflicts": report["conflicts"],
        "status_counts": report["status_counts"],
        "changed": changed,
    }


def inspect():
    """Gather everything the `incoming` command reports. Reads three files."""
    from . import config, jsonl

    mine, my_header = jsonl.read(config.library_path())
    theirs, their_header = jsonl.read(config.exchange_path())
    base, base_header = jsonl.read(config.synced_path())

    out = {
        "exchange": file_info(config.exchange_path(), theirs, their_header),
        "library": file_info(config.library_path(), mine, my_header),
        "base": file_info(config.synced_path(), base, base_header),
        "device": record.device_id(),
    }
    out.update(compare(base, mine, theirs))

    # Is this file this machine's own snapshot, or one that was carried in? A
    # blank device means it predates the header, so it cannot be claimed either
    # way; saying "foreign" there would be a guess.
    their_device = their_header.get("device") or ""
    out["is_own_snapshot"] = bool(their_device) and their_device == out["device"]
    out["device_known"] = bool(their_device)
    # The header's own count vs the lines actually parsed: the one check that
    # catches a copy that was truncated in transit.
    claimed = their_header.get("count")
    out["truncated"] = (isinstance(claimed, int) and claimed != len(theirs))
    out["vocab_mismatch"] = bool(
        their_header.get("vocab_version") and my_header.get("vocab_version")
        and their_header["vocab_version"] != my_header["vocab_version"])
    return out
