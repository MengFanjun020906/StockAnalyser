"""Question-specific evidence requirements for financial research only."""
from __future__ import annotations

import math
import re
from datetime import date

from src.agent.research_catalog import RECORD_TOOLS, allowed_tools, requested_records
from src.agent.research_disclosures import topic_pattern
from src.agent.research_investments import investment_kind
from src.agent.research_prices import verified_path
from src.agent.research_statements import TOOL as STATEMENT_TOOL, statement_values

_PRIMARY = ("research_disclosure", "research_company_reply")
_FIELDS = {"research_disclosure": "excerpt", "research_company_reply": "reply", "research_news": "snippet"}
_SOURCES = {"research_disclosure": "公告", "research_company_reply": "公司回复", "research_news": "新闻"}
_CODE = re.compile(r"(?<!\d)[03648]\d{5}(?!\d)")
_RANK = re.compile(r"^[ \t]*(?:\|\s*)?\*{0,2}(\d{1,3})\*{0,2}\s*(?:[.、)]|\|)(.*)$", re.M)
_TOPICS = {
    "持股": r"持有|持股|参股|股权投资",
    "合作": r"开展合作|达成合作|开展业务合作|签署合作协议|建立合作关系",
    "订单": r"取得订单|获得订单|签署合同|签订合同",
}
_NEGATIVE = re.compile(r"未|没有|否认|并无|不存在|不曾|不持有|尚无")
_AMBIGUOUS = re.compile(r"是否|可能|预计|传闻|拟将|计划|有望|如果|据称|[?？]")


_COUNT = r"(?:\d{1,4}|[一二三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])"


def _count(value):
    if value.isdecimal():
        return int(value) or None
    digits = "零一二三四五六七八九"
    left, tens, right = value.replace("两", "二").partition("十")
    return (digits.index(left or "一") * 10 + digits.index(right or "零")) if tens else digits.index(left)


def rank_count(question):
    match = re.search(rf"(?:前|top)\s*({_COUNT})"
                      r"(?![\d一二三四五六七八九十百千万]|\s*(?:个\s*)?(?:交易日|年|季度|月|天|日|周|小时|分钟))", question, re.I)
    return _count(match[1]) if match and len(match[1]) <= 3 else None


def requested_window(question):
    matches = re.findall(rf"(?<![\d一二三四五六七八九十百千万])({_COUNT})\s*个?\s*(?:完整(?:的)?)?交易日", question)
    return _count(matches[0]) if len(matches) == 1 else None


def asks_fact(question):
    return re.search(r"多少|哪天|何时|什么时候|几[次家笔股元天]|查一下|查询|核查|查证|有没有|有无|如何变化|怎样变化", question)


def asks_relationship(question):
    return (re.search("合作|持有|持股|参股|订单|签约|供货|供应商|股权", question)
            and re.search("是否|有无|核实|核对|查证|确认|澄清|真假|真的|有没有|吗", question))


def asks_returns(question):
    return requested_window(question) and re.search("上涨天数|累计涨幅|累计收益率|[涨跌]了多少|收涨几天|几天上涨|涨跌幅|区间收益|最大回撤|波动率", question)


def _numeric(row, field):
    value = row.get(field)
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def _record_codes(record, matches, question, as_of):
    """Count distinct dated observations for each issuer, never the requested arguments."""
    dates = {}
    fields = record.values
    require_all = False
    if record.tool == "get_tushare_margin_detail":
        selected = tuple(field for term, field in (("融资余额", "financing_balance"), ("融券余额", "short_balance"),
                                                   ("融资买入", "financing_buy"), ("两融余额", "margin_balance")) if term in question)
        fields = selected or fields
        require_all = bool(selected)
    elif record.tool == "get_tushare_repurchase" and re.search("金额|花了|多少钱|耗资", question):
        fields = ("amount",)
    elif record.tool == "get_tushare_dividend" and re.search("现金|派息|派现|每股|税前|含税", question):
        fields = ("cash_div_tax",) if re.search("税前|含税", question) else ("cash_div_tax", "cash_div")
    elif record.tool == "get_tushare_dragon_tiger_inst" and "机构" in question:
        fields = ("institution_net_inflow",)
    elif record.tool == "get_tushare_pledge_stat" and re.search("比例|质押率|占比", question):
        fields = ("pledge_ratio",)
    for call in matches:
        for row in (call.get("result_json") or {}).get("items") or []:
            if not isinstance(row, dict):
                continue
            code = str(row.get("ts_code") or row.get("code") or "").split(".")[0]
            stamp = _day(row.get(record.date), as_of)
            if not _CODE.fullmatch(code) or not stamp:
                continue
            if record.date == "trade_date":
                if re.search("今天|今日|当日", question) and stamp != as_of:
                    continue
                if re.search("本周|这周", question) and date.fromisoformat(stamp).isocalendar()[:2] != date.fromisoformat(as_of).isocalendar()[:2]:
                    continue
                if re.search("本月|这个月", question) and stamp[:7] != as_of[:7]:
                    continue
            if record.tool == "get_tushare_share_float" and not _day(row.get("float_date"), "9999-12-31"):
                continue
            if record.tool == "get_tushare_dividend":
                implemented = bool(re.search("已(?:经)?实施|已(?:经)?派发|已(?:经)?发放", question))
                if implemented and row.get("div_proc") != "实施":
                    continue
                record_date = _day(row.get("record_date"), "9999-12-31")
                pay_date = _day(row.get("pay_date"), as_of if implemented else "9999-12-31")
                if "登记日" in question and not record_date:
                    continue
                if (implemented or re.search("派息日|发放日|派发日", question)) and not pay_date:
                    continue
                if record_date and pay_date and record_date > pay_date:
                    continue
            if record.tool == "get_tushare_holder_trade":
                directions = {flag for term, flag in (("减持", "DE"), ("增持", "IN")) if term in question}
                if directions and row.get("in_de") not in directions:
                    continue
            if record.tool == "get_tushare_forecast" and re.search("上下限|区间|范围", question):
                if not any(_numeric(row, k + "_min") and _numeric(row, k + "_max") for k in ("net_profit", "p_change")):
                    continue
            if not (all if require_all else any)(_numeric(row, f) for f in fields):
                continue
            dates.setdefault(code, set()).add(stamp)
    required = 1
    if record.tool == "get_tushare_margin_detail":
        window = re.search(rf"(?:近|过去)\s*({_COUNT})\s*个?(?:交易)?[日天]", question)
        if window:
            required = _count(window[1]) or 1
    return {code for code, days in dates.items() if len(days) >= required}


def requirements(question, spec):
    """Each step describes an observable result, not a mandatory sequence of calls."""
    if spec["quick"] or re.search(r"我的持仓|我的组合|账户持仓", question):
        return []
    steps = []

    def need(key, goal, *tools):
        steps.append(dict(key=key, goal=goal, tools=list(tools)))

    foreign = re.search("港股|美股|海外上市公司", question)
    ranking = spec["requested_count"] and spec["relations"] and not foreign and re.search(
        r"公司|股票|个股|概念股|关联股|供应商|上市企业|受益股|标的", question)
    if ranking and re.search(r"(?i:ipo)|首次公开发行|赴港上市", question):
        need("event", "先查上市事件的公开进展，区分申请、获批、已上市和传闻", "research_news")
    if not foreign and (re.search("成分股|成份股", question) or (ranking and "概念" in question)):
        need("members", "核实概念成分的来源、时点和覆盖范围", "research_theme_members",
             "get_tushare_ths_member", "get_stockapi_sector_constituents")
    if ranking and spec["needs_corroboration"]:
        need("ranking", "每个名次单独一行，写六位证券代码及依据；逐家公司查公告或公司回复", *_PRIMARY)
    if spec["requires_text"]:
        need("text", "按公司和披露日核对公告原文", "research_disclosure")
    elif not foreign and not ranking and not spec.get("abstract") and asks_relationship(question):
        need("relationship", "核对公司的直接表述及披露日期，区分持股、订单、合作和技术适配", *_PRIMARY)
    if not foreign and re.search(r"主营.{0,8}(构成|占比|分布|分类)|分(地区|产品|行业).{0,5}收入", question):
        need("segments", "按报告期和指定分类核对主营构成", "research_segments")
    if not foreign and re.search("互动易|董秘回复|公司怎么回复", question) and not re.search("上证|沪市", question):
        need("reply", "核对公司回复正文与回复时间", "research_company_reply")
    if (not foreign and not spec.get("quick") and re.search("比较|对比|相比|差异", question)
            and re.search("盈利|毛利|净利|净资产收益", question)):
        need("profit", "核对两家公司同一报告期的盈利指标", "get_tushare_financial_indicators")
    issuer = _CODE.search(question) or spec.get("issuer")
    if spec.get("statement"):
        request = spec["statement"]
        labels = "、".join(field["label"] for field in request["fields"])
        need("statement", f"按报告期 {request['period']} 逐家公司核对{labels}、披露日期和金额", STATEMENT_TOOL)
    if not foreign and issuer and not (ranking or spec["requires_text"] or spec.get("illustration")):
        for record in requested_records(question):
            need(record.tool.removeprefix("get_tushare_"), f"逐家公司核对{record.label}记录的日期与数值", record.tool)
    if spec.get("index_window"):
        need("returns", "根据交易日历核对指数、区间及基准收盘点位，复算所问指标", "research_returns")
    elif not foreign and issuer and asks_returns(question):
        need("returns", "核实股票代码和完整交易区间，按收盘价复算涨跌、回撤及波动率", "research_returns")
    if spec["sector_today"]:
        need("industry", "取得当日涨跌幅榜", "get_sector_rankings")
        if re.search("原因|归因|为什么", question):
            need("cause", "查找与行业异动相关的消息，不能从涨跌直接推断原因", "research_news",
                 "get_cls_telegraph_news", "get_macro_finance_news", "get_tushare_announcements",
                 "get_stock_disclosure_events")
    if not steps and issuer and not foreign and asks_fact(question) and not spec.get("illustration"):
        sources = allowed_tools(spec) - {"get_market_indices", "get_sector_rankings", "research_theme_members",
                                         "get_tushare_trade_calendar", "get_tushare_index_daily"}
        need("issuer", "核对指定公司的一手资料或带证券代码的查询结果", *sorted(sources))
    return steps


def _day(value, as_of):
    try:
        stamp = str(value or "")[:10]
        if re.fullmatch(r"\d{8}", stamp):
            stamp = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
        day = date.fromisoformat(stamp).isoformat()
    except ValueError:
        return None
    return day if day <= as_of else None


def _facts(good, as_of):
    seen = set()
    for call in good:
        tool = call["tool"]
        if tool not in _FIELDS:
            continue
        for item in (call.get("result_json") or {}).get("items") or []:
            if not isinstance(item, dict):
                continue
            if item.get("fund_only"):
                continue
            body = str(item.get(_FIELDS[tool]) or "").strip()
            link = str(item.get("url") or "")
            stamp = str(item.get("ann_date") or item.get("date") or "")[:10]
            code = str(item.get("stock_code") or "")
            if tool == "research_news":
                codes = set(_CODE.findall(str(item.get("title") or "") + " " + body))
                code = codes.pop() if len(codes) == 1 else ""
            if not body or not re.fullmatch(r"https?://[^\s<>()\[\]]+", link) or not _CODE.fullmatch(code):
                continue
            day = _day(stamp, as_of)
            key = (code, link.split("#")[0], body)
            if not day or key in seen:
                continue
            seen.add(key)
            yield dict(code=code, source=tool, day=day, text=body, url=link)


def product_models(question):
    """Explicit letter/number product identifiers, excluding ranking expressions."""
    return list(dict.fromkeys(m for m in re.findall(
        r"(?<![a-z0-9])[a-z]{1,8}-?\d{2,5}[a-z]?(?![a-z0-9])", question, re.I
    ) if not re.match("top|sh|sz|hk|bj", m, re.I)))


def _supply_records(facts, question, themes):
    """Keep direct excerpts even if their wording falls short of the requested delivery stage."""
    models = product_models(question)
    batch = re.search("批量|批产|量产|规模供货", question)
    records = {}
    for fact in sorted(facts, key=lambda f: f["day"], reverse=True):
        if fact["source"] not in _PRIMARY:
            continue
        for clause in re.split(r"[。；！\n]", fact["text"]):
            if themes and not any(re.search(topic_pattern(t), clause, re.I) for t in themes):
                continue
            if models and not any(re.search(rf"(?<![a-z0-9]){re.escape(m)}(?![a-z0-9])", clause, re.I) for m in models):
                continue
            if not re.search("供货|供应商|获得订单|取得订单|签署合同|签订合同|交付|批量供应|批产|量产", clause):
                continue
            if _AMBIGUOUS.search(clause) or re.search("拟签|意向|有待|争取|力争|将于|正在认证", clause):
                continue
            denied = bool(_NEGATIVE.search(clause) or re.search("仅送样|尚在认证|不属于|不是|非.{0,8}供应商", clause))
            delivered = bool(re.search(r"(?:已|实现|开始|持续|完成|进入|形成|正式|稳定).{0,10}"
                                       r"(?:批量|批产|量产|规模).{0,5}(?:供货|供应|交付|配套|出货)", clause))
            other_models = set(m.casefold() for m in product_models(clause)) - set(m.casefold() for m in models)
            accepted = not denied and (not batch or delivered) and not (models and other_models)
            previous = records.get(fact["code"])
            if previous and (previous["day"] > fact["day"] or previous["denied"] or (previous["accepted"] and not denied)):
                continue
            records[fact["code"]] = dict(fact, text=clause.strip(), accepted=accepted, denied=denied)
    return records


def _signals(text):
    """Flag explicit statements for review. Do not treat questions or forecasts as assertions."""
    for clause in re.split(r"[。；！\n]", text):
        if _AMBIGUOUS.search(clause):
            continue
        for topic, pattern in _TOPICS.items():
            for match in re.finditer(pattern, clause):
                prefix = clause[max(0, match.start() - 15):match.start()]
                yield topic, bool(_NEGATIVE.search(prefix + match[0]))


def _disagreements(facts):
    signals = {}
    for fact in facts:
        for topic, negated in _signals(fact["text"]):
            sides = signals.setdefault((fact["code"], topic), {True: [], False: []})
            sides[negated].append(fact)
    for (code, topic), sides in signals.items():
        pair = next(((a, b) for a in sides[True] for b in sides[False]
                     if a["url"].split("#")[0] != b["url"].split("#")[0]
                     and (a["source"] in _PRIMARY or b["source"] in _PRIMARY)), None)
        if pair:
            yield dict(code=code, topic=topic, records=[
                dict(source=_SOURCES[r["source"]], date=r["day"], url=r["url"], negative=i == 0)
                for i, r in enumerate(pair)])


def common_financial_period(question, calls):
    companies = {}
    for c in calls:
        if c["tool"] != "get_tushare_financial_indicators" or not c.get("success"):
            continue
        for row in (c.get("result_json") or {}).get("items", []):
            code = str(row.get("ts_code") or "").split(".")[0]
            period = str(row.get("end_date") or "")
            if re.fullmatch(r"\d{6}", code) and re.fullmatch(r"\d{8}", period):
                companies.setdefault(code, {}).setdefault(period, row)
    codes = set(re.findall(r"(?<!\d)\d{6}(?!\d)", question))
    if len(companies) < 2 or (codes and set(companies) != codes):
        return {}, ""
    common = set.intersection(*(set(rows) for rows in companies.values()))
    if not common:
        return {}, ""
    return companies, max(common)


def assess(spec, question, answer, good, *, common_period=False):
    """Track evidence coverage across attempts without counting a lead as primary evidence."""
    facts = list(_facts(good, spec["as_of"]))
    themes = {str((c.get("arguments") or {}).get("theme") or "").removesuffix("概念股").removesuffix("概念")
              for c in good if c["tool"] == "research_theme_members" and isinstance(c.get("arguments"), dict)}
    themes = {t.casefold() for t in themes if t and t.casefold() in question.casefold()}
    required = set(_CODE.findall(question)) or set(_CODE.findall(spec.get("issuer") or ""))
    steps, gaps = [], []
    supply = {}
    for step in spec.get("evidence_plan", []):
        key = step["key"]
        tools = step["tools"]
        matches = [c for c in good if c["tool"] in tools]
        codes = {r["code"] for r in facts if r["source"] in tools}
        missing = set()
        satisfied = bool(matches)
        if key == "statement":
            codes = set(statement_values(spec, matches, required))
            missing = required - codes
            satisfied = bool(codes) and not missing
        elif key == "issuer":
            for call in matches:
                codes.update((call.get("research_evidence") or {}).get("issuers", []))
            missing = required - codes
            satisfied = bool(codes) and not missing
        elif len(tools) == 1 and tools[0] in RECORD_TOOLS:
            codes = _record_codes(RECORD_TOOLS[tools[0]], matches, question, spec["as_of"])
            missing = required - codes
            satisfied = bool(codes) and not missing
        elif key in {"text", "relationship", "reply", "segments"}:
            if key == "segments":
                rows = [c.get("result_json") or {} for c in matches]
                if any(item["key"] == "profit" for item in spec["evidence_plan"]):
                    companies, period = common_financial_period(question, good)
                    rows = [r for r in rows if period and str(r.get("period")).replace("-", "") == period
                            and r.get("stock_code") in companies]
                    required_segments = set(companies)
                else:
                    required_segments = set()
                dims = set(re.findall("产品|行业|地区", question))
                years = set(re.findall(r"(20\d{2})年", question))
                codes = {r["stock_code"] for r in rows if r.get("stock_code")
                         and (not dims or r.get("dimension") in dims)
                         and (not years or str(r.get("period"))[:4] in years)}
                if len(codes) > 1 and re.search("比较|对比|相比|差异", question):
                    aligned = {(r.get("period"), r.get("dimension")) for r in rows if r.get("stock_code") in codes}
                    if not any({r.get("stock_code") for r in rows if (r.get("period"), r.get("dimension")) == pair}
                               >= codes for pair in aligned):
                        codes.clear()
            missing = required - codes
            if key == "segments":
                missing |= required_segments - codes
            satisfied = bool(codes) and not missing
        elif key == "profit":
            satisfied = common_period
        elif key == "returns":
            periods = requested_window(question)
            window = spec.get("index_window")
            paths = [d for c in matches if (d := c.get("result_json")) and verified_path(d)
                     and d["end"] <= spec["as_of"] and ("波动率" not in question or d["periods"] > 1)]
            if window:
                satisfied = any(d.get("index_window") == window and d.get("code") == window["code"]
                                and d["start"] < window["start"] <= d["end"] <= window["end"] for d in paths)
            else:
                series = {str(d.get("code")).split(".")[0]: tuple(row["date"] for row in d["closes"])
                          for d in paths if d["periods"] == periods and not d.get("index_window")}
                missing = required - series.keys()
                satisfied = not missing and len({series[k] for k in required}) == 1
        elif key == "event":
            satisfied = False
            for c in matches:
                for item in (c.get("result_json") or {}).get("items", []):
                    if not isinstance(item, dict) or not item.get("url"):
                        continue
                    if not _day(item.get("date"), spec["as_of"]):
                        continue
                    body = f"{item.get('title', '')} {item.get('snippet', '')}".casefold()
                    if re.search(r"ipo|上市(?!公司|企业)|招股|递表|公开发行", body) and (
                            not themes or any(re.search(topic_pattern(t), body, re.I) for t in themes)):
                        satisfied = True
        elif key == "members":
            satisfied = bool(themes)
        elif key == "ranking":
            if themes:
                codes = {r["code"] for r in facts if r["source"] in tools
                         and any(re.search(topic_pattern(t), r["text"], re.I) for t in themes)}
            if any(s["key"] == "members" for s in spec["evidence_plan"]) and not themes:
                codes.clear()
            if spec.get("supply"):
                supply = _supply_records(facts, question, themes)
                codes &= {code for code, record in supply.items() if record["accepted"]}
            if themes and any(s["key"] == "event" for s in spec["evidence_plan"]):
                entitled, denied = set(), set()
                for fact in facts:
                    if fact["source"] not in tools:
                        continue
                    for topic in themes:
                        kind = investment_kind(fact["text"], topic)
                        if kind == "否定表述":
                            denied.add(fact["code"])
                        elif kind or any(
                            re.search(topic_pattern(topic), sentence, re.I)
                            and re.search("签订合同|签署合同|获得订单|签署合作协议|达成合作", sentence)
                            and not (_AMBIGUOUS.search(sentence) or _NEGATIVE.search(sentence))
                            for sentence in re.split(r"[。！？；]", fact["text"])
                        ):
                            entitled.add(fact["code"])
                codes &= entitled - denied
            stakes = {}
            for c in matches:
                for row in (c.get("result_json") or {}).get("items") or []:
                    if not isinstance(row, dict) or not row.get("issuer_stake") or not row.get("stock_code"):
                        continue
                    if any(re.search(topic_pattern(t), row.get("excerpt", ""), re.I) for t in themes):
                        stakes.setdefault(row["stock_code"], set()).add(float(row["issuer_stake"]["percent"]))
            for _, line in _RANK.findall(answer):
                ratios = re.findall(r"(\d+(?:\.\d+)?)\s*[%％]", line)
                for code in _CODE.findall(line):
                    if code in stakes and any(float(r) not in stakes[code] for r in ratios):
                        codes.discard(code)
            rows = [(int(n), set(_CODE.findall(line))) for n, line in _RANK.findall(answer)]
            ranked = [next(iter(row)) for _, row in rows if len(row) == 1]
            missing = set(ranked) - codes
            target = spec.get("requested_count") or len(rows)
            satisfied = (bool(rows) and {n for n, _ in rows} == set(range(1, target + 1))
                         and len(set(ranked)) == len(rows) == len({n for n, _ in rows})
                         and not missing)
        elif key == "industry":
            satisfied = any(str(row.get("trade_date") or row.get("date") or "").replace("-", "")[:8]
                            == spec["as_of"].replace("-", "") for c in matches
                            for row in (c.get("result_json") or {}).get(spec.get("sector_side", "top_sectors"), [])
                            if isinstance(row, dict))
        suffix = "（" + "、".join(sorted(missing)[:10]) + "）" if missing else ""
        goal = step["goal"] + suffix
        steps.append(dict(key=key, goal=goal, covered=satisfied, missing_codes=sorted(missing)))
        if not satisfied:
            gaps.append(goal)
    scoped = [r for r in facts if not required or r["code"] in required]
    if themes:
        scoped = [r for r in scoped if any(re.search(topic_pattern(t), r["text"], re.I) for t in themes)]
    audit = dict(steps=steps, gaps=gaps, disagreements=list(_disagreements(scoped))[:6])
    if supply:
        audit["supply_records"] = list(supply.values())[:12]
    return audit


def conflict_note(report):
    lines = []
    for conflict in report["disagreements"]:
        links = [f"[{r['date']} {r['source']}（{'否定表述' if r['negative'] else '肯定表述'}）]({r['url']})"
                 for r in conflict["records"]]
        lines.append(f"- {conflict['code']} 的{conflict['topic']}表述需核对。{' 与 '.join(links)}")
    return "\n".join(lines)
