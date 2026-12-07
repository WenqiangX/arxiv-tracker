"""Find the papers in the library related to one you picked.

The point is to read a line of work rather than a single paper, so "related"
has to mean more than "similar wording". Four signals, blended:

  text     TF-IDF cosine on title+abstract. The same vectoriser the ranker
           uses, so "related" here means the same thing it does there.
  authors  shared authors, weighted by how rare each author is. On the real
           library 95% of author-linked pairs are NOT in each other's text
           top-10, so this is the signal that earns its place - a group's
           second paper often shares almost no vocabulary with the first.
  tags     overlap of the controlled vocabulary, idf-weighted so `algorithm`
           (84% of papers) counts for almost nothing and `tactile-sensing`
           counts for a lot.
  series   same project name in the title. GigaBrain-WBC-0.5 sits at text
           rank 637 from GigaBrain-0 - same series, unrelated wording. No
           other signal recovers that pair.

Each signal is squashed to [0,1] before blending. Raw idf sums are not
comparable across signals: author idf can reach 50 while cosine tops out
near 0.35, and blending those directly lets one shared author outrank a
genuine topical match.

Scores are relative, not absolute. A score of 40 means "clearly the same line
of work as judged against this library", not a probability.
"""
import collections
import math
import re
import threading

import numpy as np
from sklearn.preprocessing import normalize

from . import config, library, ranker, record

# ---- blend weights (sum to 1.0) ----
#
# W_SERIES is 0.20 rather than the 0.12 the four-way split suggests, because a
# same-series match is the strongest evidence here and often the only signal
# present: a follow-up paper can share no author and no wording with the first.
# At 0.12 such a pair scores exactly MIN_SCORE and sorts below anything with
# mild wording overlap - on the real library GigaBrain-WBC-0.5 lands at rank 26
# from GigaBrain-0. At 0.20 it reaches rank 5, and the strongest match keeps
# the top slot either way.
W_TEXT, W_AUTHOR, W_TAG, W_SERIES = 0.42, 0.22, 0.16, 0.20

# Cosine that counts as a full text match. The library's top-1 similarity has a
# median of 0.148 and a p90 of 0.211, so 0.25 is "about as similar as anything
# in here gets" rather than an arbitrary round number.
TEXT_FULL = 0.25

# Author idf sum at which the author signal is ~63% saturated. One rare author
# (idf ~5-7) should read as a strong hint but not a full match; a whole shared
# group should approach one.
AUTHOR_SAT = 9.0

# Below this blended score the connection is indistinguishable from the
# background rate of two cs.CV papers sharing the word "manipulation".
MIN_SCORE = 12.0

DEFAULT_LIMIT = 25


# ---------------------------------------------------------------- series

# Words that head a descriptive title rather than name a project, so
# "Self-Correcting VLA" and "Cross-Hand Latent Representation" do not read as
# series named "self" and "cross".
_GENERIC = set("""
self cross multi deep fast real open free dual tri high low long short large small
single zero few many hyper inter intra semi auto human robot robotic vision visual
language action world model policy learning data hand object scene motion video
image point depth grasp dexterous embodied general unified neural hifi jepa
""".split())

# A version or edition marker: -0, -0.5, 1.0, v2, -M0.5, 2.0, 0.5M*
_VERSION = re.compile(r"(?:[-\s]|(?<=[A-Za-z]))v?\d+(?:\.\d+)*[A-Za-z]?\*?$")
# A dimensionality suffix is part of the name, not an edition: Human3R, Human4K,
# REACT3D. Stripping it would merge unrelated papers.
_DIMENSION = re.compile(r"\d+[DdRrKk]$")


def title_head(title):
    """The part of a title before the colon, if it is short enough to be a name."""
    t = (title or "").strip()
    head = (t.split(":", 1)[0] if ":" in t else t).strip()
    if not head or len(head.split()) > 3 or len(head) > 44:
        return None
    return head


def series_key(title):
    """A project name shared across a line of work, or None.

    Keyed on the leading name segment rather than the whole head, so
    `GigaBrain-0`, `GigaBrain-0.5M*` and `GigaBrain-WBC-0.5` land together.
    """
    head = title_head(title)
    if not head:
        return None
    core = head
    if _VERSION.search(head) and not _DIMENSION.search(head):
        core = _VERSION.sub("", head).strip(" -")
    parts = core.split()
    seg = parts[0].split("-")[0] if parts else ""
    if len(seg) < 4 or seg.lower() in _GENERIC:
        return None
    # Has to look like a name, not a title-cased English word: an acronym
    # (VGGT), internal capitals (GigaBrain), or a digit in the head (Being-H0.5).
    if not (seg.isupper() or re.search(r"[a-z][A-Z]", core)
            or re.search(r"[A-Za-z]\d", head)):
        return None
    return seg.lower()


def _series_groups(recs):
    """{key: {index, ...}} for keys naming a real series.

    A shared key is only a series when the members have *distinct* heads.
    Two papers both titled plain `SPARK:` are an acronym collision - the real
    separator is whether the names differ (GigaBrain-0 vs GigaBrain-WBC-0.5),
    not whether a version number is present. On the current library this keeps
    all 13 genuine series and rejects all 6 collisions.
    """
    by_key = collections.defaultdict(list)
    for i, r in enumerate(recs):
        key = series_key(r.get("title"))
        if key:
            by_key[key].append((i, (title_head(r.get("title")) or "").lower()))
    out = {}
    for key, members in by_key.items():
        if len(members) > 1 and len({h for _, h in members}) > 1:
            out[key] = {i for i, _ in members}
    return out


# ---------------------------------------------------------------- index

class Index:
    """Everything needed to answer "what is related to this paper".

    Built once per library state and reused. The whole 1549-paper library
    vectorises in 0.2s and one query takes ~1.5ms, so this is kept in memory
    and rebuilt on change rather than cached on disk.
    """

    def __init__(self, papers):
        self.papers = list(papers)
        self.n = len(self.papers)
        self.pos = {p["arxiv_id"]: i for i, p in enumerate(self.papers)}

        self.authors = [set(p.get("authors") or []) for p in self.papers]
        self.tags = [set((p.get("tags") or []) + (p.get("tags_secondary") or []))
                     for p in self.papers]

        # Inverse document frequency: a name or tag shared by half the library
        # says nothing, one shared by three papers says a lot.
        self.author_idf = _idf(self.authors, self.n)
        self.tag_idf = _idf(self.tags, self.n)

        # author -> papers, so a query does not scan the library
        self.by_author = collections.defaultdict(set)
        for i, names in enumerate(self.authors):
            for a in names:
                self.by_author[a].add(i)
        self.by_tag = collections.defaultdict(set)
        for i, ts in enumerate(self.tags):
            for t in ts:
                self.by_tag[t].add(i)

        self.series = _series_groups(self.papers)
        self.series_of = {}
        for key, members in self.series.items():
            for i in members:
                self.series_of[i] = key

        self.matrix = None
        if self.n:
            texts = [ranker.paper_text(p) for p in self.papers]
            vec = ranker._vectorizer()
            try:
                self.matrix = normalize(vec.fit_transform(texts))
            except ValueError:
                # Every document empty after stopwords - possible on a library
                # of two or three papers. The other three signals still work.
                self.matrix = None

    # ---- per-signal scores ----

    def _text_sims(self, i):
        if self.matrix is None:
            return np.zeros(self.n)
        sims = (self.matrix @ self.matrix[i].T).toarray().ravel()
        sims[i] = 0.0
        return sims

    def _author_score(self, shared):
        """Saturating, so one rare co-author reads as a hint and a whole shared
        group reads as a match - without a 20-author paper dominating."""
        if not shared:
            return 0.0
        w = sum(self.author_idf.get(a, 0.0) for a in shared)
        return 1.0 - math.exp(-w / AUTHOR_SAT)

    def _tag_score(self, mine, theirs, shared):
        """idf-weighted Jaccard.

        Jaccard rather than "fraction of my own tags matched": a paper tagged
        only `hardware` would otherwise score a perfect 1.0 against all 60
        other hardware papers, which buries the ones that match on more.
        """
        if not shared:
            return 0.0
        inter = sum(self.tag_idf.get(t, 0.0) for t in shared)
        union = sum(self.tag_idf.get(t, 0.0) for t in (mine | theirs))
        return inter / union if union else 0.0

    def related(self, arxiv_id, limit=DEFAULT_LIMIT, min_score=MIN_SCORE):
        """Papers related to this one, best first. [] if the id is not in the library."""
        i = self.pos.get(arxiv_id)
        if i is None:
            return []

        sims = self._text_sims(i)
        mine_a, mine_t = self.authors[i], self.tags[i]
        key = self.series_of.get(i)

        # Candidates, not the whole library: anything with a shared author, a
        # shared tag, the same series, or enough text similarity to clear the
        # floor on wording alone. Everything else scores 0 on all four signals.
        #
        # The text cutoff is derived from min_score rather than picked: a paper
        # with no author, tag or series overlap needs
        #   W_TEXT * (cos / TEXT_FULL) * 100 >= min_score
        # to survive, so anything below that cosine cannot appear in the result
        # no matter how many papers precede it. A fixed top-N would silently
        # drop results - at N=120 two papers in the current library lose one.
        cand = set()
        if self.matrix is not None:
            floor = min_score / (100.0 * W_TEXT) * TEXT_FULL if W_TEXT else 0.0
            cand.update(np.flatnonzero(sims >= floor).tolist())
        for a in mine_a:
            cand |= self.by_author[a]
        for t in mine_t:
            cand |= self.by_tag[t]
        if key:
            cand |= self.series[key]
        cand.discard(i)

        out = []
        for j in cand:
            shared_a = mine_a & self.authors[j]
            shared_t = mine_t & self.tags[j]
            same_series = key is not None and self.series_of.get(j) == key

            text = min(1.0, float(sims[j]) / TEXT_FULL)
            score = 100.0 * (
                W_TEXT * text
                + W_AUTHOR * self._author_score(shared_a)
                + W_TAG * self._tag_score(mine_t, self.tags[j], shared_t)
                + (W_SERIES if same_series else 0.0)
            )
            if score < min_score:
                continue
            p = self.papers[j]
            out.append({
                "arxiv_id": p["arxiv_id"],
                "url": p.get("url") or record.url_of(p["arxiv_id"]),
                "title": p.get("title", ""),
                "authors": p.get("authors") or [],
                "published": p.get("published", ""),
                "added": p.get("added", ""),
                "primary": p.get("primary", ""),
                "note": p.get("note", ""),
                "tags": p.get("tags") or [],
                "score": round(score, 1),
                "text_sim": round(float(sims[j]), 3),
                "shared_authors": sorted(shared_a),
                "shared_tags": sorted(shared_t, key=lambda t: -self.tag_idf.get(t, 0)),
                "same_series": same_series,
                "series": self.series_of.get(j) if same_series else None,
                "why": _why(shared_a, shared_t, same_series, float(sims[j]),
                            self.tag_idf),
            })
        # Newest first among equal scores. _date_key maps a missing date to 0,
        # so an undated paper sorts last instead of raising on int vs str.
        out.sort(key=lambda r: (-r["score"], -_date_key(r["published"])))
        return out[:limit]


def _idf(sets, n):
    df = collections.Counter()
    for s in sets:
        df.update(s)
    return {k: math.log(n / v) for k, v in df.items() if v}


def _date_key(d):
    """A sortable integer from an ISO date, for the newest-first tiebreak."""
    try:
        return int((d or "").replace("-", "")[:8] or 0)
    except ValueError:
        return 0


def _why(shared_a, shared_t, same_series, sim, tag_idf):
    """A short human reason, so a result is never just a number.

    Ordered by how much the signal actually told us: a series match is
    near-certain, a shared author is specific, a shared tag is weakest.
    """
    bits = []
    if same_series:
        bits.append("同一系列")
    if shared_a:
        n = len(shared_a)
        bits.append(f"{n} 位共同作者" if n > 1 else f"共同作者 {next(iter(shared_a))}")
    if shared_t:
        # Rarest first: these are the tags that carry information.
        top = sorted(shared_t, key=lambda t: -tag_idf.get(t, 0))[:2]
        bits.append("共同 tag " + "、".join(top))
    # Text similarity is the fallback reason. Without it a paper related purely
    # by wording - no shared author, no shared tag - would show a score and no
    # explanation at all, which is the one case where the number looks arbitrary.
    if not bits or (sim >= 0.12 and not same_series):
        bits.append("内容接近" if sim >= 0.12 else "措辞相近")
    return bits


# ---------------------------------------------------------------- cache

_lock = threading.Lock()
_cache = {"stamp": None, "index": None}


def _stamp():
    """Mtime + size of the library file: cheap, and changes on every write."""
    path = config.library_path()
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def get_index(papers=None):
    """The current index, rebuilt when the library file changes.

    Locked because Flask serves requests on threads: two concurrent first-hits
    would otherwise both pay the 0.2s build.
    """
    if papers is not None:
        return Index(papers)
    stamp = _stamp()
    with _lock:
        if _cache["index"] is None or _cache["stamp"] != stamp:
            _cache["index"] = Index(library.papers())
            _cache["stamp"] = stamp
        return _cache["index"]


def invalidate():
    """Drop the cached index. Call after a write that changes the library."""
    with _lock:
        _cache["index"] = None
        _cache["stamp"] = None


def related(arxiv_id, limit=DEFAULT_LIMIT, papers=None, min_score=MIN_SCORE):
    return get_index(papers).related(arxiv_id, limit=limit, min_score=min_score)
