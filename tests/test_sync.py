"""Reconciliation tests for library.sync(), run against a temp directory.

Covers the four rules: add, delete, note-edit-wins-from-txt, tag-edit-wins-from-json.
Uses a stubbed metadata fetch so the tests never touch the network.
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker import arxiv_api, config, library, store  # noqa: E402

FAKE = {
    "2501.00001": {"title": "DexGrasp: Dexterous Grasping with Tactile Feedback",
                   "abstract": "We present a dexterous manipulation policy using tactile "
                               "sensing and reinforcement learning for in-hand rotation."},
    "2501.00002": {"title": "A Survey of Vision-Language-Action Models",
                   "abstract": "This survey reviews vision-language-action models for robot "
                               "manipulation and categorizes world model approaches."},
    "2501.00003": {"title": "SimBench: A Simulation Benchmark for Humanoid Locomotion",
                   "abstract": "We introduce a benchmark built on a GPU-accelerated simulator "
                               "for humanoid locomotion and whole-body control."},
}


def fake_fetch(ids, sleep=None):
    out = {}
    for i in ids:
        if i in FAKE:
            out[i] = {
                "arxiv_id": i, "url": f"https://arxiv.org/abs/{i}",
                "title": FAKE[i]["title"], "abstract": FAKE[i]["abstract"],
                "authors": ["A. Author"], "categories": ["cs.RO"], "primary": "cs.RO",
                "published": "2025-01-0" + i[-1], "updated": "2025-01-0" + i[-1],
                "comment": "",
            }
    return out


def write_txt(path, entries):
    """entries: [(idx, arxiv_id, note)]"""
    lines = ["=" * 20, "  test export", "=" * 20, ""]
    for idx, aid, note in entries:
        lines += [f"--- [{idx}] 2026-01-0{idx} 10:0{idx} | tester ---",
                  f"[https://arxiv.org/abs/{aid}](https://arxiv.org/abs/{aid})",
                  note, ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def setup(tmp):
    # ROOT too: the exchange file (papers.jsonl) is resolved against it, and a
    # test that left it pointing at the real project would write there.
    config.ROOT = tmp
    config.DATA = tmp / "data"
    config.HISTORY_TXT = tmp / "Paper_Reading.txt"
    config.META_CACHE = config.DATA / "meta_cache.json"
    config.LABELS_JSON = config.DATA / "labels.json"
    config.HISTORY_JSON = config.DATA / "history.json"
    config.CANDIDATES_JSON = config.DATA / "candidates.json"
    config.LIBRARY_JSON = config.DATA / "library.json"
    config.DATA.mkdir(parents=True, exist_ok=True)
    arxiv_api.fetch_metadata = fake_fetch


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    return bool(cond)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="arxivtracker-test-"))
    ok = True
    try:
        setup(tmp)

        print("rule 1: new entries in the txt are added")
        write_txt(config.HISTORY_TXT, [
            (1, "2501.00001", "DexGrasp 以触觉为输入，输出灵巧抓取策略。"),
            (2, "2501.00002", "一篇 VLA 综述。"),
        ])
        library.sync()
        lib = library.load()["papers"]
        ok &= check(len(lib) == 2, f"2 papers in library (got {len(lib)})")
        ok &= check(lib["2501.00001"]["published"] == "2025-01-01", "submission date stored")
        ok &= check("survey" in lib["2501.00002"]["tags"],
                    f"survey tagged as survey (got {lib['2501.00002']['tags']})")
        ok &= check(len(lib["2501.00001"]["tags"]) <= 4, "at most 4 tags")
        ok &= check(lib["2501.00001"]["tags_source"] == "auto", "tags marked auto")

        print("rule 2: a note edited in the txt wins")
        write_txt(config.HISTORY_TXT, [
            (1, "2501.00001", "改过的备注：强调力控。"),
            (2, "2501.00002", "一篇 VLA 综述。"),
        ])
        res = library.sync()
        lib = library.load()["papers"]
        ok &= check(lib["2501.00001"]["note"].startswith("改过的备注"), "note updated from txt")
        ok &= check(res["txt_notes_updated"] == ["2501.00001"], "note change reported")

        print("rule 3: tags edited in the json survive a re-sync and a retag")
        lib = library.load()
        lib["papers"]["2501.00001"]["tags"] = ["hardware", "force-control"]
        library.save(lib)
        library.sync(retag_all=True)
        lib = library.load()["papers"]
        ok &= check(lib["2501.00001"]["tags"] == ["hardware", "force-control"],
                    f"manual tags preserved (got {lib['2501.00001']['tags']})")
        ok &= check(lib["2501.00001"]["tags_source"] == "manual", "flipped to manual")
        ok &= check(lib["2501.00001"]["tags_auto"] != ["hardware", "force-control"],
                    "tags_auto still tracks the tagger")

        print("rule 4: removing a line from the txt does NOT remove the paper")
        # Changed deliberately. The txt does not travel between machines, so
        # following its deletions would read "still present over there" as
        # "deleted here" and quietly destroy the other machine's library.
        write_txt(config.HISTORY_TXT, [(2, "2501.00002", "一篇 VLA 综述。")])
        library.sync()
        lib = library.load()["papers"]
        ok &= check("2501.00001" in lib, "the paper is still in the library")
        ok &= check(lib["2501.00001"]["tags"] == ["hardware", "force-control"],
                    "and kept its hand-edited tags")

        print("rule 4b: an explicit drop does remove it, and leaves a tombstone")
        res = library.drop("2501.00001", reason="test")
        ok &= check(res is not None and res["was"] == "saved", "drop reported the old status")
        lib = library.load()["papers"]
        ok &= check("2501.00001" not in lib, "gone from the rendered library")
        recs = library.load_records()
        ok &= check(recs["2501.00001"]["status"] == "dropped",
                    "a tombstone remains, so the deletion can travel")
        library.sync()
        recs = library.load_records()
        ok &= check(recs["2501.00001"]["status"] == "dropped",
                    "and a later sync does not revive it from the txt")

        print("rule 4c: a tombstone reads as 已拒绝 everywhere a decision is read")
        # A deleted paper used to vanish from the label map, which left it
        # looking unjudged: the review queue showed it as pending, a re-rank
        # scored it back into the queue, and the ranker lost it as an explicit
        # negative. Deleting is the strongest "no" there is, so it has to reach
        # all three.
        labels = store.load_labels()
        ok &= check(labels.get("2501.00001", {}).get("label") == "reject",
                    f"tombstone labelled reject (got {labels.get('2501.00001')})")
        ok &= check(labels["2501.00001"]["dropped"] is True, "flagged as a deletion")
        ok &= check(labels["2501.00001"]["reason"] == "test",
                    "the deletion reason is carried, separately from note")
        ok &= check(labels["2501.00001"]["note"] == "",
                    "and is NOT exposed as the note (the UI's note box binds to it)")
        ok &= check("2501.00001" in store.negative_ids(),
                    "counted as an explicit negative for the ranker")
        ok &= check("2501.00001" not in store.positive_ids(),
                    "and not as a positive")
        # The re-rank filters on `a not in labels`, so being in the map is what
        # keeps a deleted paper out of the re-scored pool.
        ok &= check("2501.00001" not in [a for a in ["2501.00001", "2501.00002"]
                                         if a not in labels],
                    "excluded from the re-rank's pending pool")

        print("rule 4d: undo does not revive a tombstone")
        store.set_label("2501.00001", None)
        recs = library.load_records()
        ok &= check(recs["2501.00001"]["status"] == "dropped",
                    f"still a tombstone after undo (got {recs['2501.00001']['status']})")
        # The paper's line was removed from the txt in rule 4, so put it back:
        # a txt-sourced tombstone with its line still present is exactly the
        # case that used to resurrect as "saved" on undo.
        write_txt(config.HISTORY_TXT, [
            (1, "2501.00001", "DexGrasp 以触觉为输入，输出灵巧抓取策略。"),
            (2, "2501.00002", "一篇 VLA 综述。"),
        ])
        library.sync()
        store.set_label("2501.00001", None)
        recs = library.load_records()
        ok &= check(recs["2501.00001"]["status"] == "dropped",
                    "a txt line does not revive it on undo either")
        res = library.sync()
        ok &= check(res.get("tombstones") == 1,
                    f"sync reports the tombstone count (got {res.get('tombstones')})")

        print("rule 4e: an explicit accept can still restore a deleted paper")
        store.set_label("2501.00001", "accept", note="改主意了")
        recs = library.load_records()
        ok &= check(recs["2501.00001"]["status"] == "saved",
                    "a deliberate accept brings it back")
        library.drop("2501.00001", reason="test")   # back to a tombstone

        print("rule 5: a UI accept not yet exported is kept, not deleted")
        store.set_label("2501.00003", "accept", note="UI 里接受的论文")
        library.sync()
        lib = library.load()["papers"]
        ok &= check("2501.00003" in lib, "UI accept present")
        # in_txt is gone: it drove the old cascade-delete rule, and the record
        # now records where it came from instead, which nothing deletes on.
        ok &= check(lib["2501.00003"]["source"] == "ui", "recorded as coming from the UI")
        library.sync()
        lib = library.load()["papers"]
        ok &= check("2501.00003" in lib, "UI accept survives a second sync")

        print("rule 6: a retag with no manual edit follows the vocabulary")
        lib = library.load()
        lib["papers"]["2501.00003"]["tags"] = lib["papers"]["2501.00003"]["tags_auto"]
        library.save(lib)
        library.sync(retag_all=True)
        lib = library.load()["papers"]
        ok &= check(lib["2501.00003"]["tags_source"] == "auto", "stays auto when untouched")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + ("ALL PASS" if ok else "FAILURES PRESENT"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
