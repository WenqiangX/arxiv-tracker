"""Weekly run: refresh history -> pull listings -> enrich -> rank -> queue."""
import datetime as dt

from . import arxiv_api, config, history, library, listing, record, store
from .ranker import Ranker
from .util import log


def ensure_meta(ids, label="papers", max_fetch=None):
    """Fill the metadata cache for `ids`, fetching only what is missing."""
    meta = store.load_meta()
    missing = [i for i in dict.fromkeys(ids) if i not in meta]
    if max_fetch is not None and len(missing) > max_fetch:
        log(f"  capping fetch at {max_fetch} of {len(missing)} missing {label}")
        missing = missing[:max_fetch]
    if not missing:
        log(f"  {label}: all {len(set(ids))} cached")
        return meta
    log(f"  {label}: fetching {len(missing)} missing of {len(set(ids))}")
    fetched = arxiv_api.fetch_metadata(missing)
    # Record misses so we do not re-query dead ids every week.
    for aid in missing:
        if aid not in fetched:
            fetched[aid] = {"arxiv_id": aid, "title": "", "abstract": "",
                            "categories": [], "missing": True,
                            "url": f"https://arxiv.org/abs/{aid}"}
    return store.update_meta(fetched)


def usable(meta, aid):
    r = meta.get(aid)
    return r if r and r.get("title") and not r.get("missing") else None


def build_positives(max_fetch=None):
    """The reading list, with English title and abstract for the ranker.

    Records in the JSONL store already carry their own metadata, so they are
    used directly and only ids seen nowhere else need a network lookup. That is
    what lets a freshly set up machine rank against the full history offline.
    """
    try:
        hist = history.parse()
    except OSError:
        hist = []
    store.save_history(hist)  # parsed history, for external use
    notes = {h["arxiv_id"]: h["note"] for h in hist}

    recs = library.load_records()
    pos_ids = sorted(store.positive_ids(hist))
    need = [a for a in pos_ids if not (recs.get(a) or {}).get("title")]
    meta = ensure_meta(need, "history papers", max_fetch) if need else store.load_meta()

    pos, missing = [], 0
    for aid in pos_ids:
        r = recs.get(aid)
        if r and r.get("title"):
            r = record.with_url(r)
        else:
            r = usable(meta, aid)
            if not r:
                missing += 1
                continue
            r = dict(r)
        r["note"] = notes.get(aid) or r.get("note") or ""
        pos.append(r)
    log(f"  positives: {len(pos)} usable"
        + (f" ({missing} without metadata)" if missing else ""))
    return pos, hist


def collect_candidates(days=None, categories=None, show=None, max_fetch=None):
    """Listing ids, minus anything already in the history or already judged."""
    listed = listing.fetch_all(categories, show)

    if days:
        cutoff = (dt.date.today() - dt.timedelta(days=days)).isoformat()
        before = len(listed)
        listed = {a: v for a, v in listed.items()
                  if not v["announced"] or v["announced"] >= cutoff}
        log(f"  date filter >= {cutoff}: {len(listed)} of {before}")

    # Tombstones count as judged too: a paper you deleted on purpose should not
    # come back round in next week's queue.
    known = store.positive_ids() | store.judged_ids()
    fresh = {a: v for a, v in listed.items() if a not in known}
    log(f"  {len(fresh)} unjudged of {len(listed)} listed")

    meta = ensure_meta(list(listed), "listing papers", max_fetch)

    cands, background = [], []
    for aid, info in listed.items():
        r = usable(meta, aid)
        if not r:
            continue
        r = dict(r)
        r["announced"] = info["announced"]
        r["listed_in"] = info["listed_in"]
        background.append(r)
        if aid in fresh:
            cands.append(r)
    return cands, background


def run(days=None, top=None, categories=None, show=None, max_fetch=None):
    top = top or config.DEFAULT_TOP
    log("1/4 reading history")
    pos, hist = build_positives(max_fetch)
    if not pos:
        raise RuntimeError("no usable history papers - check Paper_Reading.txt and network access")

    log("2/4 fetching arXiv listings")
    cands, background = collect_candidates(days, categories, show, max_fetch)
    if not cands:
        log("  nothing new to rank")
        store.save_candidates({"generated": dt.datetime.now().isoformat(timespec="seconds"),
                               "items": [], "stats": {"candidates": 0}})
        return []

    log("3/4 scoring")
    # Rejects carry their own metadata in the store, so the explicit negatives
    # survive a move to a machine with an empty cache.
    recs = library.load_records()
    meta = store.load_meta()
    negs = []
    for aid in sorted(store.negative_ids()):
        r = recs.get(aid)
        negs.append(record.with_url(r) if r and r.get("title") else usable(meta, aid))
    negs = [n for n in negs if n]
    pos_ids = {p["arxiv_id"] for p in pos}
    bg = [b for b in background if b["arxiv_id"] not in pos_ids]
    log(f"  {len(pos)} positives | {len(negs)} rejects | {len(bg)} background | {len(cands)} candidates")

    ranked = Ranker(pos, cands, negs, bg).rank()

    log("4/4 writing queue")
    items = ranked[:top]
    store.save_candidates({
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "params": {"days": days, "top": top,
                   "categories": categories or config.CATEGORIES},
        "stats": {"positives": len(pos), "rejects": len(negs),
                  "background": len(bg), "candidates": len(cands),
                  "queued": len(items)},
        # Full week's pool so a re-rank can promote papers below the cutoff and
        # still train against a realistic background.
        "pool_ids": [c["arxiv_id"] for c in cands],
        "bg_ids": [b["arxiv_id"] for b in bg],
        "items": items,
    })
    log(f"  queued top {len(items)} of {len(cands)}")
    return items
