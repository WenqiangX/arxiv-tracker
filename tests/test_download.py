"""Downloader tests: selection rules, resume, and what counts as a whole file.

Entirely offline. urllib.request.urlopen is replaced by a fake that serves a
synthetic PDF from memory and can be told to honour or ignore Range, to cut the
connection part-way, or to return 429 - the four behaviours the resume logic has
to cope with. No test here touches arxiv.org.
"""
import io
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tracker import config, downloader, record  # noqa: E402

# A minimal but structurally valid PDF: the magic bytes, filler, and %%EOF.
PDF = b"%PDF-1.7\n" + b"x" * 400 + b"\ntrailer\n%%EOF\n"


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    return bool(cond)


class FakeResponse(io.BytesIO):
    def __init__(self, data, status, headers, cut=None):
        super().__init__(data)
        self.status = status
        self.headers = headers
        self._cut = cut
        self._served = 0

    def read(self, n=-1):
        # Serve at most `cut` bytes in total, then die. Capping each read is
        # what makes the cut land mid-file: the downloader reads in 256 KiB
        # chunks, so without the cap the whole synthetic PDF arrives in one
        # read and the "interrupted" download is actually complete.
        if self._cut is not None:
            if self._served >= self._cut:
                raise TimeoutError("connection cut by the test")
            room = self._cut - self._served
            n = room if n < 0 else min(n, room)
        chunk = super().read(n)
        self._served += len(chunk)
        return chunk

    def close(self):
        super().close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Server:
    """A stand-in for arxiv.org/pdf with switchable behaviour."""

    def __init__(self, body=PDF, support_range=True, cut=None, fail=None,
                 etag='"v1"'):
        self.body = body
        self.support_range = support_range
        self.cut = cut
        self.fail = fail            # an HTTPError code to raise, or None
        self.etag = etag
        self.requests = []          # (url, Range header or None, If-Range)

    def __call__(self, req, timeout=None):
        rng = req.get_header("Range")
        ifr = req.get_header("If-range")
        self.requests.append((req.full_url, rng, ifr))

        if self.fail:
            raise urllib.error.HTTPError(
                req.full_url, self.fail, "test", {"Retry-After": "1"}, None)

        start = 0
        if rng and self.support_range:
            start = int(rng.split("=")[1].split("-")[0])
        if start and not self.support_range:
            start = 0

        data = self.body[start:]
        if start:
            headers = {"Content-Length": str(len(data)),
                       "Content-Range": f"bytes {start}-{len(self.body) - 1}/{len(self.body)}",
                       "ETag": self.etag}
            return FakeResponse(data, 206, headers, cut=self.cut)
        return FakeResponse(data, 200,
                            {"Content-Length": str(len(data)), "ETag": self.etag},
                            cut=self.cut)


def rec(aid, status=record.SAVED, title="T", published="2026-01-01", tags=()):
    r = record.blank(aid)
    r.update({"status": status, "title": title, "abstract": "A.",
              "published": published, "tags": list(tags)})
    return record.normalize(r)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="arxivdl-test-"))
    real_urlopen = urllib.request.urlopen
    ok = True
    try:
        pdfs = tmp / "pdfs"
        # No Crawl-delay in the tests: the throttle is arithmetic on a clock and
        # waiting 15s per case would make the suite useless. The interval itself
        # is asserted separately, from config.
        sleep = 0.0

        recs = {
            "2501.00001": rec("2501.00001", title="Kept", published="2026-02-02"),
            "2501.00002": rec("2501.00002", status=record.REJECTED, title="Turned down"),
            "2501.00003": rec("2501.00003", status=record.DROPPED, title=""),
            "2501.00004": rec("2501.00004", title="Also kept", published="2026-03-03",
                              tags=["vla"]),
        }

        print("selection: only `saved` papers are downloaded")
        sel = downloader.select(recs=recs, directory=pdfs)
        ids = [r["arxiv_id"] for r in sel["todo"]]
        ok &= check(ids == ["2501.00004", "2501.00001"],
                    f"rejected and dropped excluded, newest first (got {ids})")

        print("selection: a tag filter and a limit")
        sel = downloader.select(recs=recs, tags=["vla"], directory=pdfs)
        ok &= check([r["arxiv_id"] for r in sel["todo"]] == ["2501.00004"],
                    "tag filter applied")
        sel = downloader.select(recs=recs, directory=pdfs, limit=1)
        ok &= check(len(sel["todo"]) == 1, "limit applied")

        print("selection: naming a rejected paper by id reports it, does not fetch it")
        sel = downloader.select(recs=recs, ids=["2501.00002", "2501.00003", "9999.99999"],
                                directory=pdfs)
        ok &= check(not sel["todo"], "nothing queued")
        ok &= check([s["reason"] for s in sel["skipped"]]
                    == ["status is rejected", "status is dropped"],
                    f"both decisions reported (got {sel['skipped']})")
        ok &= check(sel["unknown"] == ["9999.99999"], "unknown id reported separately")

        print("selection: a 旁支 paper is not downloaded")
        adj = dict(recs)
        adj["2501.00004"] = record.normalize(
            dict(recs["2501.00004"], adjacent=True))
        sel = downloader.select(recs=adj, directory=pdfs)
        ok &= check([r["arxiv_id"] for r in sel["todo"]] == ["2501.00001"],
                    f"side branch left out of the batch (got {sel['todo']})")
        ok &= check(sel["skipped"] == [],
                    "and not listed as skipped unless you named it")

        print("selection: --include-adjacent fetches it anyway")
        sel = downloader.select(recs=adj, directory=pdfs, include_adjacent=True)
        ok &= check([r["arxiv_id"] for r in sel["todo"]]
                    == ["2501.00004", "2501.00001"],
                    f"both queued when asked for (got {sel['todo']})")

        print("selection: naming a 旁支 paper by id says why nothing happened")
        sel = downloader.select(recs=adj, ids=["2501.00004"], directory=pdfs)
        ok &= check(not sel["todo"], "still not fetched")
        ok &= check(len(sel["skipped"]) == 1 and "旁支" in sel["skipped"][0]["reason"],
                    f"the reason names the mark (got {sel['skipped']})")
        sel = downloader.select(recs=adj, ids=["2501.00004"], directory=pdfs,
                                include_adjacent=True)
        ok &= check([r["arxiv_id"] for r in sel["todo"]] == ["2501.00004"],
                    "naming it with --include-adjacent fetches it")

        print("status: a 旁支 paper is counted apart from the pending batch")
        st = downloader.status(recs=adj, directory=pdfs)
        ok &= check(st["adjacent"] == 1,
                    f"the side branch is counted (got {st.get('adjacent')})")
        ok &= check(st["pending"] == 1,
                    f"and excluded from what is still to fetch (got {st['pending']})")

        print("naming: files are <arxiv_id>-<title>.pdf")
        p = downloader.pdf_path("2501.00001", pdfs, "DexGrasp: Tactile Grasping")
        ok &= check(p.name == "2501.00001-DexGrasp_Tactile_Grasping.pdf",
                    f"id first, then the title (got {p.name})")
        ok &= check(downloader.id_of(p) == "2501.00001",
                    "and the id reads back off the name")
        ok &= check(downloader.pdf_path("2501.00001", pdfs, "").name
                    == "2501.00001.pdf", "a missing title leaves a bare id")
        bad = downloader.pdf_path("2501.00001", pdfs, 'A/B: "C" <d> | e?')
        ok &= check(not any(c in bad.name[11:] for c in '<>:"/\\|?*'),
                    f"characters no filesystem accepts are stripped (got {bad.name})")
        long_title = "Word " * 60
        lp = downloader.pdf_path("2501.00001", pdfs, long_title)
        ok &= check(len(lp.name) < 120 and lp.name.endswith(".pdf"),
                    f"a long title is truncated (got {len(lp.name)} chars)")
        ok &= check(not lp.name.endswith("_.pdf"),
                    "and does not end on a dangling separator")

        print("download: a clean fetch lands under the final name")
        srv = Server()
        urllib.request.urlopen = srv
        res = downloader.fetch_one("2501.00001", directory=pdfs, sleep=sleep,
                                   title="Kept Paper: A Study")
        ok &= check(res["status"] == "done", f"reported done (got {res})")
        final = pdfs / "2501.00001-Kept_Paper_A_Study.pdf"
        ok &= check(final.exists() and final.read_bytes() == PDF,
                    f"written under the titled name, bytes intact (got {res.get('filename')})")
        ok &= check(not downloader.part_path("2501.00001", pdfs).exists(),
                    "no .part left behind")

        print("download: an existing file is not fetched again")
        before = len(srv.requests)
        res = downloader.fetch_one("2501.00001", directory=pdfs, sleep=sleep,
                                   title="Kept Paper: A Study")
        ok &= check(res["status"] == "exists", "reported as already there")
        ok &= check(len(srv.requests) == before, "and no request was made")

        print("download: a re-titled paper is NOT downloaded again")
        # The expected filename changes when arXiv revises a title. Detection
        # keys on the id, so the 24 MB already on disk is not fetched twice.
        res = downloader.fetch_one("2501.00001", directory=pdfs, sleep=sleep,
                                   title="Kept Paper: A Completely Different Title")
        ok &= check(res["status"] == "exists",
                    f"recognised by id, not by name (got {res['status']})")
        ok &= check(len(srv.requests) == before, "still no request")
        ok &= check(Path(res["path"]).name == final.name,
                    "and the existing file keeps the name it has")

        print("resume: an interrupted download leaves a .part, then continues")
        srv = Server(cut=200)          # dies 200 bytes in
        urllib.request.urlopen = srv
        res = downloader.fetch_one("2501.00009", directory=pdfs, sleep=sleep)
        part = downloader.part_path("2501.00009", pdfs)
        ok &= check(res["status"] == "failed", "the cut is reported as a failure")
        ok &= check(part.exists() and 0 < part.stat().st_size < len(PDF),
                    f"a partial file is kept ({part.stat().st_size if part.exists() else 0} bytes)")
        ok &= check(not downloader.pdf_path("2501.00009", pdfs).exists(),
                    "and nothing was promoted to the final name")

        got = part.stat().st_size
        srv = Server()                 # the retry completes
        urllib.request.urlopen = srv
        res = downloader.fetch_one("2501.00009", directory=pdfs, sleep=sleep,
                                   etag='"v1"')
        ok &= check(res["status"] == "done", "the retry finished it")
        ok &= check(srv.requests[-1][1] == f"bytes={got}-",
                    f"a Range request continued from {got} (sent {srv.requests[-1][1]})")
        ok &= check(srv.requests[-1][2] == '"v1"',
                    "If-Range pinned the version, so two revisions cannot be spliced")
        ok &= check(downloader.pdf_path("2501.00009", pdfs).read_bytes() == PDF,
                    "and the reassembled file is byte-identical")

        print("resume: a server that ignores Range restarts from zero")
        srv = Server(cut=150)
        urllib.request.urlopen = srv
        downloader.fetch_one("2501.00010", directory=pdfs, sleep=sleep)
        srv = Server(support_range=False)
        urllib.request.urlopen = srv
        res = downloader.fetch_one("2501.00010", directory=pdfs, sleep=sleep)
        ok &= check(res["status"] == "done", "still completed")
        ok &= check(downloader.pdf_path("2501.00010", pdfs).read_bytes() == PDF,
                    "by rewriting from the start, not appending to the partial")

        print("verification: a truncated file is never promoted")
        # Content-Length says the whole file, but only part of it arrives and the
        # read ends cleanly - the case a size check alone would pass.
        short = PDF[:300]
        urllib.request.urlopen = lambda req, timeout=None: FakeResponse(
            short, 200, {"Content-Length": str(len(PDF)), "ETag": '"v1"'})
        res = downloader.fetch_one("2501.00011", directory=pdfs, sleep=sleep)
        ok &= check(res["status"] == "failed", f"rejected (got {res})")
        ok &= check(not downloader.pdf_path("2501.00011", pdfs).exists(),
                    "no final file was written")
        ok &= check(downloader.part_path("2501.00011", pdfs).exists(),
                    "the bytes are kept for the next run to resume")

        print("verification: a complete-but-malformed file is discarded, not retried for ever")
        # The whole declared length arrives, but there is no %%EOF. Resuming is
        # pointless - the bytes we have are all the bytes there are - so keeping
        # the .part would make every future run re-verify the same bad file and
        # fail identically. It has to be cleared so a retry can start over.
        malformed = PDF[:-6] + b"XXXXXX"
        urllib.request.urlopen = lambda req, timeout=None: FakeResponse(
            malformed, 200, {"Content-Length": str(len(malformed)), "ETag": '"v1"'})
        res = downloader.fetch_one("2501.00014", directory=pdfs, sleep=sleep)
        ok &= check(res["status"] == "failed" and "%%EOF" in res["error"],
                    f"rejected for the missing EOF (got {res})")
        ok &= check(not downloader.part_path("2501.00014", pdfs).exists(),
                    "the .part was discarded, so the next run starts over")
        ok &= check(not downloader.pdf_path("2501.00014", pdfs).exists(),
                    "and it was never presented as a finished paper")

        print("verification: an HTML error page is discarded, not resumed")
        html = b"<html><body>503 Service Unavailable</body></html>"
        urllib.request.urlopen = lambda req, timeout=None: FakeResponse(
            html, 200, {"Content-Length": str(len(html))})
        res = downloader.fetch_one("2501.00012", directory=pdfs, sleep=sleep)
        ok &= check(res["status"] == "failed", "rejected as not a PDF")
        ok &= check(not downloader.part_path("2501.00012", pdfs).exists(),
                    "and the .part is cleared, so good bytes are never appended to bad")

        print("rate limiting: a 429 raises Throttled carrying Retry-After")
        urllib.request.urlopen = Server(fail=429)
        try:
            downloader.fetch_one("2501.00013", directory=pdfs, sleep=sleep)
            ok &= check(False, "Throttled was raised")
        except downloader.Throttled as t:
            ok &= check(t.retry_after == 1.0,
                        f"Retry-After honoured (got {t.retry_after})")

        print("stale: files whose paper is now rejected are listed, not deleted")
        # A fresh directory: the cases above left files behind on purpose, and
        # a count is only meaningful against a disk state the test states.
        sd = tmp / "stale"
        sd.mkdir()
        # Titled names, as a real download directory has: the id has to be
        # recovered from the filename for any of these counts to be right.
        downloader.pdf_path("2501.00001", sd, "Kept").write_bytes(PDF)
        kept = downloader.pdf_path("2501.00002", sd, "Turned down")
        kept.write_bytes(PDF)                                    # since rejected
        downloader.pdf_path("2501.00003", sd, "Gone").write_bytes(PDF)
        downloader.pdf_path("8888.88888", sd, "Stranger").write_bytes(PDF)
        rows = downloader.stale(recs=recs, directory=sd)
        got = {r["arxiv_id"]: r["status"] for r in rows}
        ok &= check(got == {"2501.00002": "rejected", "2501.00003": "dropped",
                            "8888.88888": "not in the library"},
                    f"rejected, deleted and unknown listed; saved omitted (got {got})")
        ok &= check(kept.exists() and all(Path(r["path"]).exists() for r in rows),
                    "and every one of them is still on disk")

        print("status: counts line up with the disk")
        downloader.part_path("2501.00004", sd).write_bytes(PDF[:100])
        st = downloader.status(recs=recs, directory=sd)
        ok &= check(st["saved"] == 2, f"2 saved papers (got {st['saved']})")
        ok &= check(st["downloaded"] == 1,
                    f"1 of them downloaded (got {st['downloaded']})")
        ok &= check(st["pending"] == 1, f"1 pending (got {st['pending']})")
        ok &= check(st["stale"] == 3, f"3 files no longer wanted (got {st['stale']})")
        ok &= check(st["partials"] == ["2501.00004.pdf.part"],
                    f"the partial awaits resume (got {st['partials']})")

        print("rename: existing files are brought onto the <id>-<title> scheme")
        rd = tmp / "rename"
        rd.mkdir()
        (rd / "2501.00001.pdf").write_bytes(PDF)                 # pre-title download
        (rd / "2501.00004-Old_Title.pdf").write_bytes(PDF)       # since re-titled
        (rd / "7777.77777-Not_In_Library.pdf").write_bytes(PDF)  # unknown paper
        plan = downloader.rename_existing(recs=recs, directory=rd, dry_run=True)
        moves = {r["from"]: r["to"] for r in plan}
        ok &= check(moves.get("2501.00001.pdf") == "2501.00001-Kept.pdf",
                    f"a bare id gains its title (got {moves})")
        ok &= check(moves.get("2501.00004-Old_Title.pdf") == "2501.00004-Also_kept.pdf",
                    "a stale title is refreshed")
        ok &= check("7777.77777-Not_In_Library.pdf" not in moves,
                    "a paper not in the library is left alone, keeping its id")
        ok &= check((rd / "2501.00001.pdf").exists(), "dry run moved nothing")
        downloader.rename_existing(recs=recs, directory=rd)
        ok &= check((rd / "2501.00001-Kept.pdf").exists()
                    and not (rd / "2501.00001.pdf").exists(), "the rename happened")
        ok &= check(downloader.status(recs=recs, directory=rd)["downloaded"] == 2,
                    "and renamed files still count as downloaded")
        ok &= check(not downloader.rename_existing(recs=recs, directory=rd),
                    "running it again is a no-op")

        print("rename: a name collision is reported, never resolved by deleting")
        (rd / "2501.00001.pdf").write_bytes(PDF)   # a second file for one paper
        plan = downloader.rename_existing(recs=recs, directory=rd)
        ok &= check([r["error"] for r in plan] == ["target already exists"],
                    f"the collision is reported (got {plan})")
        ok &= check((rd / "2501.00001.pdf").exists()
                    and (rd / "2501.00001-Kept.pdf").exists(),
                    "and both files are still there")
        (rd / "2501.00001.pdf").unlink()

        print("batch: run() skips the done, keeps going past a failure")
        recs2 = {"a1": rec("a1", published="2026-05-05"),
                 "a2": rec("a2", published="2026-04-04"),
                 "a3": rec("a3", published="2026-03-03")}
        batch = tmp / "batch"
        calls = []

        def flaky(req, timeout=None):
            calls.append(req.full_url)
            if "a2" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 404, "gone", {}, None)
            return FakeResponse(PDF, 200, {"Content-Length": str(len(PDF))})

        urllib.request.urlopen = flaky
        import tracker.library as lib_mod
        orig_load = lib_mod.load_records
        lib_mod.load_records = lambda: recs2
        try:
            out = downloader.run(directory=batch, sleep=sleep)
        finally:
            lib_mod.load_records = orig_load
        ok &= check(len(out["done"]) == 2, f"2 succeeded (got {len(out['done'])})")
        ok &= check([f["arxiv_id"] for f in out["failed"]] == ["a2"],
                    "the 404 was reported and the batch continued")
        ok &= check(downloader.existing_pdf("a3", batch) is not None,
                    "the paper after the failure was still fetched")
        ok &= check([p.name for p in sorted(batch.glob("*.pdf"))]
                    == ["a1-T.pdf", "a3-T.pdf"],
                    f"batch files carry the title too "
                    f"(got {[p.name for p in sorted(batch.glob('*.pdf'))]})")

        print("batch: the index records what was fetched, but does not gate it")
        idx = downloader.load_index(batch)
        ok &= check(set(idx) == {"a1", "a3"}, f"index holds the successes (got {set(idx)})")
        ok &= check(idx["a1"].get("file") == "a1-T.pdf",
                    f"and the filename it used (got {idx['a1'].get('file')})")
        downloader.existing_pdf("a1", batch).unlink()
        sel = downloader.select(recs=recs2, directory=batch)
        ok &= check("a1" in [r["arxiv_id"] for r in sel["todo"]],
                    "deleting the file re-queues it, index notwithstanding")

        print("politeness: the default interval is arXiv's Crawl-delay")
        ok &= check(config.PDF_SLEEP == 15.0,
                    f"PDF_SLEEP is 15s (got {config.PDF_SLEEP})")
        ok &= check("arxiv.org/pdf" in config.PDF_URL
                    and "export.arxiv.org" not in config.PDF_URL,
                    "PDFs come from arxiv.org, not the API host (which disallows all)")
    finally:
        urllib.request.urlopen = real_urlopen
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + ("ALL PASS" if ok else "FAILURES PRESENT"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
