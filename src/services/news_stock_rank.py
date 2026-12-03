"""个股新闻重要度排序（stock-level news rank）。

与 ``news_no_stock_triage`` 的市场级通道分完全分开：本模块只处理个股锚定的
实时搜索结果，按“事件基础分 + 来源可信度 + 金额/比例信号”排序，仅影响展示
顺序与深挖输入顺序，不参与评分、阈值、gate、prompt 判定或点位计算。

权重是经验规则、未经收益验证，设计依据见
``.trae/documents/stock-news-rank-design.md``。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from src.agent.sentiment.news_events import classify_news_item
from src.services.news_event_foundation import CATEGORY_OTHER, classify_event_category

RULE_VERSION = "stock_news_rank.v1"

# 11 类事件基础分；分类复用 news_event_foundation.classify_event_category。
STOCK_EVENT_BASE_SCORE: Dict[str, int] = {
    "监管处罚": 95,
    "停复牌": 90,
    "重组并购": 85,
    "业绩预告": 80,
    "财报": 75,
    "中标订单": 70,
    "减持": 65,
    "诉讼": 60,
    "增持回购": 60,
    "分红": 45,
    "质押": 40,
    CATEGORY_OTHER: 20,
}

# event_type 兜底分；仅当 11 类分类为“其他”或分数更低时参与取 max。
EVENT_TYPE_BASE_SCORE: Dict[str, int] = {
    "regulatory_risk": 95,
    "earnings_negative": 80,
    "earnings_positive": 75,
    "litigation_default": 70,
    "contract_order": 70,
    "reduction_unlock": 65,
    "buyback_increase": 60,
    "policy_tailwind": 55,
    "partnership_product": 45,
    "price_abnormal": 35,
    "rumor_high_heat": 30,
}

# (来源类型, 排序层级, 分数调整, 识别关键词)；内容级降权优先于来源级加分。
_SOURCE_TIER_RULES: Tuple[Tuple[str, int, int, Tuple[str, ...]], ...] = (
    ("rumor", -1, -15, ("传闻", "网传", "据悉", "未证实", "市场传言")),
    ("research", 0, -6, ("研报", "评级", "目标价", "点评", "机构观点", "券商")),
    (
        "official",
        3,
        15,
        (
            "上交所",
            "深交所",
            "北交所",
            "证监会",
            "巨潮",
            "公司公告",
            "交易所",
            "sse.com.cn",
            "szse.cn",
            "bse.cn",
            "csrc.gov.cn",
            "cninfo",
        ),
    ),
    (
        "authoritative",
        2,
        8,
        (
            "财联社",
            "证券时报",
            "中国证券报",
            "上海证券报",
            "证券日报",
            "新华社",
            "央视财经",
            "人民网",
            "经济日报",
            "cls.cn",
            "stcn.com",
            "cs.com.cn",
        ),
    ),
    (
        "portal",
        1,
        2,
        (
            "新浪财经",
            "东方财富",
            "同花顺",
            "网易财经",
            "腾讯财经",
            "搜狐",
            "雪球",
            "金融界",
            "和讯",
            "eastmoney",
            "sina",
            "10jqka",
            "xueqiu",
        ),
    ),
)

_SOURCE_TIER_RANK: Dict[str, int] = {
    tier: rank for tier, rank, _adjustment, _keywords in _SOURCE_TIER_RULES
}

SOURCE_TIER_UNKNOWN = "unknown"
SOURCE_TIER_UNKNOWN_RANK = 0
SOURCE_TIER_UNKNOWN_ADJUSTMENT = 0

_AMOUNT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:亿|万|%)")
_QUALITATIVE_WORDS: Tuple[str, ...] = (
    "重大",
    "首次",
    "控股股东",
    "实控人",
    "清仓式",
    "全部退出",
)

AMOUNT_ADJUSTMENT = 5
QUALITATIVE_ADJUSTMENT = 8


def _detect_source_tier(haystack: str) -> Tuple[str, int, int]:
    """按 source/url/title 识别来源类型，未命中返回 unknown（不加不减）。"""

    for tier, rank, adjustment, keywords in _SOURCE_TIER_RULES:
        if any(keyword in haystack for keyword in keywords):
            return tier, rank, adjustment
    return SOURCE_TIER_UNKNOWN, SOURCE_TIER_UNKNOWN_RANK, SOURCE_TIER_UNKNOWN_ADJUSTMENT


def _detect_magnitude(text: str) -> Tuple[List[str], int]:
    """检测明确金额/百分比与重大定性词，只做信号加权，不设硬阈值。"""

    flags: List[str] = []
    adjustment = 0
    amount_match = _AMOUNT_RE.search(text)
    if amount_match:
        flags.append(f"amount:{amount_match.group(0).strip()}")
        adjustment += AMOUNT_ADJUSTMENT
    for word in _QUALITATIVE_WORDS:
        if word in text:
            flags.append(f"qualitative:{word}")
            adjustment += QUALITATIVE_ADJUSTMENT
            break
    return flags, adjustment


def score_stock_news_item(
    item: Mapping[str, Any],
    *,
    stock_code: str = "",
    stock_name: str = "",
) -> Dict[str, Any]:
    """给一条个股锚定的新闻计算重要度分（仅排序展示）。"""

    title = str(item.get("title") or "")
    snippet = str(item.get("snippet") or item.get("summary") or "")
    content = str(item.get("content") or "")
    text = " ".join(part for part in (title, snippet, content) if part)

    category_result = classify_event_category(title, snippet, content)
    categories = list(dict.fromkeys(category_result.get("all_categories") or [CATEGORY_OTHER]))
    category = max(
        categories,
        key=lambda value: STOCK_EVENT_BASE_SCORE.get(value, STOCK_EVENT_BASE_SCORE[CATEGORY_OTHER]),
    )
    base_score = STOCK_EVENT_BASE_SCORE.get(category, STOCK_EVENT_BASE_SCORE[CATEGORY_OTHER])

    events = classify_news_item(dict(item))
    event_types = [str(event.get("event_type") or "") for event in events]
    event_types = [value for value in event_types if value]
    event_type = ""
    if event_types:
        event_type = max(event_types, key=lambda value: EVENT_TYPE_BASE_SCORE.get(value, 0))
        base_score = max(base_score, EVENT_TYPE_BASE_SCORE.get(event_type, 0))

    source_haystack = " ".join(
        part for part in (str(item.get("source") or ""), str(item.get("url") or ""), title) if part
    )
    source_tier, _tier_rank, source_adjustment = _detect_source_tier(source_haystack)
    magnitude_flags, magnitude_adjustment = _detect_magnitude(text)

    score = max(0, min(100, base_score + source_adjustment + magnitude_adjustment))
    return {
        "event_category": category,
        "event_categories": categories,
        "event_type": event_type,
        "base_score": base_score,
        "source_tier": source_tier,
        "source_adjustment": source_adjustment,
        "magnitude_flags": magnitude_flags,
        "magnitude_adjustment": magnitude_adjustment,
        "score": score,
        "display_only": True,
        "rule_version": RULE_VERSION,
    }


def _sort_key(item: Mapping[str, Any]) -> Tuple[int, int, int]:
    rank = item.get("stock_news_rank") if isinstance(item.get("stock_news_rank"), dict) else {}
    source_tier = str(rank.get("source_tier") or SOURCE_TIER_UNKNOWN)
    return (
        int(rank.get("score") or 0),
        len(rank.get("magnitude_flags") or ()),
        _SOURCE_TIER_RANK.get(source_tier, SOURCE_TIER_UNKNOWN_RANK),
    )


def annotate_and_sort_stock_items(
    items: Sequence[Mapping[str, Any]],
    *,
    enabled: bool,
    stock_code: str = "",
    stock_name: str = "",
) -> List[Dict[str, Any]]:
    """给个股新闻附加 ``stock_news_rank`` 并稳定排序；关闭时原样返回。"""

    rows = list(items or [])
    if not enabled or not rows:
        return rows

    annotated: List[Dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, dict):
            annotated.append(item)
            continue
        enriched = dict(item)
        enriched["stock_news_rank"] = score_stock_news_item(
            item,
            stock_code=stock_code,
            stock_name=stock_name,
        )
        annotated.append(enriched)

    # 稳定排序：同分条目保持 provider 原始顺序，0 分沉底，不删除任何条目。
    annotated.sort(key=_sort_key, reverse=True)
    return annotated
