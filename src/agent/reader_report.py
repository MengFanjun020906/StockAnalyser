"""Chinese reader copy of a completed Agent report, separate from machine inputs."""
import re

from .pricing.report import _REASON_LABELS

_TERMS = {
    "mean_reversion_anchor": "均值回归参考价", "conditional_open": "条件开仓",
    "immediate_open": "可直接开仓", "pre_open": "盘前", "not_evaluable": "暂无法评估",
    "realtime_orderbook": "实时盘口", "get_realtime_quote": "实时行情", "analyze_trend": "趋势分析",
    "MA": "日均线", "MACD": "指数平滑异同移动平均线", "PE_TTM": "滚动市盈率",
    "PE": "市盈率", "PS": "市销率", "PB": "市净率", "EPS": "每股收益",
    "ROE": "净资产收益率", "AI": "人工智能", "first_buy": "第一类买点",
    "trending_down": "下行", "trending_up": "上行", "medium": "中等",
    "balanced": "均衡型", "regime": "趋势", "as_of": "截至", "blocked": "禁止开仓",
    "observation": "仅观察", "wait": "等待", "reject": "本轮不参与", "monitor": "观察",
    "open": "开仓", "SMC": "资金行为分析", "tushare_moneyflow_dc": "东方财富资金流",
    "N/A": "暂无数据", "strong_watch": "重点观察", "ATR": "平均真实波幅",
    "RSI": "相对强弱指标", "BOLL": "布林带", "KDJ": "随机指标", "VWAP": "成交量加权均价",
    "DIF": "快线", "DEA": "慢线", "EMA": "指数均线", "rangy": "震荡",
    "low": "低", "high": "高", "neutral": "中性", "risk_off": "风险偏高",
    "risk_on": "风险偏好回升", "hard_veto": "明确否决", "insufficient": "证据不足",
    "market_regime": "市场环境", "reentry": "再次评估价", "limited": "受限",
    "low_confidence": "低置信度", "true": "是", "false": "否", "status": "状态",
    "bias": "方向", "down": "向下", "up": "向上", "LH": "高点下移", "LL": "低点下移",
    "HH": "高点抬升", "HL": "低点抬升", "BOS": "结构突破", "CHoCH": "趋势转折",
    "near": "较近", "far": "较远", "unknown": "未知",
    "recent_zone_touch": "近期触及区间", "closed_bar_reversal_pattern": "收盘确认反转形态",
    "pattern_volume_confirmation": "成交量确认反转形态", "volume_breakdown": "放量跌破",
    "close_at_or_below_stop": "收盘价不高于止损位", "entry_analysis": "入场分析",
    "position_review": "持仓复盘", "watchlist_scan": "选股比较", "Planning": "分析计划",
    "Execute": "取证", "Judge": "裁判", "second_buy": "第二类买点", "third_buy": "第三类买点",
    "first_sell": "第一类卖点", "second_sell": "第二类卖点", "third_sell": "第三类卖点",
    "trending_sideways": "横盘震荡", "sideways": "横盘震荡", "bullish": "看多", "bearish": "看空",
    "hold": "持有", "buy": "买入", "sell": "卖出", "add": "加仓", "reduce": "减仓",
    "take_profit": "止盈", "stop_loss": "止损", "insufficient_data": "证据不足",
    "technical": "技术面", "capital_flow": "资金面", "fundamental": "基本面", "news_event": "消息面",
    "data_quality": "数据质量", "ROA": "总资产收益率", "TTM": "近十二个月",
    "YoY": "同比", "QoQ": "环比", "ETF": "交易型基金",
    "PCIe": "高速外设互连", "success": "已获取", "partial": "部分可用", "failed": "失败",
    "evaluable": "可评估", "ok": "正常", "DATA_QUALITY_LIMITED": "数据质量有限",
    "observe_or_exit": "观察或退出", "exit_warning": "退出警示", "theme_risk_off": "主题退潮",
    "vs": "与", "opposing_thesis": "反方观点", "primary_thesis": "主方观点",
    "judge_decision": "裁决", "llm_json_parse_failed": "未形成有效结果",
    "get_stock_business_context": "公司业务资料", "search_comprehensive_intel": "综合资讯检索",
    "fina_indicator": "财务指标", "forecast": "业绩预告",
    "get_market_indices": "市场指数", "get_capital_flow": "资金流向", "get_volume_analysis": "成交量分析",
    "get_tushare_stk_factor": "技术指标", "get_tushare_moneyflow_dc": "东方财富资金流",
    "trend_strength": "趋势强度", "overbought": "超买", "CCI": "顺势指标",
    "KDJ_J": "随机指标敏感线", "KDJ_K": "随机指标快线", "KDJ_D": "随机指标慢线",
    "bucket_counts": "各来源数量", "canonical_desk_shortlist": "研究组入围名单",
    "selection_mode": "筛选方式", "strategy": "策略", "null": "缺失",
    "ai_accelerator": "人工智能加速器", "GPU": "图形处理器",
    "get_tushare_forecast": "业绩预告", "get_tushare_financial_indicators": "财务指标",
}
_ACTIONS = {key: _TERMS[key] for key in (
    "reject", "hold", "buy", "sell", "add", "reduce", "take_profit", "stop_loss", "insufficient_data"
)}
_ACTIONS.update(wait="等待确认", monitor="继续观察", open="考虑开仓")
_PRICE = "<!-- deterministic-price-plan:start -->"
_DEBATE = "## 对抗式辩论裁决"


def _term(match):
    word = match[0]
    return _REASON_LABELS.get(word) or _TERMS.get(word) or _TERMS.get(word.lower()) or _TERMS.get(word.upper(), word)


def _translate(text):
    text = re.sub(r"tool:(\d+)(?::[A-Za-z_]+)?", r"证据\1", text)
    text = re.sub(r"(\d{4})H([12])(?![0-9A-Za-z])", lambda m: m[1] + ("年上半年" if m[2] == "1" else "年下半年"), text)
    text = re.sub(r"(?<![A-Za-z0-9])H([12])(?=预告|财报|营收|收入)", lambda m: "上半年" if m[1] == "1" else "下半年", text)
    text = re.sub(r"(?i)Wyckoff\s*=\s*markdown", "威科夫下跌阶段", text)
    text = text.replace("市场市场状态", "市场状态").replace("DC与THS资金", "东方财富与同花顺资金")
    text = text.replace("R:R", "盈亏比").replace("T-1主力", "上一交易日主力")
    text = text.replace("威科夫阶段为markdown", "威科夫下跌阶段").replace("/markdown", "/下跌阶段")
    text = re.sub(r"RSI_(\d+)", r"\1日相对强弱指标", text)
    text = re.sub(r"(KDJ_K[^/\n]{0,16}/ *)J(?= *\d)", r"\1敏感线", text)
    text = text.replace("formalization_reason_codes", "正式评分限制原因")
    text = text.replace("数据质量有限（DATA_QUALITY_LIMITED）", "数据质量有限")
    text = re.sub(r"(?<![a-zA-Z])Q([1-4])(?![a-zA-Z0-9])", r"第\1季度", text)
    text = re.sub(r"\bMA(\d+(?:/\d+)+)", lambda m: "、".join(
        period + "日均线" for period in m[1].split("/")), text)
    # Keep Markdown links, security symbols and numbers intact.
    text = re.sub(r"(?i)(?<![a-z])MA\s*(\d+)", r"\1日均线", text)
    text = re.sub(r"bias_(\d+)日均线", r"\1日均线乖离率", text)
    text = re.sub(r"(?i)(?<![a-z])N/A(?![a-z])", "暂无数据", text)
    text = re.sub(r"(?<![A-Za-z])A *股", "境内人民币普通股", text)
    text = re.sub(r"(?<![A-Za-z])K *线", "价格走势", text)
    text = re.sub(r"(\d+)w\b", r"\1周", text)
    text = re.sub(r"\bn=(\d+)", r"样本数为\1", text)
    text = re.sub(r"(?<![A-Za-z_])[A-Za-z][A-Za-z_]*", _term, text)
    text = re.sub(r"净流出\s*-(?=\d)", "净流出 ", text)
    return re.sub(r"(?<=[一-鿿]) +(?=[一-鿿])", "", text)


def _localize(text):
    parts = re.split(r"(https?://[^\s)]+|!\[[^\]]*\]\([^)]+\)|\]\([^)]+\))", text)
    return "".join(part if i % 2 else _translate(part) for i, part in enumerate(parts))


def _items(value):
    return [str(x).strip() for x in value if isinstance(x, str) and x.strip() not in ("", "-")] if isinstance(value, list) else []


_PATHS = (("improve", "走势修复"), ("range", "分歧延续"), ("weaken", "走势恶化"))


def _scenario_lines(paths, evidence_text):
    if not isinstance(paths, dict):
        return []
    # Allow quoted observations (including decimals), never a new trading instruction.
    numeric = r"(?<![\d.])\d+(?:\.\d+)?(?:[%％元])?(?![\d.])"
    observed = set(re.findall(numeric, evidence_text))
    lines = []
    for key, label in _PATHS:
        point = paths.get(key)
        if not isinstance(point, str) or not point.strip() or re.search(
            r"买入|开仓|加仓|卖出|目标价|止损|止盈|入场|下单|建仓|减仓|仓位|概率|胜率", point
        ):
            continue
        if any(n not in observed for n in re.findall(numeric, point) if re.search(r"[.%％元]", n)):
            continue
        lines.append(f"- **{label}**　{point.strip()}")
    return lines


def _review(debate, evidence_text=""):
    if not isinstance(debate, dict) or not debate.get("success") or debate.get("enabled") is False:
        return "", ""
    primary, opposing, judge = (debate.get(k) for k in ("primary_thesis", "opposing_thesis", "judge_decision"))
    if not all(isinstance(item, dict) for item in (primary, opposing, judge)):
        return "", ""
    action = _ACTIONS.get(str(judge.get("final_action")))
    if not action or not all(s.get("summary") for s in (primary, opposing)):
        return "", ""
    initial = _ACTIONS.get(str(primary.get("action")))
    decision = {"primary": "采纳主方意见", "opposing": "采纳反方意见",
                "no_trade": "暂不交易", "insufficient_data": "证据不足"}.get(str(judge.get("winner")), "综合判断")
    if initial:
        decision += f"，从“{initial}”调整为“{action}”" if initial != action else f"，维持“{action}”"
    lines = ["## 双方分歧与裁决", ""]
    seen = set()

    def add(label, point):
        if not point or point == "-":
            return
        # Avoid repeating invalid comparisons of overlapping fund-flow windows in older reviews.
        point = str(point).strip()
        point = re.sub(r"(?:^|[、，；])[^、，；。]*(?:吞掉|抹掉)[^、，；。]*\d+\s*日[^、，；。]*", "", point)
        point = point.strip("、，；。 ")
        if point and point not in seen:
            lines.append(f"- **{label}**　{point}。")
            seen.add(point)

    add("核心问题", judge.get("dispute"))
    add("主方", str(primary["summary"]).split("；")[0])
    add("反方", str(opposing["summary"]).split("；")[0])
    add("裁决", decision)
    add("依据", judge.get("decision_summary"))
    accepted = _items(judge.get("accepted_arguments")) or _items(judge.get("reason_points"))
    if not accepted and not judge.get("decision_summary"):
        add("理由", judge.get("reason"))
    for label, points in (("采纳依据", accepted), ("未采纳原因", _items(judge.get("rejected_arguments"))),
                          ("待验证", _items(judge.get("unresolved_conflicts"))),
                          ("复查条件", _items(judge.get("risk_controls"))),
                          ("主方判断失效", _items(primary.get("failure_conditions"))[:2])):
        for point in points:
            if label == "待验证" and re.search("吞掉|抹掉", point):
                continue
            add(label, point)
    scenarios = _scenario_lines(judge.get("scenarios"), evidence_text)
    if scenarios:
        lines.extend(["", "## 未来如何验证", "", "下列条件用于复查原判断，不能直接触发交易。", "", *scenarios])
    return action, "\n".join(lines)


def _price_section(plan):
    """Keep all executable constraints. Collapse repeated observation fields only."""
    if not plan:
        return ""
    plan = plan.replace("<!-- deterministic-price-plan:end -->", "")
    plan = re.sub(r"(?m)^(- 选中场景：.+)（`scenario-[a-f0-9]+`）$", r"\1", plan)
    plan = re.sub(r"^- (?:规则版本|计划编号)：.*$", "", plan, flags=re.M)
    sections = re.split(r"(?m)(?=^### )", plan)
    result = []
    observation = "当前状态：仅观察，不执行" in plan
    for section in sections:
        if observation:
            section = re.sub(r"(?m)^- (?:计划状态：仅观察|选中场景：`?无`?|账户净盈亏比：N/A|仓位上限：暂不可用)$", "", section)
            section = re.sub(r"(?m)^> 以下价格由确定性数学模型生成.*$", "", section)
        if observation and section.startswith("### 价格形成与四维评审"):
            # Retain any data gaps and failed reviews, omit the second evidence matrix.
            if "失败" not in section and "缺失" not in section and "不足" not in section:
                continue
        if section.startswith("### 观察场景"):
            if "场景已失效" in section:
                continue
            section = section.replace("入场区间：", "观察区间：")
            if observation:
                section = re.sub(r"(?m)^- (?:权限流转|四维影响|执行属性)：.*$", "", section)
                limits = re.search(r"^- 当前限制：(.+)", plan, re.M)
                if limits:
                    section = "\n".join(line for line in section.splitlines()
                                        if not (line.startswith("- 数学约束：") and line.split("：", 1)[1] in limits[1]))
        result.append(section.strip())
    if observation:
        result.insert(1, "> 观察区间不产生买入信号，触及后仍需重新评估。")
    return "\n\n".join(result)


def _evidence_body(body, reviewed):
    """Trim process output and dense indicator lists, never the action or risk sections."""
    if reviewed and "## 多维证据" in body:
        body = re.sub(r"(?m)^\*\*当前建议：[^\n]+\*\*$", "", body)
        intro, marker, rest = body.partition("## 多维证据")
        intro = re.sub(r"结论为\s*(?:WAIT|OPEN|REJECT|MONITOR)\s*[：:]", "主方原先建议：", intro, flags=re.I)
        body = intro + marker + rest
    sections = re.split(r"(?m)(?=^#{2,3} )", body)
    for index, section in enumerate(sections):
        heading = section.split("\n", 1)[0]
        if heading not in ("### 技术面", "### market_regime", "### 市场环境"):
            continue
        rows = section.splitlines()
        if sum(line.startswith("- ") for line in rows) < 4:
            continue
        # Optional indicator dumps and benchmark lists are redundant beside the trend analysis.
        indicators = r"MACD|DIF|DEA|RSI|布林|KDJ|SMC|BOS|CHoCH|上证|深证|创业板指|科创50|沪深300"
        kept = [line for line in rows if not line.startswith("- ") or len(re.findall(indicators, line)) < 3
                or re.search("失效条件|止损|数据缺失|禁止|背离|反转|确认|破位", line)]
        if sum(line.startswith("- ") for line in kept) >= 2:
            sections[index] = "\n".join(kept) + "\n"
    return "".join(sections)


def _check_evidence(text):
    """Do not present contradictory or under-sampled claims as decision inputs."""
    issues = []
    if re.search(r"(?:市盈率|PE)\s*(?:为负|[：: ]\s*-)", text) and re.search(
            r"(?:市盈率|PE)\s*[：: ]\s*[1-9]\d*", text):
        issues.append("市盈率同时出现正值和负值。盈利期间或计算口径未统一，暂不据此判断贵贱。")
        text = re.sub(r"(?:市盈率|PE)\s*(?:为负|[：: ]\s*-?[\d.]+)", "市盈率口径待核对", text)
    if re.search("未提供可展示的确定性评分|评分不可用", text):
        text, count = re.subn(r"(?:确定性评分|系统评分)(?:仅|为|：|\s)*\d+\s*/\s*\d+", "评分待核实", text)
        if count:
            issues.append("正文评分缺少正式评分记录，已撤下未经核实的分数。")
    rows = []
    for line in text.splitlines():
        sample = re.search(r"有效样本(?:量|数)?(?:仅|为|：|\s)*(\d+)", line)
        if sample and int(sample[1]) < 10 and re.search("概率|胜率|中位收益", line):
            issues.append(f"相似行情只有 {sample[1]} 个有效样本，暂不展示胜率、收益预测或参考价。")
            if line.startswith("- ") and not re.search("止损|失效|禁止|仓位", line):
                continue
            line = re.sub(r"(?:概率|胜率|中位收益)[为： ]*[-\d.]+%?", "统计依据不足", line)
        rows.append(line)
    text = "\n".join(rows)
    if issues:
        text += "\n\n### 数据核对\n\n" + "\n".join("- " + item for item in dict.fromkeys(issues))
    return text


def _company_section(debate, body):
    if not isinstance(debate, dict) or "公司与投资逻辑" in body:
        return ""
    if not debate.get("success") and debate.get("error") not in (
        "llm_json_parse_failed:opposing_thesis", "llm_json_parse_failed:judge_decision"
    ):
        return ""
    primary = debate.get("primary_thesis")
    case = primary.get("business_case") if isinstance(primary, dict) else None
    if not isinstance(case, dict) or not case.get("refs"):
        return ""
    items = [f"- **{label}**　{case[key]}" for key, label in (
        ("business", "经营基础"), ("driver", "预期与兑现"), ("test", "下一项验证")
    ) if case.get(key)]
    heading = "公司与投资逻辑" if debate.get("success") else "公司与投资逻辑（主方观点，未经完整复核）"
    return f"## {heading}\n\n" + "\n".join(items) if items else ""


def _single_stock_body(body):
    # The writer runs before the independent review. Never publish its simulated verdict.
    body = re.sub(r"(?ms)^```json[ \t]*\n(?=\s*\{).*?^```[ \t]*$", "", body)
    sections = re.split(r"(?m)(?=^## )", body)
    kept = []
    for part in sections:
        heading = part.partition("\n")[0]
        if heading.startswith("## ") and re.search(
            r"(?:Planning|分析计划)\s*摘要|反方审查.*(?:Judge|裁判|裁决)|(?:Judge|裁判)\s*裁决", heading, re.I
        ):
            continue
        part = re.sub(r"^## [一二三四五六七八九十]+、", "## ", part)
        kept.append(part.replace("Execute 证据摘要", "关键证据"))
    return "\n".join(kept)


def render_reader_report(content, debate=None, stock_name=None, language="zh"):
    """Run after scoring and risk checks, for all Chinese analysis intents."""
    if not content or language == "en" or "报告已隔离" in content or "分析结果已隔离" in content:
        return content
    original = content.partition(_PRICE)[0].partition(_DEBATE)[0]
    if not re.search(r"[\u4e00-\u9fff]", original):
        return content
    body, _, plan = content.partition(_PRICE)
    if plan and "当前状态：" not in plan and not (isinstance(debate, dict) and debate.get("enabled")):
        return content
    if not plan and "\n## 确定性价格计划" in body:
        body, _, rest = body.partition("\n## 确定性价格计划")
        plan = "## 确定性价格计划" + rest
    action, review = _review(debate, _single_stock_body(body.partition(_DEBATE)[0]))
    if review and _DEBATE in body:
        body = body.partition(_DEBATE)[0]
    if plan or (isinstance(debate, dict) and debate.get("intent") in ("entry_analysis", "position_review")):
        body = _single_stock_body(body)
    status = re.search(r"^- 当前状态：(.+)", plan, re.M)
    identity = re.search(r"^- 标的与基准日：(.+)", plan, re.M)
    header = []
    body = _evidence_body(body, review and status)
    company = _company_section(debate, body)
    if status or action:
        title = status[1] if status else action
        if title == "可按计划执行" or "条件满足，可按计划执行" in title:
            if action in ("等待确认", "继续观察", "本轮不参与", "证据不足"):
                title = f"{action} · 评审与执行条件不一致，需复核"
        if status and action == "本轮不参与" and "仅观察" in title:
            title = action + " · " + title
        name = str(stock_name or "").strip()
        header = ["## " + (name + " · " if name and name in content else "") + title]
        if identity:
            header.append(identity[1])
            plan = plan.replace(identity[0], "")
        if review:
            reason = re.search(r"^- \*\*依据\*\*　(.+)", review, re.M)
            if reason:
                header.append(reason[1].replace("数学计划仅观察无可执行入场", "没有通过风控的买点"))
                review = review.replace(reason[0] + "\n", "")
        body = re.sub(r"(?m)^## 最终结论[ \t]*$", "## 初步分析", body)
        body = body.replace("当前建议：", "初步建议：")
    if isinstance(debate, dict) and debate.get("enabled") and debate.get("success") is False:
        explanation = {
            "llm_json_parse_failed:opposing_thesis": "反方观点未完整生成，裁判未运行。",
            "llm_json_parse_failed:primary_thesis": "主方观点未完整生成。",
            "llm_json_parse_failed:judge_decision": "双方已提交观点，裁判未能生成有效裁决。",
        }.get(debate.get("error"), "本次独立评审未完成。")
        header.append("> **评审未完成**　" + explanation + "以下为初步研究，尚无正式裁决和情景验证。")
        body = body.replace("## 入场决策表格", "## 初步判断").replace("## 分层建仓计划", "## 复查情景（未经裁决）")
    if status and "仅观察" in status[1]:
        body = re.sub(r"(?m)^\|[^\n]*\|\s*OPEN\b[^\n]*$", "", body)
        if "## 未来如何验证" in review:
            review = review.replace("下列条件用于复查原判断，不能直接触发交易。", "下列条件仅供复查。原假设失效后须重新评估，不自动转为开仓。")
        review = review.replace("应转为条件开仓", "需重新评估入场条件")
    if plan:
        body = re.sub(r"(?m)^- (?:入场|退出|止损|仓位)：N/A\s*$", "", body)
        if status and "仅观察" in status[1]:
            if "观察场景" in plan and "失效" in body:
                plan = plan.replace("## 确定性价格计划", "## 确定性价格计划\n\n若原假设已失效，其他观察区间也不能沿用原判断，须重新分析。", 1)
            body = re.sub(r"(?m)^- 仓位：N/A（无现金/账户上下文；.*$", "- 账户资金未知，本轮不分配仓位。", body)
    body = re.sub(r"(?m)^- (?:条件|复查条件)：.*$", lambda m: m[0].replace("。；", "。\n- "), body)
    body = re.sub(r"(\d+\s*日主力累计[^。\n，]+)，[^。\n]*(?:吞掉|抹掉)[^。\n]*", r"\1", body)
    body = re.sub(r"(?m)^- 条件：(?=WAIT 条件)", "- ", body)
    body = body.replace("WAIT 条件：", "复查条件：")
    # Eliminate repeated process tables, keeping the actual evidence and the decision tables.
    body = re.sub(r"(?m)^#{1,4} (?:\d+[.、] *)?Planning 摘要[^\n]*\n(?:\s*\|[^\n]*\n)+", "", body)
    if review and "## 多维证据" in body and "## 交易计划" in body:
        before, _, after = body.partition("## 交易计划")
        parts = header + [company, before.strip(), review, _price_section(plan), "## 交易计划" + after if after else ""]
    else:
        parts = header + [company, review, body.strip(), _price_section(plan)]
    report = _localize(re.sub(r"\n{3,}", "\n\n", "\n\n".join(p for p in parts if p)).strip())
    return _check_evidence(report) if review or plan else report


def reader_quality(quality, debate, report):
    """Check the delivered text independently of model completion and draft quality."""
    if not isinstance(debate, dict) or debate.get("intent") not in ("entry_analysis", "position_review"):
        return quality
    if not debate.get("enabled") or not report or not re.search(r"[\u4e00-\u9fff]", report):
        return quality
    completed = bool(debate.get("success") and "## 双方分歧与裁决" in report and "**裁决**" in report)
    missing = []
    if "公司与投资逻辑" not in report:
        missing.append("经营逻辑")
    if not completed:
        missing.append("独立裁决")
    if not completed or "**核心问题**" not in report:
        missing.append("核心分歧")
    for _, label in _PATHS:
        if not completed or f"**{label}**" not in report:
            missing.append(label)
    return {**(quality or {}), "review_status": "failed" if not completed else "partial" if missing else "complete",
            "review_missing": missing}
