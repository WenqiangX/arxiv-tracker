"""Scrape https://arxiv.org/list/<cat>/recent for the ids announced recently.

The listing page carries ids, titles, subjects and date group headers but no
abstracts, so we only harvest ids + announce date here and let arxiv_api fill
in the rest.
"""
import datetime as dt
import re

from . import config
from .util import clean, http_get, log

ITEM = re.compile(r'<a href\s*=\s*"/abs/(\d{4}\.\d{4,5})"', re.I)
DATE_H3 = re.compile(r"<h3>(.*?)</h3>", re.S)


MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _parse_date(text):
    """'Fri, 30 Oct 2026 (showing ...)' -> date(2026, 10, 30).

    The month is looked up explicitly rather than through strptime("%b"),
    which resolves against LC_TIME. That works today only because CPython does
    not call setlocale by default; under a non-English locale it would return
    None for every date, every `announced` would be empty, and `--days 7` would
    then filter out the entire week - wrong results rather than a visible error.
    """
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3})\w*\s+(\d{4})", clean(text))
    if not m:
        return None
    month = MONTHS.get(m.group(2).lower())
    if not month:
        return None
    try:
        return dt.date(int(m.group(3)), month, int(m.group(1)))
    except ValueError:
        return None


def fetch_listing(cat, show=None):
    """Return {arxiv_id: {'announced': date|None, 'listed_in': [cat]}} for one category."""
    show = show or config.LISTING_SHOW
    url = config.LISTING_URL.format(cat=cat, skip=0, show=show)
    log(f"  fetching listing {cat} (show={show})")
    html = http_get(url, min_interval=2.0)

    body = html.split("<dl id='articles'>", 1)[-1]
    # Split on date headers so each id inherits its announcement date.
    parts = re.split(r"<h3>.*?</h3>", body, flags=re.S)
    heads = [_parse_date(h) for h in DATE_H3.findall(body)]
    # parts[0] is whatever preceded the first header
    groups = list(zip(heads, parts[1:])) if heads else [(None, body)]

    out = {}
    for day, chunk in groups:
        for aid in ITEM.findall(chunk):
            if aid not in out:
                out[aid] = {"announced": day.isoformat() if day else None, "listed_in": [cat]}
            elif cat not in out[aid]["listed_in"]:
                out[aid]["listed_in"].append(cat)
    log(f"    {len(out)} ids, dates {sorted({v['announced'] for v in out.values()} - {None})}")
    return out


def fetch_all(categories=None, show=None):
    """Union of the tracked category listings, keeping every category a paper was listed in."""
    merged = {}
    for cat in (categories or config.CATEGORIES):
        for aid, info in fetch_listing(cat, show).items():
            if aid in merged:
                for c in info["listed_in"]:
                    if c not in merged[aid]["listed_in"]:
                        merged[aid]["listed_in"].append(c)
                if info["announced"] and not merged[aid]["announced"]:
                    merged[aid]["announced"] = info["announced"]
            else:
                merged[aid] = dict(info)
    return merged
