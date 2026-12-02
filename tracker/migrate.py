"""One-off migration from the old three-file layout to the JSONL store.

Source of truth for the old layout:

  data/library.json    the reading list, with tags and Chinese notes
  data/labels.json     accept / reject decisions made in the UI
  data/meta_cache.json English metadata, used to fill in the rejects

Rejects have to come along. They are 680 of the 2017 records here, and without
them the other machine would re-surface every paper already turned down - the
classifier would also lose its explicit negatives, which carry four times the
weight of a background paper.

Nothing is deleted: the old files stay where they are, so this is reversible by
removing data/library.jsonl.
"""
import datetime as dt
import json

from . import config, jsonl, library, record, store
from .util import log


def _read(path):
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8-sig")) or {}
    except (json.JSONDecodeError, OSError) as e:
        log(f"  warning: cannot read {path.name} ({e})")
        return {}


def _naive_to_utc(ts):
    """Old timestamps are naive local time; read them as such."""
    return record.parse_ts(ts).isoformat(timespec="seconds") if ts else record.now()


def plan():
    """What a migration would produce, without writing anything."""
    old_lib = _read(config.LIBRARY_JSON).get("papers", {})
    labels = _read(config.LABELS_JSON)
    accepts = {a for a, v in labels.items() if v.get("label") == "accept"}
    rejects = {a for a, v in labels.items() if v.get("label") == "reject"}
    return {
        "library_json": len(old_lib),
        "accepts": len(accepts),
        "rejects": len(rejects),
        "expected_records": len(set(old_lib) | accepts | rejects),
        "already_migrated": config.library_path().exists(),
    }


def run(force=False):
    """Build data/library.jsonl, data/synced.jsonl and papers.jsonl."""
    target = config.library_path()
    if target.exists() and not force:
        raise RuntimeError(
            f"{target.name} already exists. Migration is a one-off; "
            f"pass --force to rebuild it from the old JSON files "
            f"(local JSONL-only edits would be lost)."
        )

    old_lib = _read(config.LIBRARY_JSON).get("papers", {})
    labels = _read(config.LABELS_JSON)
    meta = store.load_meta()
    device = record.device_id()
    today = dt.date.today().isoformat()

    recs = {}

    # 1. The reading list. These keep their tags, including any hand edits.
    for aid, p in old_lib.items():
        rec = record.normalize({
            "arxiv_id": aid,
            "status": record.SAVED,
            "note": p.get("note", ""),
            "added": p.get("added", "") or today,
            "decided": _naive_to_utc(p.get("added")),
            "source": "txt" if p.get("in_txt") else "ui",
            "title": p.get("title", ""),
            "abstract": p.get("abstract", ""),
            "authors": p.get("authors", []),
            "primary": p.get("primary", ""),
            "categories": p.get("categories", []),
            "published": p.get("published", ""),
            "revised": p.get("revised", ""),
            "comment": p.get("comment", ""),
            "tags": p.get("tags", []),
            "tags_auto": p.get("tags_auto", []),
            "tags_secondary": p.get("tags_secondary", []),
            "tags_source": p.get("tags_source", "auto"),
            "updated": _naive_to_utc(p.get("added")),
            "device": device,
        })
        recs[aid] = rec

    # 2. The decisions. Accepts of papers already in the list only contribute
    #    their timestamp; rejects become records in their own right.
    stats = {"saved": len(recs), "rejected": 0, "accept_only": 0, "no_metadata": []}
    for aid, v in labels.items():
        label = v.get("label")
        ts = _naive_to_utc(v.get("ts"))
        if label == "accept":
            if aid in recs:
                recs[aid]["decided"] = ts
                recs[aid]["updated"] = ts
                continue
            m = meta.get(aid) or {}
            if not m.get("title"):
                stats["no_metadata"].append(aid)
                continue
            rec = record.from_meta(aid, m, status=record.SAVED,
                                   note=v.get("note", ""),
                                   added=(v.get("ts") or "")[:10] or today,
                                   decided=ts, source=v.get("source") or "ui")
            rec["updated"] = ts
            rec["device"] = device
            library._apply_tags(rec)
            recs[aid] = record.normalize(rec)
            stats["accept_only"] += 1
        elif label == "reject":
            m = meta.get(aid) or {}
            if not m.get("title"):
                stats["no_metadata"].append(aid)
                continue
            rec = record.from_meta(aid, m, status=record.REJECTED,
                                   note=v.get("note", ""),
                                   added=(v.get("ts") or "")[:10] or today,
                                   decided=ts, source=v.get("source") or "ui")
            rec["updated"] = ts
            rec["device"] = device
            recs[aid] = record.normalize(rec)
            stats["rejected"] += 1

    # 3. Fill any gaps in the derived tags without disturbing existing ones.
    retagged = library.retag(recs, force=False)

    library.save_records(recs)
    jsonl.write(config.synced_path(), recs.values(),
                extra={"vocab_version": library.vocab_version()})

    out = {
        "records": len(recs),
        "saved": sum(1 for r in recs.values() if r["status"] == record.SAVED),
        "rejected": sum(1 for r in recs.values() if r["status"] == record.REJECTED),
        "accept_only": stats["accept_only"],
        "retagged": len(retagged),
        "skipped_no_metadata": stats["no_metadata"],
        "exchange": str(config.exchange_path()),
    }
    log(f"  migrated {out['records']} records "
        f"({out['saved']} saved, {out['rejected']} rejected)")
    if out["skipped_no_metadata"]:
        log(f"  skipped {len(out['skipped_no_metadata'])} id(s) with no cached metadata")
    return out
