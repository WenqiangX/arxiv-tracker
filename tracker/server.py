"""Local review UI: confirm which ranked papers are actually interesting.

Accepting a paper writes it into data/labels.json, which feeds straight back
into the positive set on the next run. Rejecting it records an explicit
negative, which the classifier weights heavily.

Binds to 127.0.0.1 only and has no authentication - it is a single-user local
tool and must not be exposed on a shared interface.
"""
import datetime as dt

from flask import Flask, jsonify, render_template, request

from . import (config, history, jsonl, library, llm, record, related, store,
               trends, vocab)
from .util import log

app = Flask(__name__)


@app.template_filter("facet")
def _facet_filter(tag):
    """Which of the three facets a tag belongs to, for colour-coding."""
    return vocab.facet_of(tag)


@app.template_filter("pct")
def _pct_filter(v, nd=1):
    return "—" if v is None else f"{v * 100:.{nd}f}%"


def _queue():
    q = store.load_candidates()
    labels = store.load_labels()
    items = []
    for it in q.get("items", []):
        it = dict(it)
        lab = labels.get(it["arxiv_id"], {})
        it["label"] = lab.get("label")
        it["note"] = lab.get("note", "")
        # A deleted paper reads as "reject" like any other, but the card says
        # which it was: a tombstone travels to the other machine and cannot be
        # undone with `u`, so showing it as a plain reject would mislead.
        it["dropped"] = bool(lab.get("dropped"))
        it["drop_reason"] = lab.get("reason", "")
        items.append(it)
    # Unjudged first, each group by model rank.
    items.sort(key=lambda i: (i["label"] is not None, i.get("rank") or 10**6))
    return q, items


@app.route("/")
def index():
    q, items = _queue()
    pending = [i for i in items if not i["label"]]
    return render_template(
        "index.html",
        items=items,
        generated=q.get("generated") or "never",
        stats=q.get("stats", {}),
        pending=len(pending),
        categories=", ".join(q.get("params", {}).get("categories", config.CATEGORIES)),
    )


@app.post("/api/label")
def api_label():
    d = request.get_json(force=True)
    aid = (d.get("arxiv_id") or "").strip()
    label = d.get("label")
    if not aid:
        return jsonify(error="arxiv_id required"), 400
    if label not in ("accept", "reject", None):
        return jsonify(error="label must be accept, reject or null"), 400
    store.set_label(aid, label, note=(d.get("note") or "").strip())
    labels = store.load_labels()
    return jsonify(
        ok=True,
        accepted=sum(1 for v in labels.values() if v["label"] == "accept"),
        rejected=sum(1 for v in labels.values() if v["label"] == "reject"),
    )


def _enriched(ids, meta, notes=None):
    out = []
    for aid in ids:
        r = meta.get(aid)
        if r and r.get("title") and not r.get("missing"):
            r = dict(r)
            if notes is not None:
                r["note"] = notes.get(aid, "")
            out.append(r)
    return out


@app.post("/api/rerank")
def api_rerank():
    """Re-score this week's whole pool with the labels just collected.

    Works on the full pool rather than the visible queue, so papers that were
    below the cutoff can be promoted once the model knows more.
    """
    from .ranker import Ranker

    q = store.load_candidates()
    pool_ids = q.get("pool_ids") or [i["arxiv_id"] for i in q.get("items", [])]
    if not pool_ids:
        return jsonify(error="no candidate pool - run './arxiv-tracker run' first"), 400

    meta = store.load_meta()
    hist = history.parse()
    notes = {h["arxiv_id"]: h["note"] for h in hist}
    labels = store.load_labels()

    pos = _enriched(sorted(store.positive_ids(hist)), meta, notes)
    if not pos:
        return jsonify(error="no positives available"), 400
    negs = _enriched(sorted(store.negative_ids()), meta)

    pending_ids = [a for a in pool_ids if a not in labels]
    if not pending_ids:
        return jsonify(ok=True, changed=0, message="every candidate has been judged")

    pos_ids = {p["arxiv_id"] for p in pos}
    bg = _enriched([a for a in (q.get("bg_ids") or pool_ids) if a not in pos_ids], meta)
    pending = _enriched(pending_ids, meta)

    ranked = Ranker(pos, pending, negs, bg).rank()
    top = q.get("params", {}).get("top") or config.DEFAULT_TOP

    # Keep already-judged papers visible so the user can review their own calls.
    judged = [i for i in q.get("items", []) if i["arxiv_id"] in labels]
    q["items"] = judged + ranked[:top]
    q["reranked"] = dt.datetime.now().isoformat(timespec="seconds")
    q.setdefault("stats", {})["rejects"] = len(negs)
    store.save_candidates(q)
    return jsonify(ok=True, changed=len(ranked), queued=len(ranked[:top]))


@app.post("/api/export")
def api_export():
    """Append accepted papers that are not yet in Paper_Reading.txt, in its own format."""
    labels = store.load_labels()
    meta = store.load_meta()
    in_txt = {h["arxiv_id"] for h in history.parse()}
    added = []
    for aid, v in sorted(labels.items(), key=lambda kv: kv[1].get("ts", "")):
        if v.get("label") != "accept" or aid in in_txt:
            continue
        m = meta.get(aid, {})
        ts = v.get("ts", "")
        history.append_entry({
            "url": f"https://arxiv.org/abs/{aid}",
            "note": v.get("note") or m.get("title", ""),
            "date": ts[:10] or dt.date.today().isoformat(),
            "time": ts[11:16] or "00:00",
            "author": "arxiv-tracker",
        })
        added.append(aid)
    return jsonify(ok=True, added=added, count=len(added))


# ----------------------------------------------------------- library page

def _library_view(adjacent=False):
    """Render one shelf of the library: the main one, or the side branches.

    Two shelves, one template. The flag partitions the reading list, so a paper
    appears on exactly one of them and marking it moves it across. That is the
    whole point of the mark being visible: a badge on a card in the same list
    was too quiet to act as a decision.

    The tag cloud counts only the shelf it sits above. It is the filter control
    for the list underneath, so a count that included the other shelf would
    promise papers that clicking it cannot show. The trends page is where the
    whole library is counted together, side branches included.
    """
    lib = library.load()
    papers = [p for p in trends.load_papers(lib)
              if bool(p.get("adjacent")) == adjacent]
    undated = [p for p in library.papers(lib)
               if not p.get("published") and bool(p.get("adjacent")) == adjacent]
    # How many are on the other shelf, for the link across to it.
    other = sum(1 for p in library.papers(lib)
                if bool(p.get("adjacent")) != adjacent)

    counts = {}
    for p in papers:
        for t in trends.tags_of(p):
            counts[t] = counts.get(t, 0) + 1

    cloud = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    hi = cloud[0][1] if cloud else 1
    cloud = [{"tag": t, "n": n, "facet": vocab.facet_of(t),
              "weight": round(0.75 + 1.45 * (n / hi) ** 0.5, 3)} for t, n in cloud]

    rows = [{
        "arxiv_id": p["arxiv_id"], "url": p["url"], "title": p.get("title", ""),
        "note": p.get("note", ""), "published": p.get("published", ""),
        "added": p.get("added", ""), "primary": p.get("primary", ""),
        "tags": p.get("tags", []), "tags_secondary": p.get("tags_secondary", []),
        "manual": p.get("tags_source") == "manual",
        "adjacent": bool(p.get("adjacent")),
    } for p in papers]

    return render_template(
        "library.html", rows=rows, cloud=cloud,
        total=len(rows), undated=len(undated),
        updated=lib.get("updated") or "never",
        facets=vocab.FACETS,
        facet_map={t: vocab.facet_of(t) for t in vocab.all_tag_names()},
        shelf_adjacent=adjacent, other_count=other,
    )


@app.route("/library")
def library_page():
    return _library_view(adjacent=False)


@app.route("/library/adjacent")
def library_adjacent_page():
    """The side-branch shelf: papers you kept but set aside."""
    return _library_view(adjacent=True)


@app.get("/api/related/<path:arxiv_id>")
def api_related(arxiv_id):
    """Papers in the library related to this one, for the side panel.

    GET on purpose: it is a read, so the browser and the back button can cache
    it. Computed on demand - the whole library indexes in 0.3s and a query
    takes ~3ms, which is well under the cost of storing a neighbour graph that
    would then have to be merged across machines.
    """
    arxiv_id = (arxiv_id or "").strip()
    if not arxiv_id:
        return jsonify(error="arxiv_id required"), 400
    limit = request.args.get("limit", type=int) or related.DEFAULT_LIMIT
    limit = max(1, min(limit, 100))
    idx = related.get_index()
    if arxiv_id not in idx.pos:
        return jsonify(error="unknown paper"), 404
    rows = idx.related(arxiv_id, limit=limit)
    me = idx.papers[idx.pos[arxiv_id]]
    return jsonify(
        ok=True,
        arxiv_id=arxiv_id,
        title=me.get("title", ""),
        series=idx.series_of.get(idx.pos[arxiv_id]),
        total=len(rows),
        items=rows,
    )


# ----------------------------------------------------------- trends page

@app.route("/trends")
def trends_page():
    days = request.args.get("days", type=int) or 90
    tag = request.args.get("tag") or ""
    ov = trends.overview(days=days)
    detail = trend = outlook = None
    if tag:
        papers = trends.load_papers()
        trend = trends.tag_trend(tag, days=days, papers=papers)
        outlook = trends.tag_outlook(tag, papers=papers)
        detail = tag
    return render_template(
        "trends.html", overview=ov, days=days, windows=trends.WINDOWS,
        tag=detail, trend=trend, outlook=outlook, llm_ready=llm.available(),
    )


@app.post("/api/narrate")
def api_narrate():
    """Turn the computed signals into prose. Opt-in; needs ANTHROPIC_API_KEY."""
    if not llm.available():
        return jsonify(error="ANTHROPIC_API_KEY 未设置，这个功能是可选的"), 400
    d = request.get_json(force=True)
    tag = (d.get("tag") or "").strip()
    kind = d.get("kind") or "trend"
    days = int(d.get("days") or 90)
    if not tag:
        return jsonify(error="tag required"), 400
    papers = trends.load_papers()
    trend = trends.tag_trend(tag, days=days, papers=papers)
    if not trend.get("total"):
        return jsonify(error=f"没有 {tag} 标签的论文"), 404
    outlook = trends.tag_outlook(tag, papers=papers)
    try:
        text = (llm.narrate_outlook(trend, outlook) if kind == "outlook"
                else llm.narrate_trend(trend, outlook))
    except RuntimeError as e:
        return jsonify(error=str(e)), 502
    return jsonify(ok=True, text=text)


@app.post("/api/retag")
def api_retag():
    """Re-apply the vocabulary. Hand-edited tags are preserved."""
    d = request.get_json(silent=True) or {}
    res = library.sync(retag_all=bool(d.get("retag", True)))
    related.invalidate()
    return jsonify(ok=True, **{k: (len(v) if isinstance(v, list) else v)
                               for k, v in res.items()})


@app.post("/api/paper-tags")
def api_paper_tags():
    """Edit one paper's tags from the UI; marks it manual so syncs respect it."""
    d = request.get_json(force=True)
    aid = (d.get("arxiv_id") or "").strip()
    tags = d.get("tags")
    if not aid or not isinstance(tags, list):
        return jsonify(error="arxiv_id and tags[] required"), 400
    tags = [str(t).strip() for t in tags if str(t).strip()][:vocab.MAX_TAGS]
    recs = library.load_records()
    if aid not in recs:
        return jsonify(error="unknown paper"), 404
    recs[aid]["tags"] = tags
    recs[aid]["tags_source"] = "manual"
    # Stamp it, or the merge cannot tell this edit from the automatic result and
    # a retag on the other machine could overwrite it.
    record.touch(recs[aid])
    library.save_records(recs)
    # Tags are one of the four relatedness signals, so the index is now stale.
    # It also keys on the library file's mtime, but invalidating here does not
    # depend on the filesystem's timestamp resolution.
    related.invalidate()
    return jsonify(ok=True, tags=tags)


@app.post("/api/adjacent")
def api_adjacent():
    """Mark a paper as 旁支 - interesting, but off your current line of work.

    Not a rejection and not a deletion: the paper stays in the reading list and
    keeps counting in the tag cloud and the trends. It sinks to the bottom of
    the listing and the downloader stops fetching its PDF.
    """
    d = request.get_json(force=True)
    aid = (d.get("arxiv_id") or "").strip()
    if not aid:
        return jsonify(error="arxiv_id required"), 400
    flag = d.get("adjacent", True)
    if not isinstance(flag, bool):
        return jsonify(error="adjacent must be true or false"), 400
    res = library.set_adjacent(aid, flag)
    if res is None:
        return jsonify(error="unknown paper"), 404
    if res.get("refused"):
        return jsonify(error=f"只有阅读列表里的论文可以标记旁支"
                             f"（这篇是 {res['status']}）"), 409
    # The flag is not one of the relatedness signals, so the index stays valid.
    return jsonify(ok=True, **res)


@app.post("/api/drop")
def api_drop():
    """Delete a paper, recording a tombstone that travels to the other machine."""
    d = request.get_json(force=True)
    aid = (d.get("arxiv_id") or "").strip()
    if not aid:
        return jsonify(error="arxiv_id required"), 400
    res = library.drop(aid, reason=(d.get("reason") or "").strip())
    if res is None:
        return jsonify(error="unknown paper"), 404
    related.invalidate()
    return jsonify(ok=True, **res)


@app.post("/api/snapshot")
def api_snapshot():
    """Refresh papers.jsonl so it is ready to copy to the other machine."""
    return jsonify(ok=True, **library.export_snapshot())


@app.get("/api/sync-state")
def api_sync_state():
    """What the library page shows about cross-machine state."""
    mine, _ = jsonl.read(config.library_path())
    base, _ = jsonl.read(config.synced_path())
    pending = sum(1 for a, r in mine.items()
                  if record.human_view(r) != record.human_view(base.get(a, {})))
    rpt = store.read_json(config.merge_report_path(), None) or {}
    return jsonify(
        device=record.device_id(),
        pending=pending,
        exchange=config.exchange_path().name,
        last_merge=rpt.get("merged_at"),
        conflicts=len(rpt.get("conflicts") or []),
    )


def serve(host="127.0.0.1", port=5173, debug=False):
    log(f"review UI on http://{host}:{port}  (local only, no auth)")
    app.run(host=host, port=port, debug=debug)
