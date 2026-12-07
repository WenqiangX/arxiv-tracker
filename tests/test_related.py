"""Tests for the related-papers panel: the four signals, and the series rule.

Runs on a small hand-built library rather than a temp directory - nothing here
touches disk, so there is no state to set up or tear down.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker import related  # noqa: E402


def paper(aid, title, abstract="", authors=(), tags=(), published="2026-01-01",
          secondary=()):
    return {
        "arxiv_id": aid, "title": title, "abstract": abstract,
        "authors": list(authors), "tags": list(tags),
        "tags_secondary": list(secondary), "published": published,
        "added": published, "primary": "cs.RO", "note": "",
        "url": f"https://arxiv.org/abs/{aid}",
    }


# Filler papers, composed from word banks rather than written out.
#
# Three properties of the real library have to hold in a fixture, or the
# assertions stop measuring what they claim to:
#
#   vocabulary  the vectoriser uses min_df=2, so a term appearing in one
#               document is dropped. Twenty hand-written abstracts leave a
#               17-term vocabulary, and any phrase two papers happen to share
#               then dominates both vectors - the real library has 23k terms.
#   uniqueness  repeating a topic produces cosine 1.0 duplicates, which makes
#               "ranks first" meaningless.
#   idf scale   log(N/df) depends on N. An author in 2 of 16 papers scores
#               idf 2.08, the same author in 2 of 1549 scores 6.6. Too small a
#               fixture makes a genuinely rare author look ordinary.
#
# Recombining a few word banks gives all three: every document is unique, and
# every word recurs often enough to survive min_df.
_SUBJECTS = ("gripper rover drone manipulator exoskeleton quadruped crawler trolley "
             "probe actuator sensor array platform arm wrist ankle knee").split()
_ACTIONS = ("calibration tracking detection registration planning control estimation "
            "mapping inspection scheduling rendering retargeting segmentation").split()
_PLACES = ("warehouse seabed rooftop orchard corridor pipeline shipyard clinic foundry "
           "greenhouse tunnel runway quarry vineyard").split()
_MODES = ("thermal sonar lidar tactile proprioceptive stereo monocular inertial "
          "magnetic ultrasonic capacitive optical").split()


def filler(n, tags=("algorithm",), prefix="f", author_each=True):
    """n unique filler papers whose vocabulary behaves like the real library's."""
    import random
    out = []
    for i in range(n):
        r = random.Random(i)          # seeded per index: stable across runs
        title = (f"{r.choice(_MODES).title()} {r.choice(_ACTIONS).title()} for "
                 f"{r.choice(_PLACES).title()} {r.choice(_SUBJECTS).title()}")
        abstract = " ".join(
            f"{r.choice(_MODES)} {r.choice(_ACTIONS)} of the {r.choice(_SUBJECTS)} "
            f"during {r.choice(_ACTIONS)} in the {r.choice(_PLACES)}."
            for _ in range(4))
        out.append(paper(f"{prefix}{i:03d}", title, abstract,
                         authors=[f"Filler Author {i}"] if author_each else [],
                         tags=list(tags)))
    return out


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    return bool(cond)


def ids(rows):
    return [r["arxiv_id"] for r in rows]


def test_series_key():
    print("series_key: project names, not descriptive titles")
    ok = True
    # A line of work: the leading segment is the series, the rest is the edition.
    for title, want in [
        ("GigaBrain-0: A World Model-Powered VLA", "gigabrain"),
        ("GigaBrain-0.5M*: a VLA That Learns", "gigabrain"),
        ("GigaBrain-WBC-0.5: A Behavior World Model", "gigabrain"),
        ("Being-H0.7: A Latent World-Action Model", "being"),
        ("VGGT-SLAM 2.0: Real-time Dense Reconstruction", "vggt"),
        ("WorldArena 2.0: Extending Benchmarking", "worldarena"),
        ("InternVLA-M1: A Spatially Guided Framework", "internvla"),
    ]:
        got = related.series_key(title)
        ok &= check(got == want, f"{title[:38]!r} -> {got!r}")

    # Descriptive titles must not read as a series. "Self-Correcting VLA" and
    # "Cross-Hand Latent Representation" would otherwise group as self/cross.
    for title in [
        "Self-Correcting VLA: Online Action Repair",
        "Cross-Embodiment Robot Manipulation",
        "Robotic Data Inoculation",
        "A Survey of Vision-Language-Action Models",
        "Learning Dexterous Manipulation from Human Video Demonstrations",
    ]:
        ok &= check(related.series_key(title) is None, f"not a series: {title[:42]!r}")

    # A dimensionality suffix is part of the name, not an edition: stripping it
    # would merge Human3R with Human4K.
    ok &= check(related.series_key("Human3R: Everyone Everywhere") == "human3r",
                "Human3R keeps its 3R")
    ok &= check(related.series_key("Human4K: A Large-Scale Dataset") == "human4k",
                "Human4K keeps its 4K")
    ok &= check(related.series_key("Human3R: x") != related.series_key("Human4K: y"),
                "and the two do not collide")
    return ok


def test_series_groups():
    print("series groups: distinct heads are a series, identical heads are a collision")
    ok = True
    recs = [
        paper("1", "GigaBrain-0: A World Model VLA"),
        paper("2", "GigaBrain-WBC-0.5: A Behavior World Model"),
        # Two unrelated papers that happen to share an acronym.
        paper("3", "SPARK: Skeleton-Parameter Aligned Retargeting"),
        paper("4", "SPARK: Simple Post-training for Adapting Knowledge"),
    ]
    g = related._series_groups(recs)
    ok &= check("gigabrain" in g, "GigaBrain-0 + GigaBrain-WBC-0.5 group together")
    ok &= check(g.get("gigabrain") == {0, 1}, f"both members ({g.get('gigabrain')})")
    ok &= check("spark" not in g,
                "two papers both headed plain 'SPARK' are not a series")
    return ok


def test_series_beats_text():
    print("the series signal recovers a pair no text similarity would find")
    ok = True
    # Deliberately disjoint vocabulary: same project, different subject. This is
    # the real GigaBrain-0 / GigaBrain-WBC-0.5 case, which sits at text rank 637.
    # Both papers draw their wording from the filler banks, in disjoint halves.
    # Inventing fresh vocabulary instead would be worse than unrealistic: words
    # unique to one document are dropped by min_df=2, leaving both vectors
    # nearly empty, and two near-empty vectors score cosine ~1 against each
    # other - the opposite of the "no text overlap" this test needs.
    recs = [
        paper("2510.19430", "GigaBrain-0: A Monocular Rendering Platform",
              "Monocular rendering of the platform during planning in the warehouse. "
              "Stereo segmentation of the array during detection in the orchard.",
              authors=["A One"], tags=["vla", "world-model"]),
        paper("2608.18234", "GigaBrain-WBC-0.5: Sonar Inspection of Crawlers",
              "Sonar inspection of the crawler during retargeting in the pipeline. "
              "Ultrasonic mapping of the actuator during scheduling in the seabed.",
              authors=["B Two"], tags=["humanoid"], published="2026-08-18"),
        *filler(60, tags=["manipulation"]),
    ]
    idx = related.Index(recs)
    rows = idx.related("2510.19430", limit=20)
    hit = [r for r in rows if r["arxiv_id"] == "2608.18234"]
    ok &= check(bool(hit), "the series partner is returned at all")
    if hit:
        r = hit[0]
        ok &= check(r["same_series"], "flagged as the same series")
        ok &= check(not r["shared_authors"], "with no shared authors")
        ok &= check(not r["shared_tags"], "and no shared tags")
        ok &= check(r["text_sim"] < 0.1,
                    f"and low text similarity ({r['text_sim']}) - so only the "
                    f"series signal found it")
        ok &= check("同一系列" in r["why"], "and says so in its reason")
    return ok


def test_author_signal():
    print("shared authors: weighted by rarity, saturating")
    ok = True
    # 60 filler papers, so "in 2 of 62" is genuinely rare (idf 3.4) the way it
    # would be in the real library, and the ubiquitous author's idf is ~0.
    # No text at all on any record, so the author signal is measured on its own.
    # Mixing in prose would not test it: filler abstracts recombined from word
    # banks reach cosine 0.2 against each other, which outweighs any author
    # term and would make this assert about TF-IDF noise instead.
    rest = [paper(f"f{i:03d}", "", "", authors=["Prolific Zero", f"Other {i}"],
                  tags=["algorithm"]) for i in range(60)]
    recs = [
        paper("1", "", "", authors=["Rare One", "Rare Two", "Prolific Zero"],
              tags=["contact-rich"]),
        paper("2", "", "", authors=["Rare One", "Rare Two"], tags=["segmentation"]),
        *rest,
    ]
    idx = related.Index(recs)
    ok &= check(idx.matrix is None, "no text in this fixture, by design")
    ok &= check(idx.author_idf["Rare One"] > 10 * idx.author_idf["Prolific Zero"],
                f"a 2-of-62 author far outweighs a 61-of-62 one "
                f"({idx.author_idf['Rare One']:.2f} vs "
                f"{idx.author_idf['Prolific Zero']:.2f})")
    rows = idx.related("1", limit=20, min_score=0)
    ok &= check(rows and rows[0]["arxiv_id"] == "2",
                f"the two-rare-author paper ranks first (got {ids(rows)[:3]})")
    if rows:
        top = rows[0]
        ok &= check(len(top["shared_authors"]) == 2, "both rare authors reported")
        ok &= check("2 位共同作者" in top["why"], f"reason names the count: {top['why']}")
    # A shared ubiquitous author must not compete with a shared rare pair.
    prolific = [r for r in rows if r["arxiv_id"].startswith("f")]
    if prolific and rows:
        ok &= check(rows[0]["score"] > prolific[0]["score"],
                    f"a rare co-author beats a ubiquitous one "
                    f"({rows[0]['score']} > {prolific[0]['score']})")
    else:
        ok &= check(False, "the ubiquitous-author papers should still be listed")

    # Saturation: ten shared rare authors must not score ten times two.
    many = [paper("q", "", "", authors=[f"R{i}" for i in range(10)], tags=["x"]),
            paper("ten", "", "", authors=[f"R{i}" for i in range(10)], tags=["y"]),
            paper("two", "", "", authors=["R0", "R1"], tags=["z"]),
            *[paper(f"g{i:03d}", "", "", authors=[f"S{i}"], tags=["w"])
              for i in range(60)]]
    mi = related.Index(many)
    got = {r["arxiv_id"]: r["score"] for r in mi.related("q", limit=20, min_score=0)}
    if "ten" in got and "two" in got:
        ratio = got["ten"] / got["two"] if got["two"] else 0
        ok &= check(got["ten"] > got["two"] and ratio < 3,
                    f"10 shared authors beat 2 but not by 5x (ratio {ratio:.1f})")
    else:
        ok &= check(False, f"both candidates listed (got {sorted(got)})")
    return ok


def test_tag_jaccard():
    print("tag overlap: idf-weighted Jaccard, not fraction-of-mine")
    ok = True
    # The query has one tag. Both candidates match it, but one matches on
    # nothing else while the other carries four unrelated tags. Normalising by
    # the query's own tags would score both 1.0.
    recs = [
        paper("q", "Query Paper on Taxel Arrays",
              "Dense taxel array readout for slip detection.", tags=["tactile-sensing"]),
        paper("tight", "Tight Match on Taxel Readout",
              "Slip detection from dense taxel arrays at high rate.",
              tags=["tactile-sensing"]),
        paper("loose", "Loose Match on Many Topics",
              "Slip detection, locomotion, language grounding and planning together.",
              tags=["tactile-sensing", "algorithm", "manipulation", "vla", "humanoid"]),
        *filler(60),
    ]
    idx = related.Index(recs)
    rows = {r["arxiv_id"]: r for r in idx.related("q", limit=20)}
    ok &= check("tight" in rows and "loose" in rows, "both candidates returned")
    if "tight" in rows and "loose" in rows:
        ok &= check(rows["tight"]["score"] > rows["loose"]["score"],
                    f"the focused match scores higher "
                    f"({rows['tight']['score']} > {rows['loose']['score']})")
    return ok


def test_rare_tag_beats_common():
    print("a rare shared tag counts for more than a ubiquitous one")
    ok = True
    recs = [
        paper("q", "Query on Radiance Field Fitting",
              "Fitting a radiance field to handheld capture.", tags=["algorithm", "nerf"]),
        paper("rare", "Rare Tag Match on Volume Rendering",
              "Volume rendering of implicit scene functions.", tags=["nerf"]),
        paper("common", "Common Tag Match on Queue Scheduling",
              "Scheduling batched jobs across heterogeneous accelerators.",
              tags=["algorithm"]),
        *filler(60),
    ]
    idx = related.Index(recs)
    rows = {r["arxiv_id"]: r for r in idx.related("q", limit=30, min_score=0)}
    if "rare" in rows and "common" in rows:
        ok &= check(rows["rare"]["score"] > rows["common"]["score"],
                    f"nerf (1 paper) beats algorithm (22 papers): "
                    f"{rows['rare']['score']} > {rows['common']['score']}")
    else:
        ok &= check(False, f"both candidates returned (got {sorted(rows)})")
    return ok


def test_every_result_has_a_reason():
    print("no result is ever just a number")
    ok = True
    recs = [
        paper("q", "Deformable Object Manipulation",
              "Cloth folding with a bimanual robot using tactile feedback.",
              authors=["X One"], tags=["deformable-objects"]),
        # Same wording, different author, different tag: the pure-text case.
        paper("a", "Cloth Folding by Bimanual Robots",
              "Cloth folding with a bimanual robot using tactile feedback.",
              authors=["Y Two"], tags=["manipulation"]),
        *filler(60, tags=["manipulation"]),
    ]
    idx = related.Index(recs)
    rows = idx.related("q", limit=20)
    ok &= check(bool(rows), "there are results")
    ok &= check(all(r["why"] for r in rows),
                "every result carries at least one reason")
    # The pure-text case: related by wording alone, no author or tag overlap.
    a = [r for r in rows if r["arxiv_id"] == "a"]
    if a:
        ok &= check(not a[0]["shared_authors"] and not a[0]["shared_tags"],
                    "the text-only match shares no author and no tag")
        ok &= check(bool(a[0]["why"]), f"and still explains itself: {a[0]['why']}")
    return ok


def test_ordering_and_shape():
    print("ordering, self-exclusion and the record shape")
    ok = True
    recs = [
        paper("q", "Dexterous In-Hand Rotation",
              "In-hand reorientation with tactile sensing and RL.",
              authors=["A"], tags=["dexterous-hand", "tactile-sensing"]),
        # Identical text and tags, different dates: isolates the recency
        # tiebreak, which is the only thing separating these two.
        paper("new", "Tactile In-Hand Manipulation",
              "In-hand manipulation using tactile sensing and reinforcement learning.",
              authors=["B"], tags=["dexterous-hand", "tactile-sensing"],
              published="2026-11-30"),
        paper("old", "Tactile In-Hand Manipulation",
              "In-hand manipulation using tactile sensing and reinforcement learning.",
              authors=["C"], tags=["dexterous-hand", "tactile-sensing"],
              published="2025-01-15"),
        *filler(60, tags=["humanoid"]),
    ]
    idx = related.Index(recs)
    rows = idx.related("q", limit=20)
    ok &= check("q" not in ids(rows), "the paper itself is never a result")
    scores = [r["score"] for r in rows]
    ok &= check(scores == sorted(scores, reverse=True), "sorted by score, descending")
    ok &= check(all(r["score"] >= related.MIN_SCORE for r in rows),
                "nothing below the score floor")
    if rows:
        need = {"arxiv_id", "url", "title", "authors", "published", "added",
                "score", "text_sim", "why", "shared_authors", "shared_tags",
                "same_series", "tags", "note", "primary"}
        missing = need - set(rows[0])
        ok &= check(not missing, f"every field the panel reads is present ({missing or 'all'})")
    # Equal scores break towards the newer paper.
    pair = [r for r in rows if r["arxiv_id"] in ("new", "old")]
    if len(pair) == 2 and pair[0]["score"] == pair[1]["score"]:
        ok &= check(pair[0]["arxiv_id"] == "new", "equal scores -> newer first")
    return ok


def test_candidate_set_is_exact():
    print("the candidate set never drops a result a full scan would find")
    ok = True
    # Papers that are all mutually similar, so many clear the text floor at
    # once. A fixed "text top N" cutoff loses results here; the floor derived
    # from min_score cannot.
    recs = [paper("q", "Capacitive Tracking of Ankle Actuators",
                  "Capacitive tracking of the ankle during control in the foundry.",
                  tags=["algorithm"])]
    recs += [paper(f"s{i:03d}", "Capacitive Tracking of Ankle Actuators",
                   "Capacitive tracking of the ankle during control in the foundry.",
                   authors=[f"Author {i}"], tags=["algorithm"])
             for i in range(200)]
    idx = related.Index(recs)

    def brute(min_score):
        """Score the whole library, bypassing the candidate set."""
        i = idx.pos["q"]
        sims = idx._text_sims(i)
        out = set()
        for j in range(idx.n):
            if j == i:
                continue
            sa = idx.authors[i] & idx.authors[j]
            st = idx.tags[i] & idx.tags[j]
            same = (idx.series_of.get(i) is not None
                    and idx.series_of.get(j) == idx.series_of.get(i))
            score = 100.0 * (
                related.W_TEXT * min(1.0, float(sims[j]) / related.TEXT_FULL)
                + related.W_AUTHOR * idx._author_score(sa)
                + related.W_TAG * idx._tag_score(idx.tags[i], idx.tags[j], st)
                + (related.W_SERIES if same else 0.0))
            if score >= min_score:
                out.add(recs[j]["arxiv_id"])
        return out

    for ms in (related.MIN_SCORE, 0.0, 5.0, 25.0):
        fast = {r["arxiv_id"] for r in idx.related("q", limit=10 ** 6, min_score=ms)}
        full = brute(ms)
        ok &= check(fast == full,
                    f"min_score={ms}: {len(fast)} results, full scan finds "
                    f"{len(full)}, missed {len(full - fast)}")
    return ok


def test_undated_and_edges():
    print("missing dates and degenerate libraries")
    ok = True
    recs = [
        paper("q", "Study of Suction Grasping",
              "Grasp planning with suction cups on corrugated board.",
              tags=["manipulation"]),
        paper("undated", "Another Suction Grasping Study",
              "Grasp planning with suction cups on corrugated board.",
              tags=["manipulation"], published=""),
        *filler(60, tags=["manipulation"]),
    ]
    idx = related.Index(recs)
    rows = idx.related("q", limit=20)          # must not raise on the date tiebreak
    ok &= check(any(r["arxiv_id"] == "undated" for r in rows),
                "an undated paper is still returned")
    ok &= check(related._date_key("") == 0, "a missing date sorts last, not errors")

    ok &= check(related.Index([]).related("anything") == [], "empty library -> []")
    one = paper("only", "The Only Paper", "Text.", tags=["algorithm"])
    ok &= check(related.Index([one]).related("only") == [], "single paper -> []")
    ok &= check(related.Index([one]).related("nope") == [], "unknown id -> []")
    # No usable text at all: the vectoriser raises on an all-stopword corpus,
    # and the index has to degrade instead of failing the request.
    blank = [paper("a", "", "", tags=["algorithm"], authors=["Z"]),
             paper("b", "", "", tags=["algorithm"], authors=["Z"]),
             paper("c", "", "", tags=["vla"], authors=["Q"])]
    bi = related.Index(blank)
    ok &= check(bi.matrix is None, "a library with no usable text has no matrix")
    ok &= check(bi.related("a") is not None, "and answers instead of raising")
    # 'Z' and 'algorithm' appear in 2 of 3 records here, so they still carry
    # some information and the link scores above zero.
    rows = bi.related("a", min_score=0)
    ok &= check(ids(rows) == ["b"], f"the author/tag link is found ({ids(rows)})")

    # A term present in *every* record has idf 0 by definition - it
    # distinguishes nothing - so a two-paper library that shares everything
    # scores zero. Worth pinning down: it looks like a bug and is not.
    both = [paper("a", "", "", tags=["algorithm"], authors=["Z"]),
            paper("b", "", "", tags=["algorithm"], authors=["Z"])]
    bi2 = related.Index(both)
    ok &= check(bi2.author_idf["Z"] == 0.0 and bi2.tag_idf["algorithm"] == 0.0,
                "an author/tag on every paper has idf 0")
    ok &= check(ids(bi2.related("a", min_score=0)) == ["b"],
                "the link is still reported, at score 0")
    ok &= check(bi2.related("a") == [],
                "and is correctly below the score floor")
    return ok


def main():
    ok = True
    for t in (test_series_key, test_series_groups, test_series_beats_text,
              test_author_signal, test_tag_jaccard, test_rare_tag_beats_common,
              test_every_result_has_a_reason, test_ordering_and_shape,
              test_candidate_set_is_exact, test_undated_and_edges):
        ok &= t()
        print()
    print("ALL PASS" if ok else "FAILURES PRESENT")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
