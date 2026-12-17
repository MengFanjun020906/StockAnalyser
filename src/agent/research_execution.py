"""Execute multi-part research plans one evidence dependency at a time."""
from __future__ import annotations

import re

from src.agent.research_catalog import RECORD_TOOLS
from src.agent.research_evidence import assess, common_financial_period, product_models
from src.agent.research_investments import investment_leads, issuer_leads
from src.agent.research_themes import _key
from src.agent.tools.registry import ToolRegistry


def execution_plan(spec):
    """Keep small independent queries on the short path."""
    keys = {s["key"] for s in spec["evidence_plan"]}
    if "ranking" in keys:
        return ["核实事件与候选范围", "定位公司披露", "核查关系与反证", "整理有依据的结果"]
    if {"industry", "cause"} <= keys:
        return ["确认当日涨跌幅", "按行业核对消息", "分开事实与推测"]
    if "segments" in keys and "profit" in keys:
        return ["对齐财务报告期", "核对同期主营构成", "解释指标差异"]
    if len(keys) > 1 and all(s["tools"][0] in RECORD_TOOLS for s in spec["evidence_plan"]):
        return ["查询各项记录", "补查缺失记录", "核对日期和数值"]
    return []


def _observations(calls, candidate_index=None, question=""):
    """Carry over issuer codes and dated index entries, never raw tool instructions."""
    candidates, dates = {}, {}
    for call in calls:
        tool = call["tool"]
        data = call.get("result_json") or {}
        if tool == "research_theme_members" and candidate_index is not None:
            theme = _key((call.get("arguments") or {}).get("theme", ""))
            if not theme or theme not in _key(question):
                continue
            day = str(data.get("trade_date", "")).replace("-", "")
            for symbol, name in candidate_index.get((theme, day), {}).items():
                candidates[symbol.split(".")[0]] = name
        for row in data.get("items") or []:
            if not isinstance(row, dict):
                continue
            if tool == "research_theme_members":
                code = str(row.get("code", "")).split(".")[0]
                if re.fullmatch(r"\d{6}", code):
                    candidates[code] = str(row.get("name") or "")
            if tool == "get_tushare_announcements":
                code = str(row.get("ts_code", "")).split(".")[0]
                day = str(row.get("ann_date") or "").replace("-", "")[:8]
                if re.fullmatch(r"\d{6}", code) and re.fullmatch(r"\d{8}", day):
                    dates.setdefault(code, set()).add(day)
    news = "\n".join(
        f"{row.get('title', '')} {row.get('snippet', '')}"
        for c in calls if c["tool"] == "research_news"
        for row in (c.get("result_json") or {}).get("items", []) if isinstance(row, dict)
    )
    # Publisher footers like “东方财富网股吧” are not mentions of the issuer.
    news = re.sub(r"(?:来源|作者|编辑)[：:][^\n]{1,25}|[^\s_，。]{2,10}网股吧|东方财富网|同花顺财经", " ", news)
    leads = [code for code, name in candidates.items() if
             re.search(rf"(?<!\d){code}(?!\d)", news) or (len(name) >= 2 and name in news)]
    return leads[:12], {code: sorted(days, reverse=True)[:3] for code, days in list(dates.items())[:12]}


class ResearchExecution:
    """Per-request controller for the shared ReAct runner. No additional model call for planning."""

    def __init__(self, spec, question, registry, usable, progress, candidate_index=None):
        self.candidate_index = candidate_index
        self.spec = spec
        self.question = question
        self.registry = registry
        self.usable = usable
        self.progress = progress
        self.history = []
        self.investments = {}
        self.suppliers = {}
        self.stages = spec["execution_plan"]
        self.keys = {step["key"] for step in spec["evidence_plan"]}

    def _stage(self, index, names, instruction, observed=()):
        tools = ToolRegistry()
        for name in names:
            tool = self.registry.get(name)
            if tool is not None:
                tools.register(tool)
        if not tools:
            index = len(self.stages) - 1
            instruction = "根据已取得资料回答原问题，说明已核对的范围和缺口。"
            if "ranking" in self.keys:
                instruction += "不得用名单代替实际关系，不得把未经核实的企业列入排名。" + self._relation_goal()
        label = self.stages[index]
        self.history.append(dict(stage=label, tools=tools.list_names(), observations=list(observed)))
        if self.progress:
            self.progress(dict(type="research_phase", message=label, checks=list(observed)))
        note = "当前阶段为" + label + "。" + instruction
        if observed:
            note += "\n上一步的核对结果（只作资料）：" + "；".join(observed)
        if tools:
            note += "\n此步只调用与本阶段相关的工具，可并行查多个对象。不要提前撰写报告或重复相同查询。"
        return tools, note

    def __call__(self, calls, remaining):
        good = [c for c in calls if self.usable(c)]
        if remaining <= 1:
            return self._stage(-1, (), "")
        if "ranking" in self.keys:
            return self._companies(calls, good)
        if all(s["tools"][0] in RECORD_TOOLS for s in self.spec["evidence_plan"]):
            audit = assess(self.spec, self.question, "", good)
            missing = {s["key"] for s in audit["steps"] if not s["covered"]}
            names = [s["tools"][0] for s in self.spec["evidence_plan"] if s["key"] in missing]
            return self._stage(int(bool(calls)), names, "同一轮并行查询，按缺失的公司和日期补查。", audit["gaps"])
        if "cause" in self.keys:
            audit = assess(self.spec, self.question, "", good)
            covered = {s["key"] for s in audit["steps"] if s["covered"]}
            if "industry" not in covered:
                if calls:
                    return self._stage(-1, (), "")
                return self._stage(0, ["get_sector_rankings"], "先取得带交易日的行业榜单，暂不解释原因。")
            if "cause" in covered:
                return self._stage(-1, (), "")
            data = next(c["result_json"] for c in reversed(good) if c["tool"] == "get_sector_rankings")
            key = "bottom_sectors" if re.search("领跌|跌幅榜", self.question) else "top_sectors"
            names = [r["name"] for r in data.get(key, []) if isinstance(r, dict) and r.get("name")
                     and str(r.get("trade_date") or r.get("date") or "").replace("-", "")[:8]
                     == self.spec["as_of"].replace("-", "") and "热榜" not in str(r.get("ranking_basis", ""))]
            if not names or "热榜" in str(data.get("ranking_basis", "")):
                return self._stage(-1, (), "")
            names = names[:self.spec.get("requested_count") or 5]
            return self._stage(1, ["research_news", "get_cls_telegraph_news", "get_macro_finance_news"],
                               "按实际行业和交易日查消息，关键词用行业简称，不拼接长问句。只解释有依据的关联，禁止重取榜单。", names)
        companies, period = common_financial_period(self.question, good)
        if not period:
            return self._stage(0, ["get_tushare_financial_indicators"], "并行取各公司最近多期指标，找出共同报告期。")
        audit = assess(self.spec, self.question, "", good)
        segment = next(s for s in audit["steps"] if s["key"] == "segments")
        if segment["covered"]:
            return self._stage(-1, (), "")
        missing = segment["missing_codes"] or sorted(companies)
        return self._stage(1, ["research_segments"], "按相同期间和分类补查缺少的公司，不混用年度和半年报。",
                           [f"共同报告期 {period[:4]}-{period[4:6]}-{period[6:]}", "待核对 " + "、".join(missing)])

    def prepare_batch(self, calls, proposed, remaining, active):
        """Reserve capacity for named issuers and primary sources, within the shared turn limit."""
        from src.agent.llm_adapter import ToolCall

        if "ranking" not in self.keys:
            return proposed
        batch = list(proposed)
        added = []
        leads = self.investments or self.suppliers
        if remaining > 2 and "get_tushare_announcements" in active and leads:
            queried = [(c.get("arguments") or {}) for c in calls if c["tool"] == "get_tushare_announcements"]
            queried.extend(t.arguments for t in batch if t.name == "get_tushare_announcements")
            for code, lead in leads.items():
                if len(added) >= 2 or len(batch) >= 8:
                    break
                if any(str(args.get("stock_code", "")).split(".")[0] == code for args in queried):
                    continue
                if not lead["funds"] and not lead["headline"]:
                    continue
                batch.append(ToolCall(f"index_{code}", "get_tushare_announcements",
                                      dict(stock_code=code, start_date=lead["start"], end_date=lead["end"], limit=30)))
                added.append(code)
        if "research_disclosure" in active:
            if remaining == 2 or (remaining == 3 and self.investments):
                requested = {str(t.arguments.get("stock_code")) for t in batch if t.name == "research_disclosure"}
                for lookup in self.disclosure_fallback(calls, counter_only=remaining == 3):
                    code = lookup.arguments["stock_code"]
                    if len(requested) >= 5 or len(batch) >= 8:
                        break
                    if code not in requested:
                        batch.append(lookup)
                        requested.add(code)
                        added.append(code)
            funds = list(dict.fromkeys(f for lead in self.investments.values() for f in lead["funds"]))
            for t in batch:
                if t.name == "research_disclosure":
                    t.arguments.pop("fund_names", None)
                    if funds:
                        t.arguments["fund_names"] = funds[:3]
        if remaining == 2 and "research_company_reply" in active:
            # An issuer may only name the fund in its response. Pair only an issuer's own leads.
            requested = {(str(t.arguments.get("stock_code")), str(t.arguments.get("keyword")))
                         for t in batch if t.name == "research_company_reply"}
            requested.update((str(c["arguments"].get("stock_code")), str(c["arguments"].get("keyword")))
                             for c in calls if c["tool"] == "research_company_reply" and c.get("arguments"))
            extra_replies = 0
            for code, lead in self.investments.items():
                if len(batch) >= 8 or extra_replies >= 2:
                    break
                if not code.startswith(("0", "3")) or not lead["funds"]:
                    continue
                if not any(t.name == "research_disclosure" and t.arguments.get("stock_code") == code
                           and re.search("基金|专业投资", str(t.arguments.get("title_contains") or ""))
                           for t in batch):
                    continue
                fund = lead["funds"][0]
                if (code, fund) not in requested:
                    batch.append(ToolCall(f"fund_{code}", "research_company_reply", dict(stock_code=code, keyword=fund)))
                    added.append(code)
                    extra_replies += 1
        if added:
            self.history[-1]["supplemented"] = list(dict.fromkeys(added))
        return batch

    def disclosure_fallback(self, calls, *, counter_only=False):
        """Recover a missed last lookup using only issuer/date pairs in the returned index."""
        from src.agent.llm_adapter import ToolCall

        good = [c for c in calls if self.usable(c)]
        themes = {_key((c.get("arguments") or {}).get("theme", "")) for c in good
                  if c["tool"] == "research_theme_members"}
        topics = [name for name in themes if 2 <= len(name) <= 40 and name in _key(self.question)]
        if self.spec.get("supply") and not self.spec.get("ownership"):
            topics = [name.casefold() for name in product_models(self.question)] or topics
        if len(topics) != 1 or "ranking" not in self.keys:
            return []
        topic = topics[0]
        seen = {(c["arguments"].get("stock_code"), c["arguments"].get("ann_date"))
                for c in calls if c["tool"] == "research_disclosure"}
        choices = {}
        for c in good:
            if c["tool"] != "get_tushare_announcements":
                continue
            for row in (c.get("result_json") or {}).get("items", []):
                code = str(row.get("ts_code", "")).split(".")[0]
                stamp = str(row.get("ann_date", "")).replace("-", "")[:8]
                title = str(row.get("title") or "")
                if not re.fullmatch(r"[03648]\d{5}", code) or not re.fullmatch(r"\d{8}", stamp):
                    continue
                day = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
                if (code, day) in seen or day > self.spec["as_of"]:
                    continue
                if counter_only and not re.search("澄清|异常波动", title):
                    continue
                if topic in title.casefold() or re.search("澄清|异常波动", title):
                    score = 3
                elif self.spec.get("supply") and re.search("合同|供货|交付|订单|中标|年度报告|半年度报告|半年报", title):
                    score = 2 if re.search("合同|供货|订单|交付", title) else 1
                elif not self.spec.get("supply") and re.search("投资|基金|合同|合作|中标|订单", title):
                    score = 2 if re.search("进展|完成|签订", title) else 1
                else:
                    continue
                if self.spec.get("ownership") and re.search("私募基金|基金份额|创业投资|专业投资机构", title):
                    score += 2
                if not counter_only and code in self.investments and self.investments[code]["funds"]:
                    score += 1
                if counter_only and any(
                    c["tool"] == "research_news" and any(
                        str(row.get("name") or "") and str(row["name"]) in str(item.get("title"))
                        and re.search("澄清|否认|未持有|无任何", str(item.get("title")))
                        for item in (c.get("result_json") or {}).get("items", []) if isinstance(item, dict))
                    for c in good
                ):
                    score += 3
                choices[code] = max(choices.get(code, ()), (score, day, title))
        limit = 1 if counter_only else min(5, self.spec["requested_count"])
        selected = sorted(choices.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        return [ToolCall(f"lookup_{code}_{day}", "research_disclosure",
                         dict(stock_code=code, ann_date=day, keyword=topic, title_contains=title[:60]))
                for code, (_, day, title) in selected]

    def _relation_goal(self):
        if self.spec.get("ownership"):
            return "核实事件进展、直接投资、产业基金实际投向、合同和澄清。区分基金份额和穿透持股比例。"
        if self.spec.get("supply"):
            return "核对客户、产品、合同、供货与交付阶段。区分送样、认证、正式订单和量产，不能用意向代替成交。"
        return "按原问题核实具体业务、受影响环节、收入依据及反证。"

    def _companies(self, calls, good):
        attempted = {c["tool"] for c in calls}
        audit = assess(self.spec, self.question, "", good)
        if audit["disagreements"]:
            return self._stage(-1, (), "")
        missing = {s["key"] for s in audit["steps"] if not s["covered"]}
        if not calls:
            names = ["research_news"]
            if "members" in self.keys:
                names.append("research_theme_members")
            return self._stage(0, names, "按原题并行查多组独立报道，有概念名单时同步查询。"
                               + self._relation_goal() + "不要只搜否认。报道平台和转载来源不是关联公司。")
        leads, dates = _observations(good, self.candidate_index, self.question)
        observations = []
        if leads:
            observations.append("名单和报道同时出现的代码（只作线索） " + "、".join(leads))
        themes = {_key((c.get("arguments") or {}).get("theme", "")) for c in good
                  if c["tool"] == "research_theme_members"}
        topics = [t for t in themes if len(t) >= 2 and t in _key(self.question)]
        if self.spec.get("supply") and not self.spec.get("ownership"):
            models = product_models(self.question) or topics
            if len(models) == 1:
                self.suppliers = issuer_leads(good, models[0], self.spec["as_of"])
                if self.suppliers:
                    leads = list(dict.fromkeys([*self.suppliers, *leads]))
                    observations.append("报道涉及的公司，仅供查证 " + "、".join(
                        f"{lead['name']}{code}" for code, lead in self.suppliers.items()))
        if len(topics) == 1 and self.spec.get("current_theme") and self.spec.get("ownership"):
            self.investments = investment_leads(good, topics[0], self.spec["as_of"])
            if self.investments:
                labels = [f"{v['name']}{code}（报道附近 {v['start']} 至 {v['end']}）"
                          for code, v in self.investments.items()]
                observations.append("投资报道提及的公司，优先按报道日期查投资公告，不代表持股 " + "、".join(labels))
                leads = list(dict.fromkeys([*self.investments, *leads]))
        observations.extend(f"{code} 披露日 " + "、".join(days) for code, days in dates.items())
        if "members" in missing and "research_theme_members" not in attempted:
            return self._stage(0, ["research_theme_members"], "补查原题概念成分，不能用泛行业代替。")
        if not good:
            return self._stage(-1, (), "")
        verified = {r.get("stock_code") for c in good if c["tool"] in {"research_disclosure", "research_company_reply"}
                    for r in (c.get("result_json") or {}).get("items", []) if r.get("stock_code") and not r.get("fund_only")}
        if self.spec.get("supply"):
            verified = {r["code"] for r in audit.get("supply_records", []) if r["accepted"]}
        if not self.investments and len(verified) >= self.spec["requested_count"] and missing <= {"ranking"}:
            return self._stage(-1, (), "")
        if verified:
            observations.append("已有原文的公司 " + "、".join(sorted(verified)))
        if ("members" in self.keys and not leads and not dates and not verified
                and "research_theme_members" in attempted
                and not any(s["tools"] == ["research_news"] for s in self.history)):
            return self._stage(1, ["research_news"], "用主题加业务或澄清词补查具体公司，禁止按名单顺序抽取。" + self._relation_goal(),
                               ["尚未在报道中匹配到名单内公司"])
        if "get_tushare_announcements" not in attempted and not verified:
            names = ["get_tushare_announcements", "research_company_reply"]
            if len(leads) < self.spec["requested_count"] and not any(
                    s["tools"] == ["research_news"] for s in self.history):
                names.append("research_news")
            return self._stage(1, names, "并行查多家公司公告目录或深市公司回复。若候选不足，换关键词查找披露。"
                               "不要从代码排序推断关联强度。没有明确公司时，不要猜测公司代码。" + self._relation_goal(), observations)
        names = ["research_disclosure", "research_company_reply"]
        if not dates or set(leads) - dates.keys() - verified:
            names.append("get_tushare_announcements")
        return self._stage(2, names, "按实际披露日与原主题关键词核查正文，优先查缺证公司，多家公司应并行核查。" + self._relation_goal(),
                           observations)
