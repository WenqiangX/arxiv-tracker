"""Tests for `incoming`: the read-only inspection of a copied-in papers.jsonl.

Two things are being checked, and the second matters more than the first:

  * each kind of difference lands in the right section, deletions included
  * the preview agrees with what sync actually does

The second is the whole point of the command. A preview that disagrees with the
merge it previews would be worse than no preview, so the last test runs both on
the same inputs and compares the outcome rather than trusting either in
isolation.

Runs entirely in a temp directory; no network, no access to your real data.
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker import arxiv_api, config, diff, jsonl, library, record  # noqa: E402

PASS, FAIL = [], []


def check(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print(("  ok   " if cond else "  FAIL ") + msg)
    return bool(cond)


def rec(aid, status="saved", note="", tags=None, source="auto",
        updated="2026-11-01T10:00:00+00:00", device="aaa"):
    return record.normalize({
        "arxiv_id": aid, "status": status, "note": note,
        "tags": tags if tags is not None else ["manipulation"],
        "tags_auto": ["manipulation"], "tags_source": source,
        "title": f"Paper {aid}", "abstract": "An abstract about dexterous manipulation.",
        "published": "2025-10-01", "added": "2026-01-01",
        "updated": updated, "device": device,
    })


def tomb(aid, note="duplicate", updated="2026-11-05T10:00:00+00:00", device="bbb"):
    """What drop() leaves behind: an id, a status and a reason."""
    return record.normalize({
        "arxiv_id": aid, "status": "dropped", "note": note,
        "added": "2026-01-01", "updated": updated, "device": device,
    })


def setup(tmp):
    config.ROOT = tmp
    config.DATA = tmp / "data"
    config.HISTORY_TXT = tmp / "Paper_Reading.txt"
    config.META_CACHE = config.DATA / "meta_cache.json"
    config.LABELS_JSON = config.DATA / "labels.json"
    config.HISTORY_JSON = config.DATA / "history.json"
    config.CANDIDATES_JSON = config.DATA / "candidates.json"
    config.LIBRARY_JSON = config.DATA / "library.json"
    config.DATA.mkdir(parents=True, exist_ok=True)
    # No network: _absorb_txt fetches metadata for new txt entries.
    arxiv_api.fetch_metadata = lambda ids, sleep=None: {}
    config.HISTORY_TXT.write_text("", encoding="utf-8")


def sections_of(base, mine, theirs):
    return diff.compare(base, mine, theirs)["sections"]


def ids(section):
    return [i["arxiv_id"] for i in section]


def main():
    print("classification: a paper only they have is incoming, not a change")
    s = sections_of({}, {"1": rec("1")}, {"1": rec("1"), "2": rec("2")})
    check(ids(s["incoming_new"]) == ["2"], f"new paper listed (got {ids(s['incoming_new'])})")
    check(not s["field_change"], "the identical paper is not reported")

    print("\nclassification: a tombstone over there is a deletion, not an edit")
    s = sections_of({"1": rec("1")}, {"1": rec("1")}, {"1": tomb("1", note="duplicate")})
    check(ids(s["incoming_delete"]) == ["1"], "listed as an incoming deletion")
    check(s["incoming_delete"][0]["reason"] == "duplicate", "the reason is carried through")
    check(not s["status_change"], "and not also counted as a status change")

    print("\nclassification: a paper only I have is NOT a deletion")
    # The asymmetry the whole design rests on. If this ever reports a deletion,
    # the command is actively misleading: it would tell you a sync is about to
    # remove papers that it will in fact keep.
    s = sections_of({"1": rec("1")}, {"1": rec("1"), "2": rec("2")}, {"1": rec("1")})
    check(ids(s["local_only"]) == ["2"], "listed as local-only")
    check(not s["incoming_delete"], "not listed as a deletion")

    print("\nclassification: my own tombstone is outgoing, not local-only")
    s = sections_of({"1": rec("1")}, {"1": tomb("1")}, {})
    check(ids(s["outgoing_delete"]) == ["1"], "listed as travelling out")
    check(not s["local_only"], "not listed as merely unseen")

    print("\nclassification: accept/reject flips are separated from note edits")
    s = sections_of({"1": rec("1")},
                    {"1": rec("1", status="saved")},
                    {"1": rec("1", status="rejected", device="bbb")})
    check(ids(s["status_change"]) == ["1"], "status change listed")
    check(s["status_change"][0]["mine_status"] == "saved"
          and s["status_change"][0]["their_status"] == "rejected",
          "both sides of the flip are reported")

    print("\nclassification: note and tag edits are named by field")
    s = sections_of({"1": rec("1")},
                    {"1": rec("1", note="mine", tags=["manipulation"])},
                    {"1": rec("1", note="theirs", tags=["vla"], device="bbb")})
    fc = s["field_change"]
    check(ids(fc) == ["1"], "listed once, not once per field")
    check(fc[0]["fields"] == ["note", "tags"], f"both fields named (got {fc[0]['fields']})")

    print("\nclassification: a tombstone for a paper I never had is called out separately")
    # Counting this as "new" would read as a paper arriving, when the opposite
    # is true and the net effect here is nothing at all.
    s = sections_of({}, {}, {"9": tomb("9")})
    check(ids(s["incoming_tombstone_unknown"]) == ["9"], "in its own section")
    check(not s["incoming_new"], "not counted as an arrival")

    print("\nclassification: bookkeeping-only differences are not reported")
    # `decided` and `device` differ as a matter of course between two machines.
    # Reporting them would bury the edits that matter under hundreds of rows.
    m = rec("1")
    t = rec("1", device="bbb", updated="2026-12-01T10:00:00+00:00")
    t["decided"] = "2026-12-01T10:00:00+00:00"
    s = sections_of({"1": rec("1")}, {"1": m}, {"1": t})
    check(not any(v for v in s.values()),
          f"nothing reported (got { {k: ids(v) for k, v in s.items() if v} })")

    tmp = Path(tempfile.mkdtemp(prefix="arxiv-diff-"))
    try:
        print("\nthe preview matches what sync then actually does")
        setup(tmp)
        base = {"1": rec("1", note="base"), "2": rec("2", note="base")}
        mine = {"1": rec("1", note="base"),
                "2": rec("2", note="mine", updated="2026-11-08T10:00:00+00:00"),
                "3": rec("3", note="only here")}
        theirs = {"1": rec("1", note="theirs", updated="2026-11-07T10:00:00+00:00",
                           device="bbb"),
                  "2": rec("2", note="theirs", updated="2026-11-09T10:00:00+00:00",
                           device="bbb"),
                  "4": rec("4", note="only there", device="bbb"),
                  "5": tomb("5")}
        v = library.vocab_version()
        jsonl.write(config.synced_path(), base.values(), extra={"vocab_version": v})
        jsonl.write(config.library_path(), mine.values(), extra={"vocab_version": v})
        # device overridden: jsonl.write() stamps the header with whichever
        # machine is writing, so without this the "incoming" file would claim
        # to be this machine's own snapshot and the fixture would not represent
        # the case being tested.
        jsonl.write(config.exchange_path(), theirs.values(),
                    extra={"vocab_version": v, "device": "bbb"})

        before = diff.inspect()
        pre = before["merge"]
        check(before["exchange"]["records"] == 4,
              f"census counts the file's records (got {before['exchange']['records']})")
        check(not before["is_own_snapshot"], "a file from the other machine is not called ours")

        # Read-only: the three files must be byte-identical after inspecting.
        digests = {p.name: p.read_bytes() for p in
                   (config.library_path(), config.exchange_path(), config.synced_path())}
        diff.inspect()
        check(all(p.read_bytes() == digests[p.name] for p in
                  (config.library_path(), config.exchange_path(), config.synced_path())),
              "inspecting twice wrote nothing to any of the three files")

        res = library.sync()
        after = library.load_records()
        check(len(after) == pre["total"],
              f"predicted {pre['total']} records, sync produced {len(after)}")
        check(len(res["incoming_new"]) == pre["incoming_new"],
              f"predicted {pre['incoming_new']} additions, got {len(res['incoming_new'])}")
        check(len(res["conflicts"]) == len(pre["conflicts"]),
              f"predicted {len(pre['conflicts'])} conflicts, got {len(res['conflicts'])}")
        check("3" in after and after["3"]["status"] == "saved",
              "the local-only paper survived, as the report promised")
        check(after["5"]["status"] == "dropped", "the incoming tombstone was applied")
        check(after["2"]["note"] == "theirs",
              f"the conflict resolved the way the preview said (got {after['2']['note']!r})")

        print("\nafter syncing, the same comparison reports nothing left to do")
        again = diff.inspect()
        check(not sum(len(x) for x in again["sections"].values()),
              "no differences remain")
        check(again["is_own_snapshot"], "and papers.jsonl is now recognised as ours")

        print("\na truncated copy is detected from the header's own count")
        full = config.exchange_path().read_text(encoding="utf-8")
        lines = full.splitlines()
        config.exchange_path().write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
        check(diff.inspect()["truncated"], "short file flagged")

        print("\nan empty-but-present file is not mistaken for 'no news'")
        # The signature of a failed copy. The merge would correctly do nothing,
        # which on its own looks identical to the two machines agreeing.
        jsonl.write(config.exchange_path(), [], extra={"device": "bbb"})
        d = diff.inspect()
        check(d["exchange"]["records"] == 0, "zero records reported")
        check(d["merge"] is None, "no merge previewed for an empty file")
        check(not d["truncated"], "a header-consistent empty file is not called truncated")

        print("\nan absent exchange file is reported, not crashed on")
        config.exchange_path().unlink()
        d = diff.inspect()
        check(d["exchange"]["exists"] is False, "reported as absent")
        check(d["merge"] is None, "and no merge is previewed")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        for f in FAIL:
            print(f"  FAILED: {f}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
