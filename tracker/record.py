"""The canonical shape of one paper record.

One record per paper, with the decision *inside* the record. That is the point
of this module: the old layout kept the reading list in library.json and the
accept/reject decisions in labels.json, so a single paper had two homes and
neither file could be merged on its own.

A record carries everything needed to render the library, the tag cloud and the
trends pages offline, plus everything the ranker learns from. Nothing else - the
metadata cache and the weekly queue stay machine-local.

Field groups matter for merging:

  HUMAN_FIELDS   written by you; these are what the three-way merge reconciles
  META_FIELDS    from the arXiv API; identical on both machines, so a missing
                 value simply loses to a present one
  DERIVED_FIELDS a pure function of vocab.py; never merged, always recomputed
                 locally after a merge, so two machines on different vocabulary
                 versions cannot contaminate each other
"""
import datetime as dt
import json
import secrets

from . import config

# 3 adds `adjacent`. Bumped rather than slipped in quietly: `normalize` drops
# keys it does not know, so a version 2 machine that reads one of these files
# would silently discard the flag and hand it back cleared on the next sync.
# The bump makes that version say so instead of losing the field in silence.
SCHEMA = 3

SAVED = "saved"          # in the reading list: rendered, and a positive example
REJECTED = "rejected"    # explicitly not interesting: a weighted negative
DROPPED = "dropped"      # tombstone: excluded from both sides
STATUSES = (SAVED, REJECTED, DROPPED)

# Higher wins when two machines disagree and the timestamps are identical.
# A deliberate deletion should not be resurrected by a concurrent save.
STATUS_RANK = {DROPPED: 3, REJECTED: 2, SAVED: 1}

# `adjacent` - 旁支: interesting, but not on the line of work you are on now.
#
# A flag on a `saved` record rather than a fourth status, and that is the whole
# design. The paper stays in the reading list, so it keeps counting in the tag
# cloud and in every trend window with no change to the code that computes them,
# and it stays a positive example for the ranker - you did say it was
# interesting. What the flag changes is only what happens *because* of it: it
# sinks to the bottom of the library listing and the downloader leaves it alone.
#
# As a status it would have had to be excluded from library.load(), which is the
# one gate the trends and the tag cloud read through, and then every caller of
# positive_ids/negative_ids/judged_ids would need an answer for a paper that is
# neither a positive nor a negative. There is no such answer; there is also no
# such question, because this is not a decision about the paper's fate - that is
# what `status` is for.
HUMAN_FIELDS = ("status", "adjacent", "note", "tags", "tags_source", "added",
                "decided", "source")
META_FIELDS = ("title", "abstract", "authors", "primary", "categories",
               "published", "revised", "comment")
DERIVED_FIELDS = ("tags_auto", "tags_secondary")
BOOKKEEPING = ("arxiv_id", "updated", "device")

FIELDS = BOOKKEEPING + HUMAN_FIELDS + META_FIELDS + DERIVED_FIELDS

_LIST_FIELDS = ("authors", "categories", "tags", "tags_auto", "tags_secondary")
_BOOL_FIELDS = ("adjacent",)
_EMPTY = {f: [] for f in _LIST_FIELDS}
_EMPTY.update({f: False for f in _BOOL_FIELDS})


def now():
    """UTC with an explicit offset.

    Naive local timestamps cannot be compared across two machines, and the
    merge arbitrates conflicts by time, so every new write is offset-aware.
    """
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def parse_ts(s):
    """Read a timestamp, tolerating the three forms that exist in the data.

    Offset-aware (new writes), 'Z'-suffixed (not accepted by fromisoformat on
    Python 3.10), and naive local (everything already in labels.json). A naive
    value is read as local time, which is what it was when it was written.
    """
    s = (s or "").strip()
    if not s:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    if d.tzinfo is None:
        d = d.astimezone()
    return d.astimezone(dt.timezone.utc)


def device_id():
    """A short stable id for this machine, used to break merge ties.

    Random rather than hostname-derived: it only has to be different on the two
    machines and stable on each, and a hostname can change.
    """
    obj = {}
    path = config.device_path()
    if path.exists():
        try:
            obj = json.loads(path.read_text(encoding="utf-8-sig")) or {}
        except (json.JSONDecodeError, OSError):
            obj = {}
    if not obj.get("id"):
        import platform
        obj["id"] = secrets.token_hex(3)
        obj.setdefault("label", platform.system().lower() or "unknown")
        obj["created"] = now()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    return obj["id"]


def blank(arxiv_id):
    rec = {f: "" for f in FIELDS}
    rec["arxiv_id"] = arxiv_id
    rec.update({f: [] for f in _LIST_FIELDS})
    rec.update({f: False for f in _BOOL_FIELDS})
    rec["status"] = SAVED
    rec["tags_source"] = "auto"
    return rec


def normalize(rec):
    """Coerce an arbitrary dict into the canonical shape.

    Unknown keys are dropped, so a record written by a future version does not
    silently carry fields this version would fail to merge.
    """
    out = blank((rec.get("arxiv_id") or "").strip())
    for f in FIELDS:
        if f not in rec:
            continue
        v = rec[f]
        if f in _LIST_FIELDS:
            out[f] = [str(x) for x in v] if isinstance(v, (list, tuple)) else []
        elif f in _BOOL_FIELDS:
            # A real bool, so `if rec["adjacent"]` means what it reads as. The
            # string forms are accepted because they are what a hand-edited
            # record or an older file can contain, and "false" is truthy as a
            # string - coercing it with bool() would silently flip the flag on.
            out[f] = v in (True, 1, "1", "true", "True", "yes")
        elif v is None:
            out[f] = ""
        else:
            out[f] = v if isinstance(v, str) else str(v)
    if out["status"] not in STATUSES:
        out["status"] = SAVED
    # Only a paper in the reading list can be a side branch. On a reject or a
    # tombstone the flag would be stored but never read, and would then show up
    # as a phantom difference in every merge and every diff for ever.
    if out["status"] != SAVED:
        out["adjacent"] = False
    if out["tags_source"] not in ("auto", "manual"):
        out["tags_source"] = "auto"
    return out


def url_of(arxiv_id):
    return f"https://arxiv.org/abs/{arxiv_id}"


def with_url(rec):
    """Add the derived url the templates and the ranker expect.

    Stored records omit it: it is a pure function of the id, and leaving it out
    keeps the exchange file smaller and removes a field that could disagree.
    """
    r = dict(rec)
    r["url"] = url_of(rec["arxiv_id"])
    return r


def from_meta(arxiv_id, meta, **over):
    """Build a record from an arXiv API / meta_cache entry.

    Copying the metadata into the record at decision time is what makes the
    exchange file self-contained: the other machine renders it with no network
    and no metadata cache of its own.
    """
    rec = blank(arxiv_id)
    m = meta or {}
    for f in META_FIELDS:
        src = "updated" if f == "revised" else f
        v = m.get(src)
        if isinstance(v, (list, tuple)):
            rec[f] = [str(x) for x in v]
        elif v:
            rec[f] = str(v)
    rec["updated"] = now()
    rec["device"] = device_id()
    rec.update(over)
    return normalize(rec)


def touch(rec, device=None):
    """Stamp a record as locally modified. Call after every human edit."""
    rec["updated"] = now()
    rec["device"] = device or device_id()
    return rec


def dumps(rec):
    """Deterministic one-line JSON.

    Sorted keys and no whitespace, so two machines that merge the same inputs
    produce byte-identical files. Without that the files never stop differing
    and every sync reports phantom changes.
    """
    return json.dumps(normalize(rec), ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def human_view(rec):
    """Just the fields the merge compares, for change detection against base."""
    return {f: rec.get(f, _EMPTY.get(f, "")) for f in HUMAN_FIELDS}
