"""Three-way merge tests: the rules, plus convergence and idempotence.

Runs against temp directories with a stubbed metadata fetch, so nothing here
touches the network or your real data.

The two properties at the end matter more than the individual rules. If the
merge is not convergent, two machines never agree no matter how many times you
sync; if it is not idempotent, every sync reports phantom changes.
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker import config, jsonl, library, merge, record  # noqa: E402

PASS, FAIL = [], []


def check(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print(("  ok   " if cond else "  FAIL ") + msg)
    return bool(cond)


def rec(aid, status="saved", note="", tags=None, source="auto",
        updated="2026-11-01T10:00:00+00:00", device="aaa", added="2026-01-01",
        adjacent=False):
    return record.normalize({
        "arxiv_id": aid, "status": status, "note": note, "adjacent": adjacent,
        "tags": tags if tags is not None else ["manipulation"],
        "tags_auto": ["manipulation"], "tags_source": source,
        "title": f"Paper {aid}", "abstract": "An abstract about dexterous manipulation.",
        "published": "2025-10-01", "added": added,
        "updated": updated, "device": device,
    })


def tmpdir():
    d = Path(tempfile.mkdtemp(prefix="arxiv-merge-"))
    config.ROOT, config.DATA = d, d / "data"
    config.DATA.mkdir(parents=True, exist_ok=True)
    config.HISTORY_TXT = d / "Paper_Reading.txt"
    config.META_CACHE = config.DATA / "meta_cache.json"
    config.LABELS_JSON = config.DATA / "labels.json"
    config.LIBRARY_JSON = config.DATA / "library.json"
    return d


def main():
    print("rule 1: no local changes -> fast-forward to theirs")
    base = {"1": rec("1")}
    mine = {"1": rec("1")}
    theirs = {"1": rec("1", note="their note", updated="2026-11-02T10:00:00+00:00",
                       device="bbb"),
              "2": rec("2", note="new over there")}
    m, r = merge.merge(base, mine, theirs)
    check(len(m) == 2, f"both papers present (got {len(m)})")
    check(m["1"]["note"] == "their note", "their note adopted")
    check(r["incoming_new"] == ["2"], "new paper reported as incoming")
    check(not r["conflicts"], "no conflicts")

    print("\nrule 2: each side adds a different paper -> both survive")
    base = {}
    mine = {"1": rec("1")}
    theirs = {"2": rec("2")}
    m, _ = merge.merge(base, mine, theirs)
    check(sorted(m) == ["1", "2"], f"both kept (got {sorted(m)})")

    print("\nrule 3: both edit the same note -> newer wins, loser reported")
    base = {"1": rec("1", note="original")}
    mine = {"1": rec("1", note="mine", updated="2026-11-05T10:00:00+00:00", device="aaa")}
    theirs = {"1": rec("1", note="theirs", updated="2026-11-03T10:00:00+00:00", device="bbb")}
    m, r = merge.merge(base, mine, theirs)
    check(m["1"]["note"] == "mine", f"newer note won (got {m['1']['note']!r})")
    conf = [c for c in r["conflicts"] if c["field"] == "note"]
    check(len(conf) == 1 and conf[0]["won"] == "mine", "conflict recorded with the winner")

    print("\nrule 4: a manual tag list is never overwritten by an automatic one")
    base = {"1": rec("1", tags=["manipulation"])}
    # Theirs is newer, but it is an automatic result; the manual edit must hold.
    mine = {"1": rec("1", tags=["hardware", "force-control"], source="manual",
                     updated="2026-11-01T10:00:00+00:00")}
    theirs = {"1": rec("1", tags=["world-model"], source="auto",
                       updated="2026-11-09T10:00:00+00:00", device="bbb")}
    m, r = merge.merge(base, mine, theirs)
    check(m["1"]["tags"] == ["hardware", "force-control"],
          f"manual tags survived a newer auto result (got {m['1']['tags']})")
    check(m["1"]["tags_source"] == "manual", "still marked manual")

    print("\nrule 5: a tombstone deletes on the other machine and is not resurrected")
    base = {"1": rec("1")}
    mine = {"1": rec("1", note="still here", updated="2026-11-01T10:00:00+00:00")}
    theirs = {"1": rec("1", status="dropped", updated="2026-11-04T10:00:00+00:00",
                       device="bbb")}
    m, _ = merge.merge(base, mine, theirs)
    check(m["1"]["status"] == "dropped", f"tombstone won (got {m['1']['status']})")
    # And the other direction: an older save must not undo a newer deletion.
    m2, _ = merge.merge(base, theirs, mine)
    check(m2["1"]["status"] == "dropped", "deletion survives being merged the other way")

    print("\nrule 5b: a tombstone stays stripped when merged against a live record")
    # The case the first version of this suite missed: drop() reduces a record
    # to its id, but the other machine still holds the full one. Filling the
    # tombstone's blanks from it would reinstate exactly what was deleted.
    base = {"1": rec("1")}
    tomb = record.normalize({
        "arxiv_id": "1", "status": "dropped", "note": "duplicate",
        "added": "2026-01-01", "updated": "2026-11-08T10:00:00+00:00", "device": "aaa",
    })
    live = rec("1", note="still here", tags=["manipulation"],
               updated="2026-11-02T10:00:00+00:00", device="bbb")
    m, r = merge.merge(base, {"1": tomb}, {"1": live})
    check(m["1"]["status"] == "dropped", "tombstone still wins")
    check(m["1"]["title"] == "", f"title not reinstated (got {m['1']['title']!r})")
    check(m["1"]["abstract"] == "", "abstract not reinstated")
    check(m["1"]["tags"] == [], f"tags cleared (got {m['1']['tags']})")
    check(m["1"]["tags_secondary"] == [], "secondary tags cleared")
    check(m["1"]["tags_source"] == "auto", "not stamped manual")
    check(not [c for c in r["conflicts"] if c["field"] == "tags"],
          "no cosmetic tag conflict reported for a tombstone")
    # And the same merged from the other machine's point of view.
    m2, _ = merge.merge(base, {"1": live}, {"1": tomb})
    check(m2["1"]["title"] == "" and m2["1"]["tags"] == [],
          "stripped the same way whichever side runs the merge")

    print("\nrule 6: a record missing on one side is not treated as a deletion")
    base = {"1": rec("1")}
    mine = {"1": rec("1"), "2": rec("2", note="only mine")}
    theirs = {"1": rec("1")}
    m, _ = merge.merge(base, mine, theirs)
    check("2" in m, "a paper the other machine has not seen is kept")
    check(m["2"]["status"] == "saved", "and keeps its status")

    print("\nrule 7: the 旁支 mark merges like any other human field")
    base = {"1": rec("1")}
    mine = {"1": rec("1")}
    theirs = {"1": rec("1", adjacent=True, updated="2026-11-02T10:00:00+00:00",
                       device="bbb")}
    m, _ = merge.merge(base, mine, theirs)
    check(m["1"]["adjacent"] is True, "a unilateral mark travels")

    # Cleared on one side, untouched on the other: the clear is the edit.
    base = {"1": rec("1", adjacent=True)}
    mine = {"1": rec("1", adjacent=True)}
    theirs = {"1": rec("1", adjacent=False, updated="2026-11-02T10:00:00+00:00",
                       device="bbb")}
    m, _ = merge.merge(base, mine, theirs)
    check(m["1"]["adjacent"] is False, "and so does un-marking it")

    # A unilateral mark survives a newer, unrelated edit on the other side. The
    # timestamp only arbitrates when both sides changed the same field, and for
    # a two-valued field they cannot: if both moved away from base they moved to
    # the same value, so there is nothing left to arbitrate. The flag therefore
    # never reports a conflict - asserted here so that stays true.
    base = {"1": rec("1")}
    mine = {"1": rec("1", adjacent=True, updated="2026-11-03T10:00:00+00:00")}
    theirs = {"1": rec("1", note="their newer note",
                       updated="2026-11-05T10:00:00+00:00", device="bbb")}
    m, r = merge.merge(base, mine, theirs)
    check(m["1"]["adjacent"] is True,
          "my mark is kept against a newer edit to another field")
    check(m["1"]["note"] == "their newer note", "and their note still lands")
    check(not any(c["field"] == "adjacent" for c in r["conflicts"]),
          f"a two-valued field cannot conflict (got {r['conflicts']})")

    # Both sides marking it is agreement, not a conflict, for the same reason.
    mine = {"1": rec("1", adjacent=True, updated="2026-11-03T10:00:00+00:00")}
    theirs = {"1": rec("1", adjacent=True, updated="2026-11-05T10:00:00+00:00",
                       device="bbb")}
    m, r = merge.merge(base, mine, theirs)
    check(m["1"]["adjacent"] is True and not r["conflicts"],
          "both machines marking it agree silently")

    # The flag only means anything on a paper in the reading list, so a reject
    # arriving from the other machine has to clear it rather than carry it.
    base = {"1": rec("1", adjacent=True)}
    mine = {"1": rec("1", adjacent=True)}
    theirs = {"1": rec("1", status="rejected", adjacent=True,
                       updated="2026-11-04T10:00:00+00:00", device="bbb")}
    m, _ = merge.merge(base, mine, theirs)
    check(m["1"]["status"] == "rejected" and m["1"]["adjacent"] is False,
          f"cleared when the paper leaves the reading list (got {m['1']['adjacent']})")

    print("\nproperty 1: convergence - both machines compute the same result")
    base = {"1": rec("1", note="base"), "2": rec("2", note="base")}
    mine = {"1": rec("1", note="mine", updated="2026-11-05T10:00:00+00:00", device="aaa"),
            "3": rec("3", note="mine only")}
    theirs = {"1": rec("1", note="theirs", updated="2026-11-05T10:00:00+00:00", device="bbb"),
              "2": rec("2", note="theirs", updated="2026-11-06T10:00:00+00:00", device="bbb")}
    a, _ = merge.merge(base, mine, theirs)
    b, _ = merge.merge(base, theirs, mine)       # the same inputs, other machine
    sa = "\n".join(record.dumps(a[k]) for k in sorted(a))
    sb = "\n".join(record.dumps(b[k]) for k in sorted(b))
    check(sa == sb, "byte-identical on both sides, including the timestamp tie on '1'")

    print("\nproperty 2: idempotence - merging the result again changes nothing")
    once, _ = merge.merge(base, mine, theirs)
    twice, r2 = merge.merge(once, once, once)
    s1 = "\n".join(record.dumps(once[k]) for k in sorted(once))
    s2 = "\n".join(record.dumps(twice[k]) for k in sorted(twice))
    check(s1 == s2, "second merge is a no-op")
    check(not r2["conflicts"], "and reports no conflicts")

    print("\nproperty 3: a stale base still does not lose edits or revive tombstones")
    old_base = {"1": rec("1", note="very old")}
    mine = {"1": rec("1", note="my newer note", updated="2026-11-10T10:00:00+00:00"),
            "9": rec("9", status="dropped", updated="2026-11-10T10:00:00+00:00")}
    theirs = {"1": rec("1", note="very old"),
              "9": rec("9", status="saved", note="resurrect me",
                       updated="2026-11-02T10:00:00+00:00", device="bbb")}
    m, _ = merge.merge(old_base, mine, theirs)
    check(m["1"]["note"] == "my newer note", "unilateral edit kept against a stale base")
    check(m["9"]["status"] == "dropped", "an older save does not revive a tombstone")

    print("\nround trip: write then read gives the same records back")
    d = tmpdir()
    try:
        recs = {"1": rec("1", note="中文备注，含逗号和「引号」"), "2": rec("2")}
        path = config.DATA / "rt.jsonl"
        jsonl.write(path, recs.values())
        back, header = jsonl.read(path)
        check(len(back) == 2, "both records read back")
        check(back["1"]["note"] == recs["1"]["note"], "Chinese note survives the round trip")
        check(header.get("schema") == record.SCHEMA, "header carries the schema")
        raw = path.read_bytes()
        check(b"\r\n" not in raw, "written with LF only, so the two machines compare equal")
        jsonl.write(path, recs.values())
        check(path.read_bytes().count(b"\n") == raw.count(b"\n"),
              "a second write produces the same line count")

        print("\nbad lines are skipped, not fatal")
        path.write_text(
            '{"_kind":"header","schema":2}\n'
            '{"arxiv_id":"1","status":"saved","title":"Fine"}\n'
            'this is not json\n'
            '{"arxiv_id":"3","status":"saved","title":"Also fine"}\n',
            encoding="utf-8")
        back, _ = jsonl.read(path)
        check(sorted(back) == ["1", "3"], f"two good records survived (got {sorted(back)})")

        print("\na BOM-prefixed file still parses (Windows editors add one)")
        path.write_text('﻿{"_kind":"header","schema":2}\n'
                        '{"arxiv_id":"1","status":"saved","title":"BOM"}\n',
                        encoding="utf-8")
        back, _ = jsonl.read(path)
        check(list(back) == ["1"], "BOM did not corrupt the first line")
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        for f in FAIL:
            print(f"  FAILED: {f}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
