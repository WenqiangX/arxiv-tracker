"""HTTP + text helpers. Stdlib only, polite to arXiv."""
import gzip
import io
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

UA = "arxiv-tracker/1.0 (personal weekly reading list; contact: local user)"
_last_hit = {}


def setup_console():
    """Make stdout/stderr able to carry Chinese on a Windows console.

    The default code page there is cp936, and `tags --explain` / `trends` print
    Chinese notes and paper titles, so without this they raise
    UnicodeEncodeError or print mojibake. errors="replace" is deliberate: a
    character the terminal cannot show should cost one glyph, not the command.
    """
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, "encoding", "") or "").lower()
        if enc.replace("-", "") in ("utf8", "utf8mb4"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError, ValueError):
            pass   # a redirected or exotic stream; not worth failing over


def http_get(url, min_interval=1.0, retries=4, timeout=120):
    """GET with a per-host throttle and exponential backoff."""
    host = urllib.parse.urlparse(url).netloc
    wait = min_interval - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
            _last_hit[host] = time.time()
            return raw.decode("utf-8", errors="replace")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            last_err = e
            sleep = min(2 ** attempt * 2, 30)
            log(f"  request failed ({e}); retry {attempt + 1}/{retries} in {sleep}s")
            time.sleep(sleep)
    raise RuntimeError(f"GET {url} failed after {retries} tries: {last_err}")


def log(msg):
    print(msg, file=sys.stderr, flush=True)


_WS = re.compile(r"\s+")


def unescape(s):
    import html as _h
    return _h.unescape(s)


def clean(s):
    """Collapse whitespace and unescape entities."""
    return _WS.sub(" ", unescape(s or "")).strip()


_ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5})")


def norm_id(s):
    """Pull a bare arXiv id (no version) out of a url or raw string."""
    m = _ARXIV_ID.search(s or "")
    return m.group(1) if m else None


def chunks(seq, n):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]
