"""Assign <=4 controlled-vocabulary tags to a paper from its title + abstract."""
import re

from . import vocab

_COMPILED = None


def _compiled():
    """Compile the vocabulary once; invalid patterns are reported, not fatal."""
    global _COMPILED
    if _COMPILED is None:
        out = {}
        for name, (facet, tier, title_pat, text_pat) in vocab.TAGS.items():
            try:
                out[name] = (
                    facet, tier,
                    re.compile(title_pat) if title_pat else None,
                    re.compile(text_pat) if text_pat else None,
                )
            except re.error as e:
                raise ValueError(f"bad regex for tag '{name}': {e}") from e
        _COMPILED = out
    return _COMPILED


def score_tags(title, abstract):
    """Return {tag: score} for every tag with any evidence."""
    t = (title or "").lower()
    a = (abstract or "").lower()
    full = f"{t}. {a}"
    scores = {}
    for name, (facet, tier, title_re, text_re) in _compiled().items():
        hits = 0
        if title_re is not None and title_re.search(t):
            hits += vocab.TITLE_WEIGHT
        if text_re is not None:
            n = len(text_re.findall(full))
            hits += min(n, vocab.TEXT_CAP)
        if hits:
            scores[name] = hits * tier
    return scores


def pick(title, abstract, max_tags=None, quota=None):
    """Choose the final tag list: facet quotas first, then best score, then tier."""
    max_tags = max_tags or vocab.MAX_TAGS
    quota = dict(quota or vocab.QUOTA)
    scores = score_tags(title, abstract)

    ranked = sorted(
        ((n, s) for n, s in scores.items() if s >= vocab.MIN_SCORE),
        key=lambda kv: (-kv[1], -vocab.TAGS[kv[0]][1], kv[0]),
    )

    chosen, used = [], {f: 0 for f in vocab.FACETS}
    for name, _ in ranked:
        facet = vocab.TAGS[name][0]
        if used.get(facet, 0) >= quota.get(facet, 0):
            continue
        chosen.append(name)
        used[facet] += 1
        if len(chosen) >= max_tags:
            break

    # Every paper gets a type tag so the "paper type" filter is always meaningful.
    if used["type"] == 0:
        if len(chosen) >= max_tags:
            chosen.pop()
        chosen.append(vocab.DEFAULT_TYPE)

    # Stable, readable order: type, then direction, then technique.
    order = {f: i for i, f in enumerate(vocab.FACETS)}
    chosen.sort(key=lambda n: (order.get(vocab.facet_of(n), 9), n))
    return chosen


def explain(title, abstract, top=12):
    """Scores for every tag with evidence - useful when retuning the vocabulary."""
    scores = score_tags(title, abstract)
    rows = sorted(scores.items(), key=lambda kv: -kv[1])[:top]
    return [(n, s, vocab.facet_of(n), vocab.TAGS[n][1]) for n, s in rows]
