"""JSON-backed state: metadata cache, candidate queue, and the label API.

The metadata cache and the weekly queue stay machine-local - they are a cache
and a scratch pad, and re-deriving them costs only time. The labels are a
different matter: they are decisions you made, so they live in the JSONL store
alongside the paper, and the functions here are a translation layer so the
older call sites in pipeline.py and server.py did not have to change.
"""
import json

from . import config
from .util import log


def _read(path, default):
    if not path.exists():
        return default
    try:
        # utf-8-sig so a BOM added by a Windows editor does not land in the data.
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, OSError) as e:
        log(f"  warning: could not read {path.name} ({e}); starting fresh")
        return default


def _write(path, obj):
    """Atomic write. Encoding and newline are explicit for Windows."""
    from .jsonl import _replace
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    _replace(tmp, path)


# Public aliases for modules that keep their own file (e.g. library.py).
read_json = _read
write_json = _write


# ---------- metadata cache ----------

def load_meta():
    return _read(config.META_CACHE, {})


def save_meta(meta):
    _write(config.META_CACHE, meta)


def update_meta(new):
    meta = load_meta()
    meta.update(new)
    save_meta(meta)
    return meta


# ---------- parsed history ----------

def save_history(entries):
    _write(config.HISTORY_JSON, entries)


# ---------- labels ----------
# Kept as an API, not as a file. Decisions now live in the JSONL store next to
# the paper they are about, which is what makes a single file syncable; these
# functions are a thin translation so pipeline.py and server.py keep working.
#
#   accept -> status "saved"      reject -> status "rejected"
#   dropped (tombstone) -> also reject: a deletion is a stronger "no" than a
#   reject, and every consumer here wants the same answer for both.
#   clearing a label -> the record is dropped if the UI created it, otherwise
#   it reverts to "saved", since it came from Paper_Reading.txt. A tombstone is
#   never cleared this way.

def load_labels():
    """{arxiv_id: {"label", "ts", "note", "source", "dropped", "reason"}}.

    A tombstone reports as "reject". It used to be skipped entirely, which left
    a deliberately deleted paper looking unjudged: the review queue showed it as
    pending, `rerank` re-scored it back into the queue, and the ranker lost it
    as an explicit negative. Deleting a paper is the strongest signal you can
    give that you do not want it, so it has to reach every one of those.

    The deletion reason is kept out of `note` on purpose. `drop()` stores the
    reason there, and `note` is what the UI's note box binds to - rendering it
    would invite editing it, which writes a reason back onto a tombstone.
    """
    from . import library, record
    out = {}
    for aid, r in library.load_records().items():
        st = r.get("status")
        if st == record.SAVED:
            label = "accept"
        elif st in (record.REJECTED, record.DROPPED):
            label = "reject"
        else:
            continue
        dropped = st == record.DROPPED
        out[aid] = {
            "label": label,
            "note": "" if dropped else r.get("note", ""),
            "source": r.get("source", "") or "ui",
            "ts": r.get("decided") or r.get("updated") or "",
            "dropped": dropped,
            "reason": r.get("note", "") if dropped else "",
        }
    return out


def save_labels(labels):
    """Apply a whole label map to the store. Rarely needed; set_label is cheaper."""
    for aid, v in labels.items():
        set_label(aid, v.get("label"), note=v.get("note", ""),
                  source=v.get("source", "ui"))
    return load_labels()


def set_label(arxiv_id, label, note="", source="ui"):
    from . import library, record
    if label is None:
        recs = library.load_records()
        r = recs.get(arxiv_id)
        if r is None:
            return load_labels()
        # Clearing a label must not revive a tombstone. Undo is for a decision
        # you just made in the queue; a deletion is a separate, explicit act,
        # and a txt-sourced paper would otherwise come back as "saved" merely
        # because its line is still in Paper_Reading.txt. To restore one,
        # accept it deliberately.
        if r.get("status") == record.DROPPED:
            return load_labels()
        if (r.get("source") or "ui") == "txt":
            library.set_status(arxiv_id, record.SAVED, source=r.get("source"))
        else:
            library.drop(arxiv_id, reason="label cleared")
        return load_labels()

    status = {"accept": record.SAVED, "reject": record.REJECTED}.get(label)
    if status is None:
        raise ValueError("label must be accept, reject or None")
    library.set_status(arxiv_id, status, note=note, source=source)
    return load_labels()


# ---------- candidate queue ----------

def load_candidates():
    return _read(config.CANDIDATES_JSON, {"generated": None, "items": []})


def save_candidates(obj):
    _write(config.CANDIDATES_JSON, obj)


# ---------- derived sets ----------

def positive_ids(history=None):
    """Everything in the reading list: the store, plus any txt entry not yet synced.

    Reading the txt as well means a paper pasted in just now counts as a
    positive even before `sync` has absorbed it.
    """
    from . import history as hist, library, record
    ids = library.ids_with_status(record.SAVED)
    dropped = library.ids_with_status(record.DROPPED)
    try:
        entries = history if history is not None else hist.parse()
    except OSError:
        entries = []
    # A tombstone wins over the txt: the deletion was explicit and the txt may
    # simply not have been tidied up yet.
    ids |= {h["arxiv_id"] for h in entries} - dropped
    return ids


def negative_ids():
    """Explicit negatives for the ranker: rejects and tombstones alike.

    A tombstone counts because deleting a paper is a stronger "no" than
    rejecting one. It carries no title or abstract, though, so the callers that
    vectorise these ids fall back to the metadata cache and skip whatever has
    neither - see pipeline.run().
    """
    from . import library, record
    recs = library.load_records()
    return (library.ids_with_status(record.REJECTED, recs)
            | library.ids_with_status(record.DROPPED, recs))


def judged_ids():
    """Everything with a decision, tombstones included - nothing to re-queue."""
    from . import library, record
    recs = library.load_records()
    return {a for a, r in recs.items() if r.get("status") in record.STATUSES}
