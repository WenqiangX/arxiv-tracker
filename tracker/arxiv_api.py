"""Batch metadata lookup through the arXiv Atom API."""
import re
import time
import urllib.parse

from . import config
from .util import chunks, clean, http_get, log, norm_id

ENTRY = re.compile(r"<entry>(.*?)</entry>", re.S)


def _field(block, tag):
    m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", block, re.S)
    return clean(m.group(1)) if m else ""


def _parse_entry(block):
    aid = norm_id(_field(block, "id"))
    if not aid:
        return None
    cats = re.findall(r'<category[^>]*term="([^"]+)"', block)
    authors = re.findall(r"<author>\s*<name>(.*?)</name>", block, re.S)
    return {
        "arxiv_id": aid,
        "title": _field(block, "title"),
        "abstract": _field(block, "summary"),
        "categories": cats,
        "primary": cats[0] if cats else "",
        "authors": [clean(a) for a in authors][:12],
        "published": _field(block, "published")[:10],
        "updated": _field(block, "updated")[:10],
        "comment": _field(block, "arxiv:comment"),
        "url": f"https://arxiv.org/abs/{aid}",
    }


def fetch_metadata(ids, sleep=None):
    """Look up a list of arXiv ids. Returns {arxiv_id: record} for everything found."""
    ids = [i for i in dict.fromkeys(ids) if i]
    sleep = config.API_SLEEP if sleep is None else sleep
    out = {}
    batches = list(chunks(ids, config.API_BATCH))
    for n, batch in enumerate(batches, 1):
        q = urllib.parse.urlencode({
            "id_list": ",".join(batch),
            "max_results": len(batch),
            "start": 0,
        })
        log(f"  arXiv API batch {n}/{len(batches)} ({len(batch)} ids)")
        xml = http_get(f"{config.API_URL}?{q}", min_interval=sleep)
        found = 0
        for m in ENTRY.finditer(xml):
            rec = _parse_entry(m.group(1))
            if rec and rec["title"]:
                out[rec["arxiv_id"]] = rec
                found += 1
        if found < len(batch):
            log(f"    note: {len(batch) - found} id(s) in this batch returned no record")
        if n < len(batches):
            time.sleep(sleep)
    return out
