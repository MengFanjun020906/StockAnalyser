"""Resolve dated investment leads and keep first-party evidence at the issuer level."""
from __future__ import annotations

import re
from datetime import date, timedelta
from functools import lru_cache

from src.agent.research_disclosures import topic_pattern

_INTEREST = re.compile("间接投资|间接持股|实缴|参股|认购|入股|认缴|基金份额|持有.{0,10}股权")
_FUND = re.compile(r"(?:认购|参与投资|投资于|通过|《|认缴|出资方.{0,3}为)([\u4e00-\u9fff]{4,12}?)(?:创业投资|基金份额|基金|（全名)")
_UNCERTAIN = re.compile("是否|不排除|未曾|并未|尚未|未直接|未持有|无任何|不存在|没有|否认|拟投资|拟认购|拟参股|计划|传闻|可能|[?？]")


@lru_cache(maxsize=1)
def _issuers():
    from src.services.name_to_code_resolver import _get_stock_index_name_to_code
    return {n: c for n, c in _get_stock_index_name_to_code().items()
            if len(n) >= 3 and re.fullmatch(r"[03648]\d{5}", c)}


def investment_leads(calls, topic, as_of):
    return issuer_leads(calls, topic, as_of, ownership=True)


def issuer_leads(calls, topic, as_of, *, ownership=False):
    """The stock index supplies identities only. The article date narrows the filing search."""
    leads = {}
    for call in calls:
        if call["tool"] != "research_news":
            continue
        for row in (call.get("result_json") or {}).get("items") or []:
            if not isinstance(row, dict) or not row.get("url"):
                continue
            try:
                stamp = date.fromisoformat(str(row.get("date"))[:10])
            except ValueError:
                continue
            if stamp.isoformat() > as_of:
                continue
            title = str(row.get("title") or "")
            raw = title + "\n" + str(row.get("snippet") or "")
            text = re.sub(r"(?:来源|作者|编辑)[：:][^\n]{1,25}|东方财富网|同花顺财经|证券时报网", "", raw)
            subject = _INTEREST.search(text) if ownership else re.search("供货|供应商|交付|配套|批产|订单|零部件", text)
            if not subject or not re.search(topic_pattern(topic), text, re.I):
                continue
            funds = [f.removeprefix("认购") for f in _FUND.findall(text)
                     if f not in ("有限合伙", "私募股权", "私募投资")] if ownership else []
            for name, code in _issuers().items():
                if name not in text:
                    continue
                score = (bool(funds), name in title, "公告" in text, stamp)
                if code not in leads or score > leads[code]["score"]:
                    leads[code] = dict(name=name, score=score, headline=name in title, funds=funds[:2],
                                       start=(stamp - timedelta(days=40)).strftime("%Y%m%d"),
                                       end=min(stamp + timedelta(days=7), date.fromisoformat(as_of)).strftime("%Y%m%d"))
    return dict(sorted(leads.items(), key=lambda p: p[1]["score"], reverse=True)[:12])


def investment_kind(text, topic):
    """Identify the strongest explicit statement within a single clause."""
    pattern = topic_pattern(topic)
    if not re.search(pattern, text, re.I):
        return ""
    for sentence in re.split(r"[。！；\n]", text):
        if not re.search(pattern, sentence, re.I):
            continue
        if re.search("是否|[?？]|若持有|假如|拟通过|若通过|未曾|并未|尚未|未间接|不持有|无意|正在考虑", sentence):
            continue
        if re.search("未持有|未直接或间接持有|无任何业务往来|未开展业务合作|否认持股|未投资|没有投资", sentence):
            return "否定表述"
        if _UNCERTAIN.search(sentence):
            continue
        if re.search(r"(?:间接投资于?|间接持有|间接入股).{0,24}(?:" + pattern + ")", sentence, re.I):
            return "间接投资"
        if re.search(r"(?:持有|参股|入股|投资于).{0,16}(?:" + pattern + ")", sentence, re.I):
            return "投资披露"
    return ""


def _paid_in_reply(calls, code, fund, as_of):
    """A fund payment is not a holding in its portfolio companies."""
    candidates = []
    for c in calls:
        if c["tool"] != "research_company_reply":
            continue
        for item in (c.get("result_json") or {}).get("items") or []:
            if item.get("stock_code") != code or item.get("truncated"):
                continue
            day, url = str(item.get("date") or ""), str(item.get("url") or "")
            if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or day > as_of
                    or not re.fullmatch(r"https://irm\.cninfo\.com\.cn/ircs/question/questionDetail\?questionId=\d{6,24}", url)):
                continue
            text = re.sub(r"\s+", "", str(item.get("reply") or ""))
            for sentence in re.split(r"[。；\n]", text):
                if re.search("未|尚|计划|拟|预计|如果|是否|子公司|[?？]", sentence):
                    continue
                match = re.fullmatch(
                    r"(?:您好[，,])?(?:本)?公司已完成对" + re.escape(fund)
                    + r"(?:创业投资|股权投资|基金)[^，,]{0,30}的实缴出资[，,]出资份额为"
                    + r"((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:亿|万)?元)", sentence)
                if match:
                    candidates.append((day, url, match[1]))
    return max(candidates) if candidates else None


def investment_rows(calls, topic, as_of):
    """Evidence rows never transfer one company's percentages to another issuer."""
    names, selected = {}, {}
    for c in calls:
        if c["tool"] == "get_tushare_announcements":
            for r in (c.get("result_json") or {}).get("items") or []:
                if isinstance(r, dict) and r.get("name"):
                    names[str(r.get("ts_code")).split(".")[0]] = re.sub(r"[^\w*]", "", str(r["name"]))[:18]
    for c in calls:
        if c["tool"] != "research_disclosure":
            continue
        for r in (c.get("result_json") or {}).get("items") or []:
            code, day, url = (str(r.get(key) or "") for key in ("stock_code", "ann_date", "url"))
            if (not re.fullmatch(r"\d{6}", code) or not day or day > as_of
                    or not re.fullmatch(r"https://static\.cninfo\.com\.cn/finalpage/[^()\s]+#page=\d+", url)):
                continue
            text = r.get("excerpt") or ""
            kind = investment_kind(text, topic)
            fund = r.get("fund_only")
            if fund:
                if not re.fullmatch(r"[\u4e00-\u9fff]{4,12}", fund) or fund not in text:
                    continue
                kind = "基金披露"
            if not kind:
                continue
            note = {
                "基金披露": f"公告提及{fund}，最终投向待核实",
                "否定表述": "有否定表述，不能据此认定受益",
                "间接投资": "涉及间接投资，未核实上市公司穿透比例",
                "投资披露": "涉及投资，需核对主体和实际出资",
            }[kind]
            if kind == "否定表述" and "无任何业务往来" in text and "未持有" in text:
                note = "公司称无业务往来、未持股"
            link = f"[{day} 第{r['page']}页]({url})"
            if fund:
                payment = _paid_in_reply(calls, code, fund, as_of)
                if payment and payment[0] >= day:
                    when, source, amount = payment
                    note = f"公司称已向{fund}实缴{amount}，最终投向待核实"
                    link += f" · [{when} 公司回复]({source})"
            if kind == "间接投资" and r.get("issuer_stake"):
                stake = r["issuer_stake"]
                via = re.match(r"(?:本公司|公司)通过([\u4e00-\u9fff]{2,24})间接投资", stake["excerpt"])
                path = f"通过{via[1]}" if via else "公司披露"
                note = f"{path}穿透持股 {stake['percent']}%"
                if "不构成重大影响" in stake["excerpt"]:
                    note += "，公司称对业绩不构成重大影响"
                link += f" · [第{stake['page']}页]({url.split('#')[0]}#page={stake['page']})"
            key = (code, kind)
            entry = dict(code=code, name=names.get(code, ""), kind=kind, note=note, day=day, link=link)
            if key not in selected or selected[key]["day"] < day or (selected[key]["day"] == day and r.get("issuer_stake")):
                selected[key] = entry
    priority = ["间接投资", "投资披露", "否定表述", "基金披露"]
    return sorted(selected.values(), key=lambda row: (priority.index(row["kind"]), row["code"]))
