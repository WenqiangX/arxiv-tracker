"""Score candidate papers against the user's reading history.

Two complementary signals, blended by rank:

  knn  - mean cosine similarity to the K nearest papers already in the history.
         Catches "this is the same niche as things I saved".
  clf  - logistic regression separating history papers from a background pool
         of ordinary cs.CV / cs.RO papers (plus any explicit rejects, upweighted).
         Catches "this is unlike the average arXiv paper in a way I care about".

Everything runs on the English title+abstract pulled from the arXiv API, so the
Chinese notes in Paper_Reading.txt never have to be matched cross-lingually.
"""
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import normalize

from . import config
from .util import log

# Boilerplate that appears in almost every abstract and carries no preference signal.
STOP_EXTRA = [
    "paper", "papers", "method", "methods", "approach", "approaches", "propose",
    "proposed", "proposes", "present", "presents", "novel", "new", "results",
    "result", "experiments", "experimental", "experiment", "state", "art",
    "achieves", "achieve", "achieving", "performance", "demonstrate",
    "demonstrates", "show", "shows", "shown", "framework", "task", "tasks",
    "work", "using", "based", "code", "available", "project", "page", "github",
    "io", "https", "http", "com", "www", "org",
]


def paper_text(rec):
    """Title is weighted by repetition; subjects add a coarse topical prior."""
    title = rec.get("title", "")
    abstract = rec.get("abstract", "")
    cats = " ".join(c.replace(".", "_") for c in rec.get("categories", []))
    return f"{title} . {title} . {cats} . {abstract}"


def _vectorizer():
    stop = list(TfidfVectorizer(stop_words="english").get_stop_words()) + STOP_EXTRA
    return TfidfVectorizer(
        lowercase=True,
        stop_words=stop,
        ngram_range=(1, 2),
        min_df=2,
        max_df=0.55,
        sublinear_tf=True,
        strip_accents="unicode",
        token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9\-_+]{1,}\b",
    )


def _rank_pct(values):
    """Map scores to [0,1] by rank; robust to the two signals having different scales."""
    v = np.asarray(values, dtype=float)
    if v.size == 0:
        return v
    if v.size == 1:
        return np.array([1.0])
    order = v.argsort()
    ranks = np.empty_like(order, dtype=float)
    ranks[order] = np.arange(v.size, dtype=float)
    return ranks / (v.size - 1)


class Ranker:
    def __init__(self, pos_recs, cand_recs, neg_recs=None, background_recs=None):
        self.pos = list(pos_recs)
        self.cand = list(cand_recs)
        self.neg = list(neg_recs or [])
        self.bg = list(background_recs or [])
        self._fit()

    def _fit(self):
        texts_pos = [paper_text(r) for r in self.pos]
        texts_cand = [paper_text(r) for r in self.cand]
        texts_neg = [paper_text(r) for r in self.neg]
        texts_bg = [paper_text(r) for r in self.bg]

        self.vec = _vectorizer()
        self.vec.fit(texts_pos + texts_cand + texts_neg + texts_bg)

        self.X_pos = normalize(self.vec.transform(texts_pos)) if texts_pos else None
        self.X_cand = normalize(self.vec.transform(texts_cand)) if texts_cand else None
        self.X_neg = normalize(self.vec.transform(texts_neg)) if texts_neg else None
        self.X_bg = normalize(self.vec.transform(texts_bg)) if texts_bg else None

        self.clf = None
        if self.X_pos is not None and self.X_pos.shape[0] >= config.MIN_POSITIVES:
            self._fit_clf()

    def _fit_clf(self):
        """Positives vs (background + rejects). Background is 'unlabelled', which for a
        reading list the user picks <10% of is a serviceable negative set."""
        import scipy.sparse as sp

        neg_blocks, neg_w = [], []
        if self.X_bg is not None and self.X_bg.shape[0]:
            neg_blocks.append(self.X_bg)
            neg_w.append(np.ones(self.X_bg.shape[0]))
        if self.X_neg is not None and self.X_neg.shape[0]:
            neg_blocks.append(self.X_neg)
            neg_w.append(np.full(self.X_neg.shape[0], config.REJECT_WEIGHT))
        if not neg_blocks:
            return

        X_neg_all = sp.vstack(neg_blocks)
        X = sp.vstack([self.X_pos, X_neg_all])
        y = np.r_[np.ones(self.X_pos.shape[0]), np.zeros(X_neg_all.shape[0])]
        w = np.r_[np.ones(self.X_pos.shape[0]), np.concatenate(neg_w)]

        self.clf = LogisticRegression(
            C=1.0, max_iter=2000, class_weight="balanced", solver="liblinear",
        )
        self.clf.fit(X, y, sample_weight=w)

    def _knn_scores(self):
        """Mean cosine similarity to the K most similar history papers."""
        sims = (self.X_cand @ self.X_pos.T).toarray()
        k = min(config.KNN_K, sims.shape[1])
        top = np.sort(sims, axis=1)[:, -k:]
        return top.mean(axis=1), sims

    def rank(self):
        if not self.cand:
            return []
        if self.X_pos is None or self.X_pos.shape[0] == 0:
            raise RuntimeError("no positive examples to rank against")

        knn, sims = self._knn_scores()
        if self.clf is not None:
            clf_p = self.clf.predict_proba(self.X_cand)[:, 1]
            blend = 0.5 * _rank_pct(knn) + 0.5 * _rank_pct(clf_p)
        else:
            clf_p = np.zeros(len(self.cand))
            blend = _rank_pct(knn)
            log("  (few positives: similarity-only ranking)")

        feat_names = np.asarray(self.vec.get_feature_names_out())
        coef = self.clf.coef_[0] if self.clf is not None else None

        out = []
        for i, rec in enumerate(self.cand):
            nn_idx = sims[i].argsort()[::-1][:3]
            item = dict(rec)
            item["score"] = round(float(blend[i]) * 100, 1)
            item["knn"] = round(float(knn[i]), 4)
            item["clf"] = round(float(clf_p[i]), 4)
            item["neighbours"] = [
                {
                    "arxiv_id": self.pos[j]["arxiv_id"],
                    "title": self.pos[j].get("title", ""),
                    "note": self.pos[j].get("note", ""),
                    "sim": round(float(sims[i][j]), 3),
                }
                for j in nn_idx if sims[i][j] > 0.01
            ]
            item["why"] = self._top_terms(i, feat_names, coef)
            out.append(item)

        out.sort(key=lambda r: r["score"], reverse=True)
        n = len(out)
        for i, item in enumerate(out):
            item["rank"] = i + 1
            # "ahead of X% of this week's papers" - score is already that percentile,
            # but spell out the complement because the queue is all 95+.
            item["top_pct"] = round(100.0 * (i + 1) / n, 2)
        return out

    def _top_terms(self, i, feat_names, coef):
        """Terms this candidate has that push it towards the 'interesting' side."""
        row = self.X_cand[i]
        if row.nnz == 0:
            return []
        idx = row.indices
        vals = row.data
        if coef is not None:
            contrib = vals * coef[idx]
        else:
            centroid = np.asarray(self.X_pos.mean(axis=0)).ravel()
            contrib = vals * centroid[idx]
        order = contrib.argsort()[::-1][:8]
        return [feat_names[idx[j]] for j in order if contrib[j] > 0]
