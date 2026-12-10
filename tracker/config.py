"""Paths and tunables for the arxiv tracker.

Paths come in two flavours deliberately. The legacy module-level constants stay
for the files that predate the JSONL store, while everything new goes through a
function so the path is resolved when it is used, not when this module is
imported. That lets the tests point ROOT and DATA at a temp directory without
having to know which other names were derived from them.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
HISTORY_TXT = ROOT / "Paper_Reading.txt"

# Generated state
META_CACHE = DATA / "meta_cache.json"   # arxiv_id -> {title, abstract, categories, ...}
HISTORY_JSON = DATA / "history.json"    # parsed Paper_Reading.txt entries
LABELS_JSON = DATA / "labels.json"      # user decisions: accept / reject (legacy)
CANDIDATES_JSON = DATA / "candidates.json"  # current week's ranked queue
LIBRARY_JSON = DATA / "library.json"    # pre-JSONL library (migration source only)


# ---------- the JSONL store ----------
# Three files, one format. Keeping the authoritative copy separate from the file
# you carry between machines is the whole trick: replacing the exchange file can
# never destroy local state, because local state lives somewhere else.

def exchange_path():
    """papers.jsonl at the project root - the one file you copy around."""
    return ROOT / "papers.jsonl"


def library_path():
    """This machine's authoritative state. Never hand-replaced."""
    return DATA / "library.jsonl"


def synced_path():
    """Snapshot of the last successful merge - the common ancestor."""
    return DATA / "synced.jsonl"


def device_path():
    return DATA / "device.json"


def merge_report_path():
    return DATA / "last-merge.json"


# ---------- PDF downloads ----------
# Deliberately outside data/: these are large binaries you may want on another
# disk, and nothing in the tracker needs them to work.

def pdf_dir():
    """Where downloaded PDFs land. One file per paper, named <arxiv_id>.pdf."""
    return ROOT / "pdfs"


def pdf_index_path(directory=None):
    """Bookkeeping for the downloads: etag, size, when.

    Advisory only. Whether a paper has been downloaded is decided by the
    presence of its .pdf file, never by this index, so deleting it or losing it
    costs nothing and the two can never disagree about what is on disk.
    """
    return (directory or pdf_dir()) / ".index.json"

# arXiv sections tracked weekly
CATEGORIES = ["cs.CV", "cs.RO"]
LISTING_URL = "https://arxiv.org/list/{cat}/recent?skip={skip}&show={show}"
LISTING_SHOW = 2000
API_URL = "http://export.arxiv.org/api/query"
API_BATCH = 100          # ids per API call
API_SLEEP = 3.0          # arXiv asks for >=3s between API calls

# PDFs come from arxiv.org, not export.arxiv.org: that host's robots.txt is
# "Disallow: /" because it exists for the API. arxiv.org/robots.txt allows
# /pdf and asks for Crawl-delay: 15, which is where PDF_SLEEP comes from - it
# is five times the API interval, and the two are not interchangeable.
PDF_URL = "https://arxiv.org/pdf/{arxiv_id}"
PDF_SLEEP = 15.0         # arxiv.org/robots.txt: Crawl-delay: 15
PDF_TIMEOUT = 180        # a long paper over a slow link; resume covers the rest
PDF_MAX_FAILURES = 5     # consecutive failures before giving up on the batch

# Ranking
KNN_K = 12               # neighbours used for the similarity score
MIN_POSITIVES = 20       # below this we fall back to similarity only
REJECT_WEIGHT = 4.0      # an explicit reject counts this much vs background
DEFAULT_TOP = 60         # candidates written to the review queue
