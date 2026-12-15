"""Three-way merge of two machines' libraries. Pure functions, no file I/O.

base   = data/synced.jsonl   state at the last successful merge (common ancestor)
mine   = data/library.jsonl  this machine's authoritative state
theirs = papers.jsonl        the file you carried over from the other machine

Change detection compares content against base rather than trusting a counter
or a clock, so it is exact: a field that equals base was not edited here, and
one that differs was. Only when *both* sides changed the same field does the
timestamp get a say.

Two properties the whole design depends on:

  convergence  both machines, given the same three inputs, produce byte-identical
               output. Conflicts therefore fall back through three levels -
               timestamp, then status rank, then device id - so the answer never
               depends on which machine ran the merge.
  no implicit  a record missing from one side means "that side has not heard of
  deletion     it", never "that side deleted it". Deletion is only ever an
               explicit `dropped` tombstone, so editing Paper_Reading.txt on one
               machine cannot wipe papers on the other.
"""
from . import record


def _pick_side(mine, theirs):
    """Which side wins a genuine conflict. Deterministic on both machines."""
    tm, tt = record.parse_ts(mine.get("updated")), record.parse_ts(theirs.get("updated"))
    if tm != tt:
        return "mine" if tm > tt else "theirs"
    rm = record.STATUS_RANK.get(mine.get("status"), 0)
    rt = record.STATUS_RANK.get(theirs.get("status"), 0)
    if rm != rt:
        return "mine" if rm > rt else "theirs"
    # Last resort: any total order will do, as long as both machines agree.
    return "mine" if str(mine.get("device", "")) >= str(theirs.get("device", "")) else "theirs"


def _merge_meta(out, mine, theirs):
    """arXiv metadata is the same on both machines; a present value beats a blank.

    A tombstone is the exception: it is deliberately stripped to an id, so
    filling its blanks from the other side would reinstate the title and
    abstract the deletion just removed.
    """
    if out.get("status") == record.DROPPED:
        for f in record.META_FIELDS:
            out[f] = [] if f in ("authors", "categories") else ""
        return
    for f in record.META_FIELDS:
        a, b = mine.get(f), theirs.get(f)
        out[f] = a if a else b


def _merge_added(out, mine, theirs):
    """Keep the earliest date the paper was known - it only ever moves backwards."""
    vals = sorted(v for v in (mine.get("added"), theirs.get("added")) if v)
    out["added"] = vals[0] if vals else ""


def _merge_tags(out, base, mine, theirs, winner, conflicts, aid):
    """A hand-edited tag list is never overwritten by an automatic one.

    This rule sits outside the timestamp logic on purpose. Retagging runs on
    every sync and would otherwise stamp a fresh time on the automatic side and
    win, destroying deliberate manual work.
    """
    man_m = mine.get("tags_source") == "manual"
    man_t = theirs.get("tags_source") == "manual"

    if man_m != man_t:
        src = mine if man_m else theirs
        out["tags"] = list(src.get("tags") or [])
        out["tags_source"] = "manual"
        other = theirs if man_m else mine
        if list(other.get("tags") or []) != out["tags"]:
            conflicts.append({"arxiv_id": aid, "field": "tags",
                              "won": "manual", "reason": "manual beats auto"})
        return

    b = (base or {}).get("tags")
    changed_m = b is not None and list(mine.get("tags") or []) != list(b)
    changed_t = b is not None and list(theirs.get("tags") or []) != list(b)

    if b is None or (changed_m and changed_t):
        src = mine if winner == "mine" else theirs
        if list(mine.get("tags") or []) != list(theirs.get("tags") or []):
            conflicts.append({"arxiv_id": aid, "field": "tags", "won": winner,
                              "reason": "both edited"})
    elif changed_m:
        src = mine
    elif changed_t:
        src = theirs
    else:
        src = mine
    out["tags"] = list(src.get("tags") or [])
    out["tags_source"] = src.get("tags_source") or "auto"


def _merge_one(aid, base, mine, theirs, conflicts):
    out = record.blank(aid)
    winner = _pick_side(mine, theirs)

    # Status has to settle first: whether this record is a tombstone decides
    # how its metadata and tags are treated below.
    for f in record.HUMAN_FIELDS:
        if f in ("tags", "tags_source", "added"):
            continue           # handled after the status is known
        bv = (base or {}).get(f)
        mv, tv = mine.get(f), theirs.get(f)
        if mv == tv:
            out[f] = mv
            continue
        if base is None:
            out[f] = mv if winner == "mine" else tv
            conflicts.append({"arxiv_id": aid, "field": f, "won": winner,
                              "reason": "no common ancestor"})
            continue
        changed_m, changed_t = mv != bv, tv != bv
        if changed_m and changed_t:
            out[f] = mv if winner == "mine" else tv
            conflicts.append({"arxiv_id": aid, "field": f, "won": winner,
                              "reason": "both edited",
                              "mine": mv, "theirs": tv})
        elif changed_m:
            out[f] = mv
        elif changed_t:
            out[f] = tv
        else:
            out[f] = bv

    # Now that the status is known, the rest can respect it.
    _merge_added(out, mine, theirs)
    _merge_meta(out, mine, theirs)

    if out.get("status") != record.SAVED:
        # Only a paper in the reading list can be a side branch. Carrying the
        # flag onto a reject or a tombstone would store a value nothing reads,
        # which then reads as a difference in every later merge and diff.
        out["adjacent"] = False

    if out.get("status") == record.DROPPED:
        # A tombstone has nothing to tag. Running the manual-beats-auto rule on
        # one would stamp it manual and report a conflict over tags that will
        # never be rendered, on every future sync.
        out["tags"] = []
        out["tags_source"] = "auto"
    else:
        _merge_tags(out, base, mine, theirs, winner, conflicts, aid)

    # Bookkeeping follows the winning side so the next merge arbitrates from
    # the newer of the two timestamps, not from whichever ran last.
    src = mine if winner == "mine" else theirs
    out["updated"] = src.get("updated") or record.now()
    out["device"] = src.get("device") or ""

    # Derived tags are recomputed locally after the merge; carry mine so the
    # retag pass has something to compare against.
    for f in record.DERIVED_FIELDS:
        out[f] = ([] if out.get("status") == record.DROPPED
                  else list(mine.get(f) or theirs.get(f) or []))
    return out


def merge(base, mine, theirs):
    """Merge three {arxiv_id: record} maps. Returns (merged, report)."""
    base = base or {}
    mine = mine or {}
    theirs = theirs or {}

    merged, conflicts = {}, []
    added, updated, unchanged = [], [], []

    for aid in sorted(set(mine) | set(theirs)):
        m, t = mine.get(aid), theirs.get(aid)
        if m is None:
            merged[aid] = record.normalize(t)
            added.append(aid)
            continue
        if t is None:
            merged[aid] = record.normalize(m)   # not a deletion: they never saw it
            continue
        out = _merge_one(aid, base.get(aid), m, t, conflicts)
        merged[aid] = out
        if record.human_view(out) != record.human_view(m):
            updated.append(aid)
        else:
            unchanged.append(aid)

    counts = {}
    for r in merged.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1

    report = {
        "merged_at": record.now(),
        "device": record.device_id(),
        "total": len(merged),
        "incoming_new": added,
        "locally_updated": updated,
        "unchanged": len(unchanged),
        "conflicts": conflicts,
        "status_counts": counts,
    }
    return merged, report


def describe(report, limit=8):
    """Human-readable merge summary for the terminal."""
    lines = [
        f"  total {report['total']} papers "
        f"({', '.join(f'{k} {v}' for k, v in sorted(report['status_counts'].items()))})",
        f"  new from the other machine : {len(report['incoming_new'])}",
        f"  updated locally            : {len(report['locally_updated'])}",
        f"  conflicts resolved         : {len(report['conflicts'])}",
    ]
    for c in report["conflicts"][:limit]:
        lines.append(f"    {c['arxiv_id']}  {c['field']}: kept {c['won']} ({c['reason']})")
    if len(report["conflicts"]) > limit:
        lines.append(f"    ... {len(report['conflicts']) - limit} more "
                     f"(full report in data/last-merge.json)")
    return "\n".join(lines)
