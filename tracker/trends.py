"""Per-tag trend analysis and forward-looking signals.

Everything here is computed from the tagged library - no model calls, so the
numbers are reproducible and you can check the arithmetic.

An honest caveat that the UI repeats: the library is the set of papers *you
chose to save*. These trends therefore describe the intersection of the field
and your attention, not the field on its own.
"""
import collections
import datetime as dt
import math
import re

from . import library, vocab

WINDOWS = [
    ("近一周", 7),
    ("近一月", 30),
    ("近三月", 90),
    ("近半年", 180),
    ("近一年", 365),
]

TOKEN = re.compile(r"[a-z][a-z0-9\-+]{2,}")

STOP = set("""
the and for with that this from are was were has have had not but all any can could
such other than then they them their there these those through using use used uses
our ours out over per via when where which while who whom whose why will would you
your into more most much new novel only onto also been being both each either else
how however its itself just like made make many may might must need needs now off
one ones onto own paper papers present presents proposed propose proposes provide
provides results result show shows shown since some still take taken task tasks
therefore thus two under until upon very what whether work works yet able about
above across after against among approach approaches based because before between
case cases demonstrate demonstrates different does doing done due during early
baseline baselines percentage points ablation ablations outperform outperforms
outperforming sota improvement improvements strongest compared comparison metric
metrics evaluation evaluations count counts absolute relative gain gains margin
margins respectively achieves achieved reaching reaches yields yielding reduces
reducing increases increasing boost boosts surpasses surpassing exceeds exceeding
validate validates validated verify verifies confirm confirms highlight highlights
reveal reveals indicate indicates suggests showing demonstrating consistently
substantially significantly notably remarkably considerably
effective efficient enable enables end evaluate evaluated even every example
existing experiment experiments extensive first follow following further future
general given high however human including introduce large learn learned learning
less level limited low main method methods model models multiple non novel number
observe obtain often open order outperforms overall particular perform performance
possible potential practical previous problem problems process propose provides
real recent require requires research respectively robot robotic robots same scale
second set sets several significant significantly similar single specific standard
state step steps strong study sufficient suggest support systems terms test
training train trained three time times toward towards train unified various well
without world year years zero also achieve achieves achieving across addition
additional address allow allows already although always among analysis another
applied apply approach available
""".split())


def _tokens(text):
    return [w for w in TOKEN.findall((text or "").lower())
            if w not in STOP and len(w) > 2]


def _text_of(p):
    return f"{p.get('title', '')}. {p.get('abstract', '')}"


def _doc_freq(papers, ngram=(1, 3)):
    """{term: number of papers containing it} over 1-3 grams.

    Phrases are what name a research direction ("latent action pretraining");
    bare unigrams are mostly filler, so they are filtered later by requiring a
    title appearance.
    """
    from sklearn.feature_extraction.text import CountVectorizer
    import numpy as np

    docs = [_text_of(p).lower() for p in papers]
    if not docs:
        return {}, set()
    vec = CountVectorizer(
        ngram_range=ngram, binary=True, lowercase=True,
        stop_words=sorted(STOP | set(CountVectorizer(stop_words="english")
                                     .get_stop_words())),
        token_pattern=r"(?u)\b[a-z][a-z0-9\-+]{2,}\b",
        min_df=1,
    )
    try:
        X = vec.fit_transform(docs)
    except ValueError:          # every document was empty after stopwords
        return {}, set()
    names = vec.get_feature_names_out()
    df = np.asarray(X.sum(axis=0)).ravel()
    freq = {n: int(c) for n, c in zip(names, df)}

    title_words = set()
    for p in papers:
        title_words.update(_tokens(p.get("title", "")))
    return freq, title_words


def _informative(term, title_words):
    """Keep multi-word phrases; keep a single word only if it heads some title."""
    parts = term.split()
    if len(parts) > 1:
        return True
    return term in title_words


def _parse(d):
    try:
        return dt.date.fromisoformat((d or "")[:10])
    except (ValueError, TypeError):
        return None


def load_papers(lib=None):
    """Library papers that have a usable submission date, newest first."""
    out = []
    for p in library.papers(lib):
        d = _parse(p.get("published"))
        if d:
            q = dict(p)
            q["_date"] = d
            out.append(q)
    out.sort(key=lambda p: p["_date"], reverse=True)
    return out


def tags_of(p, secondary=True):
    t = list(p.get("tags") or [])
    if secondary:
        t += list(p.get("tags_secondary") or [])
    return list(dict.fromkeys(t))


def anchor_date(papers):
    """Trends are anchored to the newest paper, not today, so a quiet week in
    your own reading does not look like a collapse in the field."""
    return papers[0]["_date"] if papers else dt.date.today()


def _log_odds(win_counts, win_total, base_counts, base_total,
              title_words=(), prior=0.5, min_n=3):
    """Smoothed log-odds ratio: which terms are distinctive of the window.

    Plain frequency deltas are dominated by common words and plain ratios blow
    up on terms seen once, so both get smoothed by a small prior. Longer phrases
    get a small bonus because they are more specific.
    """
    out = []
    for term, n in win_counts.items():
        if n < min_n or not _informative(term, title_words):
            continue
        b = base_counts.get(term, 0)
        p_win = (n + prior) / (win_total + prior * 2)
        p_base = (b + prior) / (base_total + prior * 2)
        score = math.log(p_win / p_base) * (1 + 0.25 * (len(term.split()) - 1))
        out.append((term, round(score, 3), n, b))
    # Drop a phrase when a longer phrase containing it scores at least as well.
    kept = []
    for term, score, n, b in sorted(out, key=lambda r: -r[1]):
        if any(term != k and term in k for k, _, _, _ in kept):
            continue
        kept.append((term, score, n, b))
    return kept


def _monthly(papers):
    c = collections.Counter(p["_date"].strftime("%Y-%m") for p in papers)
    if not c:
        return []
    months = sorted(c)
    # fill gaps so the sparkline is not misleading
    y, m = (int(x) for x in months[0].split("-"))
    ey, em = (int(x) for x in months[-1].split("-"))
    series = []
    while (y, m) <= (ey, em):
        key = f"{y:04d}-{m:02d}"
        series.append((key, c.get(key, 0)))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return series


def tag_trend(tag, days=30, lib=None, papers=None, secondary=True):
    """What has been happening inside one tag over the last `days`."""
    papers = papers if papers is not None else load_papers(lib)
    tagged = [p for p in papers if tag in tags_of(p, secondary)]
    if not tagged:
        return {"tag": tag, "total": 0, "window_n": 0, "papers": []}

    end = anchor_date(papers)
    w_start = end - dt.timedelta(days=days)
    p_start = w_start - dt.timedelta(days=days)

    win = [p for p in tagged if p["_date"] > w_start]
    prev = [p for p in tagged if p_start < p["_date"] <= w_start]
    base = [p for p in tagged if p["_date"] <= w_start]

    all_win = [p for p in papers if p["_date"] > w_start]
    all_prev = [p for p in papers if p_start < p["_date"] <= w_start]

    win_tok, win_titles = _doc_freq(win)
    base_tok, _ = _doc_freq(base)
    emerging = _log_odds(win_tok, max(len(win), 1), base_tok, max(len(base), 1),
                         title_words=win_titles)

    co_win = collections.Counter()
    for p in win:
        for t in tags_of(p, secondary):
            if t != tag:
                co_win[t] += 1
    co_base = collections.Counter()
    for p in base:
        for t in tags_of(p, secondary):
            if t != tag:
                co_base[t] += 1

    rising = []
    for t, n in co_win.most_common(20):
        share_w = n / max(len(win), 1)
        share_b = co_base.get(t, 0) / max(len(base), 1)
        rising.append({"tag": t, "n": n, "share_now": round(share_w, 3),
                       "share_before": round(share_b, 3),
                       "delta": round(share_w - share_b, 3)})
    rising.sort(key=lambda r: -r["delta"])

    growth = None
    if prev:
        growth = round((len(win) - len(prev)) / len(prev) * 100, 1)

    # Raw counts confound "the field is moving" with "I collected more papers
    # from this period". Share-of-window removes the collection-volume effect,
    # so it is the metric to trust.
    share_now = len(win) / len(all_win) if all_win else 0.0
    share_prev = len(prev) / len(all_prev) if all_prev else 0.0
    share_delta = round((share_now - share_prev) * 100, 2)   # percentage points

    return {
        "tag": tag,
        "facet": vocab.facet_of(tag),
        "total": len(tagged),
        "window_days": days,
        "window_from": w_start.isoformat(),
        "window_to": end.isoformat(),
        "window_n": len(win),
        "prev_n": len(prev),
        "growth_pct": growth,
        "share_now": round(share_now, 4),
        "share_prev": round(share_prev, 4),
        "share_delta_pp": share_delta,
        "window_total": len(all_win),
        "prev_total": len(all_prev),
        "share_all": round(len(tagged) / len(papers), 4) if papers else 0,
        "monthly": _monthly(tagged),
        "emerging_terms": emerging[:12],
        "rising_cotags": rising[:8],
        "thin": len(win) < 5,
        "papers": [
            {"arxiv_id": p["arxiv_id"], "title": p.get("title", ""),
             "published": p["_date"].isoformat(), "note": p.get("note", ""),
             "tags": p.get("tags", [])}
            for p in win[:25]
        ],
    }


# ---------------------------------------------------------------- outlook

# Authors state their own open problems in the abstract. Mining those is
# extractive evidence about what is unsolved, not speculation.
GAP_CUES = re.compile(
    r"\b(remains? (an? )?(open|challenging|difficult|unsolved)"
    r"|still (challenging|limited|an open|lacks?|far from)"
    r"|however[, ]|nevertheless[, ]"
    r"|(is|are|remain) (largely )?(under-?explored|unexplored|understudied)"
    r"|(fail|fails|struggle|struggles|cannot|unable) to"
    r"|limited to|restricted to|do(es)? not generalize"
    r"|requires? (substantial|extensive|large amounts? of|manual)"
    r"|future work|open (problem|question|challenge)"
    r"|bottleneck|key challenge|main (limitation|challenge))\b",
    re.I,
)

SENT = re.compile(r"(?<=[.!?])\s+")


def gap_sentences(papers, limit=40):
    """Sentences where authors say what does not work yet."""
    out = []
    for p in papers:
        for s in SENT.split(p.get("abstract", "") or ""):
            s = s.strip()
            if 40 < len(s) < 320 and GAP_CUES.search(s):
                out.append({"arxiv_id": p["arxiv_id"], "title": p.get("title", ""),
                            "published": p["_date"].isoformat(), "text": s})
                break
    return out[:limit]


def _slope(series, n=3):
    """Mean monthly count over the last n months minus the n before that."""
    vals = [v for _, v in series]
    if len(vals) < 2 * n:
        return None
    recent = sum(vals[-n:]) / n
    before = sum(vals[-2 * n:-n]) / n
    return round(recent - before, 2)


def white_space(papers, tag, secondary=True, min_each=12, max_lift=0.45,
                min_expected=3.0):
    """Tag pairs that are individually common but rarely co-occur.

    Low lift means the field has not combined them much. Combined with a recent
    first co-occurrence, that is where a gap plausibly sits.
    """
    n = len(papers)
    if not n:
        return []
    counts = collections.Counter()
    pair = collections.Counter()
    first_seen = {}
    for p in papers:
        ts = tags_of(p, secondary)
        counts.update(ts)
        for t in ts:
            if t != tag and tag in ts:
                pair[t] += 1
                d = p["_date"]
                if t not in first_seen or d < first_seen[t]:
                    first_seen[t] = d
    if counts.get(tag, 0) < min_each:
        return []

    out = []
    p_tag = counts[tag] / n
    for other, c in counts.items():
        if other == tag or c < min_each or vocab.facet_of(other) == "type":
            continue
        expected = p_tag * (c / n) * n
        observed = pair.get(other, 0)
        # Below ~3 expected papers, observing zero overlap is unremarkable and
        # says nothing about the field.
        if expected < min_expected:
            continue
        lift = observed / expected
        if lift <= max_lift:
            out.append({
                "tag": other, "observed": observed,
                "expected": round(expected, 1), "lift": round(lift, 2),
                "other_total": c,
                "first_together": first_seen[other].isoformat() if other in first_seen else None,
            })
    out.sort(key=lambda r: (r["lift"], -r["other_total"]))
    return out[:8]


def tag_outlook(tag, lib=None, papers=None, secondary=True):
    """Forward-looking signals for one tag. Signals, not prophecy."""
    papers = papers if papers is not None else load_papers(lib)
    tagged = [p for p in papers if tag in tags_of(p, secondary)]
    if not tagged:
        return {"tag": tag, "total": 0}

    series = _monthly(tagged)
    end = anchor_date(papers)

    # Terms that showed up only in this tag's newest papers: the vocabulary the
    # field is currently inventing inside the tag.
    #
    # Split by proportion (newest third vs the rest) rather than by a fixed
    # date. A fixed cutoff leaves tags whose papers are nearly all recent with a
    # baseline of 5-6 papers, against which almost any term looks brand new.
    ordered = sorted(tagged, key=lambda p: p["_date"], reverse=True)
    n_recent = max(5, len(ordered) // 3)
    recent_p, old_p = ordered[:n_recent], ordered[n_recent:]

    frontier, frontier_conf = [], "low"
    if len(old_p) >= 8:
        frontier_conf = "ok" if len(old_p) >= 20 else "thin"
        rec_df, rec_titles = _doc_freq(recent_p)
        old_df, _ = _doc_freq(old_p)
        cand = sorted(
            ({"term": t, "n": n, "before": old_df.get(t, 0)}
             for t, n in rec_df.items()
             if n >= 3 and old_df.get(t, 0) == 0 and _informative(t, rec_titles)),
            key=lambda r: (-r["n"], r["term"]),
        )
        for f in cand:
            if any(f["term"] != s["term"] and f["term"] in s["term"] for s in frontier):
                continue
            frontier.append(f)
        frontier = frontier[:12]

    recent = [p for p in tagged if p["_date"] > end - dt.timedelta(days=90)]

    return {
        "tag": tag,
        "facet": vocab.facet_of(tag),
        "total": len(tagged),
        "monthly": series,
        "momentum_3m": _slope(series, 3),
        "momentum_6m": _slope(series, 6),
        "frontier_terms": frontier,
        "frontier_confidence": frontier_conf,
        "frontier_baseline_n": len(old_p),
        "white_space": white_space(papers, tag, secondary),
        "open_problems": gap_sentences(recent or tagged[:30], limit=12),
        "recent_n": len(recent),
    }


def overview(days=30, lib=None, secondary=True, min_total=8):
    """Every tag ranked by how fast it is moving, for the trends landing page."""
    papers = load_papers(lib)
    idx = collections.Counter()
    for p in papers:
        idx.update(tags_of(p, secondary))

    rows = []
    for tag, total in idx.items():
        if total < min_total:
            continue
        t = tag_trend(tag, days, papers=papers, secondary=secondary)
        rows.append({
            "tag": tag, "facet": t["facet"], "total": total,
            "window_n": t["window_n"], "prev_n": t["prev_n"],
            "growth_pct": t["growth_pct"], "share_now": t["share_now"],
            "share_prev": t["share_prev"], "share_delta_pp": t["share_delta_pp"],
            "share_all": t["share_all"], "thin": t["thin"],
            "monthly": t["monthly"][-14:],
        })
    # Sorted by share shift, not raw growth: see the note in tag_trend.
    rows.sort(key=lambda r: (-r["share_delta_pp"], -r["window_n"]))

    end = anchor_date(papers)
    w_start = end - dt.timedelta(days=days)
    p_start = w_start - dt.timedelta(days=days)
    return {
        "window_days": days,
        "anchor": end.isoformat(),
        "total_papers": len(papers),
        "window_total": sum(1 for p in papers if p["_date"] > w_start),
        "prev_total": sum(1 for p in papers if p_start < p["_date"] <= w_start),
        "rows": rows,
    }
