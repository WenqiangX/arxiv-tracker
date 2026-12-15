"""Command line entry point."""
import argparse
import json
import sys
from pathlib import Path

from . import (config, diff, downloader, history, jsonl, library, merge,
               migrate, pipeline, record, related, store, tagger, trends, vocab)
from .util import log, setup_console


def cmd_run(a):
    items = pipeline.run(days=a.days, top=a.top, categories=a.cat,
                         show=a.show, max_fetch=a.max_fetch)
    if not items:
        return
    print(f"\nTop {min(a.preview, len(items))} of {len(items)} queued:\n")
    for i, it in enumerate(items[:a.preview], 1):
        cats = ",".join(it.get("listed_in", []))
        print(f"{i:>3}. [{it['score']:>5}] {it['title'][:88]}")
        print(f"      {it['url']}  {cats}  {it.get('announced') or ''}")
        if it.get("why"):
            print(f"      terms: {', '.join(it['why'][:6])}")
    print("\nReview them: ./arxiv-tracker ui")


def cmd_ui(a):
    from .server import serve
    if getattr(a, "open", False):
        # A timer rather than opening first: the browser needs the server to be
        # listening, and app.run() blocks, so the wait has to happen off-thread.
        # Works the same on every platform, which a .cmd background trick would not.
        import threading
        import webbrowser
        url = f"http://{'127.0.0.1' if a.host == '0.0.0.0' else a.host}:{a.port}"
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    serve(host=a.host, port=a.port)


def _mb(path):
    return f"{path.stat().st_size / 1048576:.2f} MB" if path.exists() else "absent"


def cmd_stats(a):
    try:
        hist = history.parse()
    except OSError:
        hist = []
    recs = library.load_records()
    counts = {}
    for r in recs.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    meta = store.load_meta()
    q = store.load_candidates()

    print(f"Paper_Reading.txt entries : {len(hist)}")
    print(f"Reading list (saved)      : {counts.get(record.SAVED, 0)}")
    print(f"Rejected                  : {counts.get(record.REJECTED, 0)}")
    print(f"Deleted (tombstones)      : {counts.get(record.DROPPED, 0)}")
    print(f"Positive set (total)      : {len(store.positive_ids(hist))}")
    print(f"Metadata cached           : {len(meta)}  (local only, not synced)")
    print(f"Queue generated           : {q.get('generated')}")
    print(f"Queue size                : {len(q.get('items', []))}")
    if q.get("stats"):
        print(f"Last run stats            : {json.dumps(q['stats'], ensure_ascii=False)}")

    print(f"\nthis machine              : {record.device_id()}")
    print(f"local authority           : {config.library_path().name}  "
          f"{_mb(config.library_path())}")
    print(f"exchange file             : {config.exchange_path().name}  "
          f"{_mb(config.exchange_path())}")
    print(f"merge base                : {config.synced_path().name}  "
          f"{_mb(config.synced_path())}")

    mine, _ = jsonl.read(config.library_path())
    base, _ = jsonl.read(config.synced_path())
    pending = sum(1 for a2, r in mine.items()
                  if record.human_view(r) != record.human_view(base.get(a2, {})))
    if pending:
        print(f"\nlocal changes since the last sync: {pending} record(s)")
        print("Run './arxiv-tracker sync' to fold them into papers.jsonl before copying.")
    rpt = store.read_json(config.merge_report_path(), None)
    if rpt:
        print(f"last merge                : {rpt.get('merged_at')}  "
              f"({len(rpt.get('conflicts') or [])} conflicts)")


def cmd_enrich(a):
    pos, _ = pipeline.build_positives(max_fetch=a.max_fetch)
    log(f"done: {len(pos)} history papers have English metadata")


def cmd_export(a):
    labels = store.load_labels()
    meta = store.load_meta()
    in_txt = {h["arxiv_id"] for h in history.parse()}
    todo = [(k, v) for k, v in sorted(labels.items(), key=lambda kv: kv[1].get("ts", ""))
            if v.get("label") == "accept" and k not in in_txt]
    if not todo:
        print("nothing to append")
        return
    for aid, v in todo:
        ts = v.get("ts", "")
        history.append_entry({
            "url": f"https://arxiv.org/abs/{aid}",
            "note": v.get("note") or meta.get(aid, {}).get("title", ""),
            "date": ts[:10], "time": ts[11:16], "author": "arxiv-tracker",
        })
    print(f"appended {len(todo)} entries to {config.HISTORY_TXT.name}")


def _kb(n):
    return f"{n / 1048576:.2f} MB" if n >= 1048576 else f"{n / 1024:.0f} KB"


def cmd_incoming(a):
    """Inspect papers.jsonl against the local library without changing anything."""
    d = diff.inspect()
    ex, lib = d["exchange"], d["library"]

    if getattr(a, "json", False):
        print(json.dumps(d, ensure_ascii=False, indent=1))
        return 0 if ex["exists"] else 1

    if not ex["exists"]:
        print(f"{ex['name']} is not here.")
        print(f"Copy it from your other machine into {config.ROOT}, then run this again.")
        return 1

    print(f"=== {ex['name']} ===")
    print(f"  records        : {ex['records']}  "
          f"({', '.join(f'{k} {v}' for k, v in sorted(ex['status_counts'].items()))})")
    print(f"  size           : {_kb(ex['bytes'])}")
    print(f"  written by     : {ex['device'] or 'unknown (no header)'}"
          f"{'  <- this machine' if d['is_own_snapshot'] else ''}")
    print(f"  written at     : {ex['exported'] or 'unknown'}")

    print(f"\n=== {lib['name']} (this machine, authoritative) ===")
    print(f"  records        : {lib['records']}  "
          f"({', '.join(f'{k} {v}' for k, v in sorted(lib['status_counts'].items()))})")
    print(f"  this machine   : {d['device']}")
    if not d["base"]["exists"]:
        print(f"  merge base     : {d['base']['name']} absent - the first sync has "
              f"no common ancestor, so more fields will look like conflicts")
    else:
        print(f"  merge base     : {d['base']['records']} records, "
              f"{_kb(d['base']['bytes'])}")

    print(f"\n  net            : {ex['records'] - lib['records']:+d} records "
          f"in {ex['name']} vs here")

    if d["truncated"]:
        print(f"\n  WARNING: the header claims {ex['count_claimed']} records but "
              f"{ex['records']} parsed.")
        print("  The copy is probably incomplete. Copy it again before syncing.")
    elif not ex["records"]:
        # A present-but-empty file is almost always a copy that went wrong; the
        # merge would correctly do nothing, which looks the same as "no news".
        print("\n  WARNING: this file has no records at all. That is almost always")
        print("  a failed copy - syncing it would bring in nothing. Copy it again.")
    if d["is_own_snapshot"]:
        print(f"\n  Note: this file was written by THIS machine, so it is your own")
        print("  snapshot, not something from the other one. Nothing will come in.")
    elif not d["device_known"]:
        print(f"\n  Note: no device in the header, so which machine wrote this file")
        print("  cannot be determined (it predates the header field).")
    if d["vocab_mismatch"]:
        print("\n  Note: the two machines have different tag vocabularies. Tags are")
        print("  recomputed locally after a merge, so nothing is lost.")

    secs = d["sections"]
    total = sum(len(v) for v in secs.values())
    print(f"\n=== differences ({total}) ===")
    if not total:
        print("  none - the two files agree on every paper.")
    for key, label in diff.SECTIONS:
        items = secs[key]
        if not items:
            continue
        print(f"\n  {label}: {len(items)}")
        for it in items[:a.limit]:
            # A tombstone is stripped to its id, so there may be no title to
            # show; printing the id twice just makes the row harder to scan.
            title = "" if it["title"] == it["arxiv_id"] else it["title"][:64]
            line = f"    {it['arxiv_id']}  {title}".rstrip()
            if key == "status_change":
                line += f"   [{it['mine_status']} -> {it['their_status']}]"
            elif key == "field_change":
                line += f"   [{', '.join(it['fields'])}]"
            elif it.get("reason"):
                line += f"   ({it['reason'][:40]})"
            print(line)
        if len(items) > a.limit:
            print(f"    ... {len(items) - a.limit} more (--limit {len(items)} to see all)")

    # The asymmetry people get wrong, stated where they will read it.
    if secs["local_only"]:
        print(f"\n  '{dict(diff.SECTIONS)['local_only']}' is not a deletion: a paper")
        print("  missing from that file means that machine never saw it. Those stay.")
        print("  Real deletions arrive as tombstones, listed above.")

    mp = d["merge"]
    if mp:
        print(f"\n=== what 'sync' would do ===")
        print(f"  library after  : {mp['total']} records  "
              f"({', '.join(f'{k} {v}' for k, v in sorted(mp['status_counts'].items()))})")
        print(f"  added here     : {mp['incoming_new']}")
        print(f"  changed here   : {mp['changed']}")
        print(f"  conflicts      : {len(mp['conflicts'])}")
        for c in mp["conflicts"][:a.limit]:
            print(f"    {c['arxiv_id']}  {c['field']}: would keep "
                  f"{c['won']} ({c['reason']})")
        if len(mp["conflicts"]) > a.limit:
            print(f"    ... {len(mp['conflicts']) - a.limit} more")
        print("\n  Nothing was written. Run './arxiv-tracker sync' to apply this,")
        print("  or './arxiv-tracker sync --dry-run' to also preview the txt import.")
    return 0


def cmd_sync(a):
    # Four ways to arrive here, and only the last is an error:
    #   both files present  -> a normal merge
    #   only the library    -> absorb the txt, refresh the exchange file
    #   only papers.jsonl   -> first run on a new machine: adopt it wholesale
    #   neither             -> nothing to work from
    has_lib = config.library_path().exists()
    has_exchange = config.exchange_path().exists()
    if not has_lib and not has_exchange:
        if config.LIBRARY_JSON.exists():
            log(f"no {config.library_path().name} yet - run "
                f"'./arxiv-tracker migrate' once to convert the old JSON files")
        else:
            log(f"nothing to sync: neither {config.library_path().name} nor "
                f"{config.exchange_path().name} exists.")
            log(f"Copy papers.jsonl from your other machine into "
                f"{config.ROOT}, then run this again.")
        return 1
    if not has_lib:
        log(f"first run on this machine: adopting {config.exchange_path().name}")

    res = library.sync(retag_all=a.retag, max_fetch=a.max_fetch, dry_run=a.dry_run)

    if res.get("dry_run"):
        print("dry run - nothing was written\n")
    print(merge.describe(res))
    if res.get("txt_added"):
        print(f"  new from {config.HISTORY_TXT.name}     : {len(res['txt_added'])}  "
              f"{', '.join(res['txt_added'][:6])}"
              f"{' ...' if len(res['txt_added']) > 6 else ''}")
    if res.get("txt_notes_updated"):
        print(f"  notes updated from the txt : {len(res['txt_notes_updated'])}")
    if res.get("retagged"):
        print(f"  retagged                   : {len(res['retagged'])}")
    if res.get("tombstones"):
        print(f"  tombstones (treated as 已拒绝): {res['tombstones']}")
        print("  Deleted papers count as rejects everywhere a decision is read:")
        print("  the review queue shows them under 已拒绝, a re-rank leaves them")
        print("  alone, and the ranker keeps them as explicit negatives.")
    if res.get("vocab_mismatch"):
        print("\n  note: the other machine has a different tag vocabulary. Tags were")
        print("  recomputed locally, so nothing is lost; the two will agree once")
        print("  both machines run the same vocab.py.")
    if not res.get("dry_run"):
        print(f"\n  ready to copy: {config.exchange_path().name}")
    return 0


def cmd_migrate(a):
    p = migrate.plan()
    if p["already_migrated"] and not a.force:
        print(f"{config.library_path().name} already exists - nothing to do.")
        print("Pass --force to rebuild it from the old JSON files.")
        return 0
    print(f"migrating: {p['library_json']} papers from library.json, "
          f"{p['accepts']} accepts, {p['rejects']} rejects "
          f"-> about {p['expected_records']} records")
    res = migrate.run(force=a.force)
    print(f"\n  {res['records']} records written "
          f"({res['saved']} saved, {res['rejected']} rejected)")
    if res["accept_only"]:
        print(f"  {res['accept_only']} accepted in the UI but not yet in the txt")
    if res["skipped_no_metadata"]:
        print(f"  {len(res['skipped_no_metadata'])} skipped for want of cached metadata: "
              f"{', '.join(res['skipped_no_metadata'][:5])}")
    print(f"\n  local authority : {config.library_path()}")
    print(f"  merge base      : {config.synced_path().name}")
    print(f"  copy this file  : {config.exchange_path()}")
    print("\nThe old JSON files were left untouched; delete data/library.jsonl to revert.")
    return 0


def cmd_drop(a):
    res = library.drop(a.arxiv_id, reason=a.reason or "")
    if res is None:
        print(f"{a.arxiv_id} is not in the library")
        return 1
    print(f"dropped {a.arxiv_id} (was {res['was']})")
    print("A tombstone was recorded, so the deletion travels to your other machine.")
    return 0


def cmd_snapshot(a):
    res = library.export_snapshot()
    print(f"{res['records']} records -> {res['path']}  ({res['bytes'] / 1048576:.2f} MB)")
    return 0


def _hms(seconds):
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m {s % 60}s"
    return f"{s // 3600}h {(s % 3600) // 60}m"


def cmd_download(a):
    """Fetch the PDFs of papers you kept, skipping anything already on disk."""
    directory = Path(a.dir).expanduser() if a.dir else config.pdf_dir()

    if a.status:
        st = downloader.status(directory=directory)
        print(f"directory      : {st['directory']}"
              f"{'' if st['exists'] else '  (not created yet)'}")
        print(f"saved papers   : {st['saved']}")
        print(f"downloaded     : {st['downloaded']}")
        print(f"still to fetch : {st['pending']}"
              f"   (about {_hms(st['pending'] * a.sleep)} at {a.sleep:g}s apart)")
        print(f"on disk        : {st['files']} file(s), {_kb(st['bytes'])}")
        if st["adjacent"]:
            got = st["adjacent_downloaded"]
            print(f"side branch    : {st['adjacent']} paper(s) marked 旁支"
                  + (f", {got} already on disk" if got else ""))
            print("                 excluded from the counts above; "
                  "--include-adjacent fetches them")
        if st["partials"]:
            print(f"part-downloaded: {len(st['partials'])}, {_kb(st['partial_bytes'])}"
                  f"  (these resume on the next run)")
        if st["stale"]:
            print(f"now rejected   : {st['stale']} file(s) whose paper you have since "
                  f"rejected or deleted")
            print("                 nothing is removed; './arxiv-tracker download "
                  "--list-stale' lists them")
        return 0

    if a.rename:
        rows = downloader.rename_existing(directory=directory, dry_run=a.dry_run)
        if not rows:
            print(f"every PDF in {directory} already follows "
                  f"<arxiv_id>-<title>.pdf")
            return 0
        print(f"{len(rows)} file(s) to rename"
              f"{' (dry run)' if a.dry_run else ''}:\n")
        for r in rows:
            print(f"  {r['from']}")
            print(f"    -> {r['to']}" + (f"   SKIPPED: {r['error']}"
                                         if r["error"] else ""))
        skipped = [r for r in rows if r["error"]]
        if skipped:
            print(f"\n  {len(skipped)} skipped; resolve those by hand.")
        return 0

    if a.list_stale:
        rows = downloader.stale(directory=directory)
        if not rows:
            print("no downloaded PDF belongs to a rejected or deleted paper.")
            return 0
        print(f"{len(rows)} file(s) whose paper is no longer in the reading list.")
        print("Nothing here is deleted - this is a list for you to act on.\n")
        for r in rows:
            print(f"  {_kb(r['bytes']):>9}  [{r['status']}]  {r['filename']}")
        print(f"\n  they are all in {directory}")
        return 0

    sel = downloader.select(tags=a.tag, ids=a.id, directory=directory, limit=a.limit,
                            include_adjacent=a.include_adjacent)
    for u in sel["unknown"]:
        log(f"  note: {u} is not in the library")
    for s in sel["skipped"]:
        log(f"  skipping {s['arxiv_id']}: {s['reason']}")

    if not sel["todo"]:
        print(f"nothing to download. {len(sel['already'])} of the selected papers "
              f"are already in {directory}")
        return 0

    print(f"{len(sel['todo'])} paper(s) to download into {directory}")
    print(f"{len(sel['already'])} already there; rejected and deleted papers are skipped"
          + ("" if a.include_adjacent else ", 旁支 too"))
    print(f"{a.sleep:g}s between requests (arxiv.org/robots.txt asks for "
          f"Crawl-delay: {config.PDF_SLEEP:g}), so about "
          f"{_hms(len(sel['todo']) * a.sleep)}")
    print("Ctrl+C is safe: a part-downloaded file resumes on the next run.\n")

    if a.dry_run:
        for i, r in enumerate(sel["todo"][:a.preview], 1):
            print(f"{i:>4}. {r['arxiv_id']}  {r.get('published') or '—'}  "
                  f"{r.get('title', '')[:70]}")
        if len(sel["todo"]) > a.preview:
            print(f"      ... {len(sel['todo']) - a.preview} more")
        print("\ndry run - nothing was downloaded")
        return 0

    if a.sleep < config.PDF_SLEEP:
        log(f"  warning: {a.sleep:g}s is below the Crawl-delay of "
            f"{config.PDF_SLEEP:g}s that arxiv.org/robots.txt asks for.")

    def event(kind, d):
        if kind == "start":
            print(f"[{d['n']}/{d['total']}] {d['arxiv_id']}  {d['title'][:58]}")
            return
        if d["status"] == "done":
            extra = f", resumed from {_kb(d['resumed_from'])}" if d.get("resumed") else ""
            print(f"          ok  {_kb(d.get('bytes', 0))}{extra}"
                  f"  -> {d.get('filename', '')}")
        elif d["status"] == "exists":
            print(f"          already downloaded")
        else:
            print(f"          FAILED: {d.get('error', 'unknown')}")

    res = downloader.run(tags=a.tag, ids=a.id, directory=directory,
                         sleep=a.sleep, limit=a.limit, on_event=event,
                         include_adjacent=a.include_adjacent)

    print(f"\n  downloaded : {len(res['done'])}")
    print(f"  failed     : {len(res['failed'])}")
    for f in res["failed"][:10]:
        print(f"    {f['arxiv_id']}: {f.get('error', '')}")
    if len(res["failed"]) > 10:
        print(f"    ... {len(res['failed']) - 10} more")
    st = downloader.status(directory=directory)
    print(f"  still to go : {st['pending']}")
    if res["failed"]:
        print("\n  Run the command again to retry the failures; finished papers")
        print("  are not downloaded twice.")
    # Failures alone are not an error exit: a long batch that fetched most of
    # the papers succeeded at what it was asked to do, and the weekly cron
    # should not report a red run because one paper timed out.
    return 0


def cmd_tags(a):
    lib = library.load()
    if a.explain:
        p = lib["papers"].get(a.explain)
        if not p:
            print(f"{a.explain} is not in the library")
            return
        print(f"{p['title']}\n")
        print(f"  assigned : {p.get('tags')}  ({p.get('tags_source')})")
        print(f"  auto     : {p.get('tags_auto')}")
        print(f"  secondary: {p.get('tags_secondary')}\n")
        print(f"  evidence (score, facet, tier); score must reach "
              f"{vocab.MIN_SCORE} to claim a slot:")
        for n, s, f, t in tagger.explain(p["title"], p["abstract"]):
            mark = "  " if s >= vocab.MIN_SCORE else " x"
            print(f"   {mark} {s:>4}  {f:<10} tier {t}  {n}")
        print("    x = below the evidence threshold, ignored")
        return

    idx = library.tag_index(lib, include_secondary=not a.primary_only)
    rows = sorted(idx.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    manual = sum(1 for p in library.papers(lib) if p.get("tags_source") == "manual")
    print(f"{len(library.papers(lib))} papers, {len(rows)} tags in use, "
          f"{manual} hand-edited\n")
    for tag, ids in rows:
        if len(ids) < a.min:
            continue
        print(f"  {len(ids):>4}  {vocab.facet_of(tag):<10} {tag}")
    unused = [t for t in vocab.TAGS if t not in idx]
    if unused:
        print(f"\nnot used yet: {', '.join(unused)}")


def cmd_related(a):
    """The same four signals the library page's side panel uses."""
    idx = related.get_index()
    if a.arxiv_id not in idx.pos:
        print(f"{a.arxiv_id} is not in the library")
        return 1
    me = idx.papers[idx.pos[a.arxiv_id]]
    rows = idx.related(a.arxiv_id, limit=a.limit)

    if a.json:
        print(json.dumps({"arxiv_id": a.arxiv_id, "title": me.get("title", ""),
                          "series": idx.series_of.get(idx.pos[a.arxiv_id]),
                          "items": rows}, ensure_ascii=False, indent=1))
        return 0

    key = idx.series_of.get(idx.pos[a.arxiv_id])
    print(f"{me.get('title', '')}")
    print(f"  {a.arxiv_id} · arXiv {me.get('published') or '—'}"
          + (f" · series {key}" if key else ""))
    if not rows:
        print("\nnothing in the library is clearly related to it.")
        return 0

    print(f"\n{len(rows)} related paper(s), most related first:\n")
    for r in rows:
        mark = "*" if r["same_series"] else " "
        print(f" {mark}{r['score']:>5.1f}  {r['published'] or '—'}  {r['title'][:68]}")
        print(f"         {'、'.join(r['why'])}")
    print("\n  * = same series. The score blends text similarity, shared authors,")
    print("      shared tags and the series match; it is relative to this library.")
    return 0


def _bar(v, hi, w=24):
    return "#" * max(0, round(w * v / hi)) if hi else ""


def cmd_trends(a):
    if a.tag:
        papers = trends.load_papers()
        t = trends.tag_trend(a.tag, days=a.days, papers=papers)
        if not t["total"]:
            print(f"no papers tagged '{a.tag}'")
            return
        o = trends.tag_outlook(a.tag, papers=papers)
        g = t["growth_pct"]
        print(f"=== {a.tag} ({t['facet']}) ===")
        print(f"total {t['total']} | last {t['window_days']}d: {t['window_n']} "
              f"| previous {t['window_days']}d: {t['prev_n']} "
              f"| growth {'n/a' if g is None else f'{g:+.1f}%'}")
        print(f"share of recent papers {t['share_now']*100:.1f}% "
              f"(overall {t['share_all']*100:.1f}%) "
              f"| momentum 3m {o['momentum_3m']}")
        if t["thin"]:
            print("NOTE: fewer than 5 papers in the window; growth is noisy")
        print("\nmonthly:")
        hi = max((v for _, v in t["monthly"]), default=1)
        for m, v in t["monthly"][-14:]:
            print(f"  {m}  {v:>3}  {_bar(v, hi)}")
        print("\ndistinctive terms in the window:")
        for term, score, n, before in t["emerging_terms"][:10]:
            print(f"  {score:>6}  {n:>2} papers (was {before:>2})  {term}")
        print("\nco-tags rising:")
        for r in t["rising_cotags"][:6]:
            print(f"  {r['delta']:+.3f}  {r['tag']} ({r['n']} papers)")
        print("\nterms only in the newest third"
              f" (baseline {o['frontier_baseline_n']} papers, {o['frontier_confidence']}):")
        for f in o["frontier_terms"][:10]:
            print(f"  {f['n']:>2}x  {f['term']}")
        print("\nunder-combined tag pairs (individually common, rarely together):")
        for w in o["white_space"]:
            print(f"  lift {w['lift']:<5} observed {w['observed']:>2} vs expected "
                  f"{w['expected']:<5} {w['tag']} (n={w['other_total']})")
        print("\nopen problems stated by authors:")
        for q in o["open_problems"][:6]:
            print(f"  [{q['published']}] {q['text'][:150]}")
        if a.narrate:
            from . import llm
            if not llm.available():
                print("\n(--narrate needs ANTHROPIC_API_KEY; the stats above need nothing)")
            else:
                print("\n--- trend summary ---")
                print(llm.narrate_trend(t, o))
                print("\n--- promising directions ---")
                print(llm.narrate_outlook(t, o))
        return

    ov = trends.overview(days=a.days)
    print(f"{ov['total_papers']} papers | window {ov['window_days']}d "
          f"| anchored at {ov['anchor']}")
    print(f"window has {ov['window_total']} papers, previous window {ov['prev_total']}\n")
    print(f"  {'tag':<26} {'now':>4} {'prev':>5} {'share':>7} {'was':>7} "
          f"{'shift':>8} {'count':>7}")
    for r in ov["rows"][:a.top]:
        g = "n/a" if r["growth_pct"] is None else f"{r['growth_pct']:+.0f}%"
        flag = " ~" if r["thin"] else ""
        print(f"  {r['tag']:<26} {r['window_n']:>4} {r['prev_n']:>5} "
              f"{r['share_now']*100:>6.1f}% {r['share_prev']*100:>6.1f}% "
              f"{r['share_delta_pp']:>+7.1f}pp {g:>7}{flag}")
    print("\n  shift = change in this tag's share of the window, in percentage points.")
    print("  Trust it over the raw count change: your collection is denser for")
    print("  recent months, which inflates every count-based growth number.")
    print("  ~ = fewer than 5 papers in the window")
    print("  Trends reflect your own collection, not the field as a whole.")


def main(argv=None):
    # Before anything prints: Chinese notes and titles go to stdout, and the
    # default Windows console code page cannot encode them.
    setup_console()
    p = argparse.ArgumentParser(prog="arxiv-tracker",
                                description="Weekly arXiv cs.CV/cs.RO filter from your reading history")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="fetch the listings, score them, build the review queue")
    r.add_argument("--days", type=int, default=7, help="only papers announced in the last N days (0 = all listed)")
    r.add_argument("--top", type=int, default=config.DEFAULT_TOP, help="how many to queue for review")
    r.add_argument("--cat", nargs="+", default=None, help=f"categories (default {' '.join(config.CATEGORIES)})")
    r.add_argument("--show", type=int, default=config.LISTING_SHOW, help="listing page size")
    r.add_argument("--max-fetch", type=int, default=None, help="cap API lookups per run")
    r.add_argument("--preview", type=int, default=20, help="rows to print")
    r.set_defaults(fn=cmd_run)

    u = sub.add_parser("ui", help="open the local review UI")
    u.add_argument("--port", type=int, default=5173)
    u.add_argument("--host", default="127.0.0.1")
    u.add_argument("--open", action="store_true",
                   help="also open the page in your browser")
    u.set_defaults(fn=cmd_ui)

    s = sub.add_parser("stats", help="show what the model is working with")
    s.set_defaults(fn=cmd_stats)

    e = sub.add_parser("enrich", help="pre-fetch English metadata for the history (one-off)")
    e.add_argument("--max-fetch", type=int, default=None)
    e.set_defaults(fn=cmd_enrich)

    x = sub.add_parser("export", help="append accepted papers to Paper_Reading.txt")
    x.set_defaults(fn=cmd_export)

    inc = sub.add_parser("incoming",
                         help="inspect papers.jsonl against the local library "
                              "(read-only; run this after copying the file in)")
    inc.add_argument("--limit", type=int, default=15,
                     help="rows listed per section (default 15)")
    inc.add_argument("--json", action="store_true",
                     help="emit the full report as JSON instead")
    inc.set_defaults(fn=cmd_incoming)

    sy = sub.add_parser("sync",
                        help="absorb Paper_Reading.txt, merge papers.jsonl, retag")
    sy.add_argument("--retag", action="store_true",
                    help="re-apply the vocabulary to every paper (hand-edited tags are kept)")
    sy.add_argument("--dry-run", action="store_true",
                    help="show what the merge would do without writing anything")
    sy.add_argument("--max-fetch", type=int, default=None)
    sy.set_defaults(fn=cmd_sync)

    mg = sub.add_parser("migrate",
                        help="one-off: build the JSONL store from the old JSON files")
    mg.add_argument("--force", action="store_true",
                    help="rebuild even if library.jsonl already exists (discards JSONL-only edits)")
    mg.set_defaults(fn=cmd_migrate)

    dr = sub.add_parser("drop",
                        help="delete a paper, recording a tombstone that syncs to the other machine")
    dr.add_argument("arxiv_id")
    dr.add_argument("--reason", default="", help="optional note kept with the tombstone")
    dr.set_defaults(fn=cmd_drop)

    sn = sub.add_parser("snapshot",
                        help="refresh papers.jsonl from the local library without merging")
    sn.set_defaults(fn=cmd_snapshot)

    dl = sub.add_parser("download",
                        help="download the PDFs of papers you kept "
                             "(resumable; skips what you already have)")
    dl.add_argument("--limit", type=int, default=None,
                    help="download at most N papers this run")
    dl.add_argument("--tag", nargs="+", default=None,
                    help="only papers carrying one of these tags")
    dl.add_argument("--id", nargs="+", default=None,
                    help="only these arXiv ids")
    dl.add_argument("--include-adjacent", action="store_true",
                    help="also fetch papers marked 旁支 (a side branch: "
                         "interesting, but off your current line of work); "
                         "they are skipped by default")
    dl.add_argument("--sleep", type=float, default=config.PDF_SLEEP,
                    help=f"seconds between requests (default {config.PDF_SLEEP:g}, "
                         f"the Crawl-delay arxiv.org/robots.txt asks for)")
    dl.add_argument("--dir", default=None,
                    help=f"where to put the PDFs (default {config.pdf_dir().name}/)")
    dl.add_argument("--dry-run", action="store_true",
                    help="list what would be downloaded, without connecting")
    dl.add_argument("--preview", type=int, default=20,
                    help="rows printed by --dry-run")
    dl.add_argument("--status", action="store_true",
                    help="how many are downloaded, pending or part-downloaded")
    dl.add_argument("--list-stale", action="store_true",
                    help="list downloaded PDFs whose paper you have since "
                         "rejected or deleted (read-only; deletes nothing)")
    dl.add_argument("--rename", action="store_true",
                    help="rename already-downloaded files to "
                         "<arxiv_id>-<title>.pdf (combine with --dry-run to preview)")
    dl.set_defaults(fn=cmd_download)

    tg = sub.add_parser("tags", help="list tag usage, or explain one paper's tags")
    tg.add_argument("--min", type=int, default=1, help="hide tags under N papers")
    tg.add_argument("--primary-only", action="store_true",
                    help="count only the <=4 primary tags, ignoring secondary matches")
    tg.add_argument("--explain", metavar="ARXIV_ID",
                    help="show the scoring behind one paper's tags")
    tg.set_defaults(fn=cmd_tags)

    rel = sub.add_parser("related",
                         help="papers in the library related to one you name")
    rel.add_argument("arxiv_id")
    rel.add_argument("--limit", type=int, default=25, help="how many to list")
    rel.add_argument("--json", action="store_true", help="full records as JSON")
    rel.set_defaults(fn=cmd_related)

    tr = sub.add_parser("trends", help="per-tag trend analysis and forward-looking signals")
    tr.add_argument("--tag", help="drill into one tag; omit for the ranked overview")
    tr.add_argument("--days", type=int, default=90,
                    help="window length: 7, 30, 90, 180, 365 ...")
    tr.add_argument("--top", type=int, default=30, help="rows in the overview")
    tr.add_argument("--narrate", action="store_true",
                    help="also write it up in prose (needs ANTHROPIC_API_KEY)")
    tr.set_defaults(fn=cmd_trends)

    a = p.parse_args(argv)
    if getattr(a, "days", None) == 0:
        a.days = None
    try:
        # Propagate the handler's status. This used to be discarded, so a failed
        # weekly sync still exited 0 and looked successful in a cron log.
        return a.fn(a) or 0
    except KeyboardInterrupt:
        log("interrupted")
        return 130
    except RuntimeError as err:
        log(f"error: {err}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
