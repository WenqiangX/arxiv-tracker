"""Optional narrative layer over the computed trend signals.

Entirely opt-in. Nothing here runs unless ANTHROPIC_API_KEY is present in the
environment, and the statistical analysis in trends.py never depends on it:
the LLM only rewrites numbers that have already been computed into prose, so a
missing key costs you the wording, not the analysis.

  export ANTHROPIC_API_KEY=sk-ant-...
  export ARXIV_TRACKER_MODEL=claude-sonnet-5-5   # optional
"""
import json
import os
import urllib.error
import urllib.request

API = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-sonnet-5-5"


def available():
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _call(prompt, max_tokens=900, timeout=90):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    body = json.dumps({
        "model": os.environ.get("ARXIV_TRACKER_MODEL", DEFAULT_MODEL),
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        API, data=body, method="POST",
        headers={"content-type": "application/json",
                 "x-api-key": key,
                 "anthropic-version": "2023-06-01"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Anthropic API {e.code}: {e.read()[:300].decode('utf-8', 'replace')}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"Anthropic API unreachable: {e}") from e
    return "".join(b.get("text", "") for b in out.get("content", []))


def _facts(trend, outlook):
    """Only pass the computed numbers - the model must not invent its own."""
    return json.dumps({
        "tag": trend["tag"],
        "papers_total": trend["total"],
        "window_days": trend["window_days"],
        "papers_in_window": trend["window_n"],
        "papers_in_previous_window": trend["prev_n"],
        "growth_pct": trend["growth_pct"],
        "share_of_recent_papers": trend["share_now"],
        "share_of_all_papers": trend["share_all"],
        "monthly_counts": trend["monthly"][-12:],
        "distinctive_terms_in_window": [t[0] for t in trend["emerging_terms"][:10]],
        "rising_co_tags": [(r["tag"], r["delta"]) for r in trend["rising_cotags"][:6]],
        "momentum_3m": outlook.get("momentum_3m"),
        "momentum_6m": outlook.get("momentum_6m"),
        "newly_appearing_terms": [f["term"] for f in outlook.get("frontier_terms", [])[:10]],
        "under_combined_tag_pairs": [
            {"with": w["tag"], "observed": w["observed"], "expected": w["expected"]}
            for w in outlook.get("white_space", [])[:6]
        ],
        "author_stated_open_problems": [
            g["text"] for g in outlook.get("open_problems", [])[:8]
        ],
    }, ensure_ascii=False, indent=1)


TREND_PROMPT = """你是一位机器人学与计算机视觉方向的研究助理。下面是从一位研究者的论文收藏中\
统计出的、关于标签「{tag}」的真实数据。

{facts}

请用中文写一段技术发展趋势总结，要求：
1. 只使用上面给出的数据，不要引入任何外部论文或数字。如果数据不足以支持某个结论，就明确说数据不足。
2. 先说这个方向当前处于什么状态（加速/平稳/降温），用给出的数字支撑。
3. 再说窗口内的技术重点在往哪里走，用 distinctive_terms 和 rising_co_tags 作为依据。
4. 控制在 200 字以内，不要用小标题，不要罗列要点，写成连贯的段落。
5. 注意：这些数据来自个人收藏，反映的是该研究者关注范围内的趋势，不等于整个领域。如果样本很小请指出。"""

OUTLOOK_PROMPT = """你是一位机器人学与计算机视觉方向的研究助理。下面是关于标签「{tag}」的统计信号。

{facts}

请用中文指出 2-3 个有潜力的研究方向，要求：
1. 每个方向必须明确对应上面的某个信号（newly_appearing_terms、under_combined_tag_pairs \
或 author_stated_open_problems），并说明是哪个信号支撑的。
2. under_combined_tag_pairs 表示两个标签各自常见但很少同时出现，可能是尚未被充分探索的交叉点；\
但也可能是因为它们本身不相关，请做判断，不要硬凑。
3. author_stated_open_problems 是论文作者自己写的"尚未解决"的句子，是最直接的证据。
4. 每个方向 2-3 句话，说清"做什么"和"为什么现在有机会"。
5. 不要预测具体的性能数字，不要编造论文。总共控制在 350 字以内。"""


def narrate_trend(trend, outlook):
    return _call(TREND_PROMPT.format(tag=trend["tag"], facts=_facts(trend, outlook)))


def narrate_outlook(trend, outlook):
    return _call(OUTLOOK_PROMPT.format(tag=trend["tag"], facts=_facts(trend, outlook)))
