"""Match requested statement items by issuer, period and field before comparing amounts."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation


TOOL = "get_tushare_financial_statements"
# Statement amounts exposed by the existing read-only finance tool, in yuan.
_FIELDS = (
    ("cashflow", "n_cashflow_act", "经营活动现金流量净额", r"经营(?:活动)?(?:产生的)?净?现金流(?!入|出)"),
    ("cashflow", "n_cashflow_inv_act", "投资活动现金流量净额", r"投资活动(?:产生的)?现金流(?!入|出)"),
    ("cashflow", "n_cash_flows_fnc_act", "筹资活动现金流量净额", r"筹资活动(?:产生的)?现金流(?!入|出)"),
    ("balancesheet", "total_assets", "总资产", r"总资产(?!收益率|周转率)|资产总额"),
    ("balancesheet", "total_liab", "总负债", r"总负债|负债总额"),
    ("balancesheet", "money_cap", "货币资金", r"货币资金"),
    ("balancesheet", "inventories", "存货", r"存货(?:余额|金额)"),
    ("income", "revenue", "营业收入", r"营业收入(?!增长率)|营收(?!增长率)"),
    ("income", "operate_profit", "营业利润", r"营业利润(?!率)"),
    ("income", "total_profit", "利润总额", r"利润总额"),
)


def statement_request(question, as_of):
    """Only bind unambiguous periods. Do not turn segment, forecast or hypothetical data into actuals."""
    if re.search("分产品|分地区|分行业|主营构成|预告|快报|假设|假如|如果|同比|环比|预测|母公司", question):
        return None
    years = set(re.findall(r"(20\d{2})\s*年", question))
    if "去年" in question:
        years.add(str(int(as_of[:4]) - 1))
    if len(years) != 1:
        return None
    periods = {end for pattern, end in (("一季报|第一季度|一季度", "0331"), ("半年报|中报|上半年", "0630"),
                                        ("三季报|前三季度", "0930"), ("(?<!半)年报|年度", "1231"))
               if re.search(pattern, question)}
    if len(periods) > 1 or re.search("单季|二季度|(?<!前)三季度|四季度|下半年|[0-9]月", question):
        return None
    fields = [dict(block=block, key=key, label=label) for block, key, label, pattern in _FIELDS
              if re.search(pattern, question)]
    if fields:
        return dict(period=years.pop() + next(iter(periods), "1231"), fields=fields)


def _date(value):
    stamp = str(value or "").replace("-", "")
    if not re.fullmatch(r"\d{8}", stamp):
        return ""
    try:
        date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:]))
    except ValueError:
        return ""
    return stamp


def statement_values(spec, calls, required):
    """A repeated identical row is harmless. Conflicting amounts require clarification."""
    request = spec["statement"]
    period = request["period"]
    cutoff = spec["as_of"].replace("-", "")
    values = {code: {} for code in sorted(required)}
    for call in calls:
        if call.get("tool") != TOOL or not call.get("success"):
            continue
        blocks = (call.get("result_json") or {}).get("blocks") or {}
        for field in request["fields"]:
            key = field["key"]
            for row in blocks.get(field["block"], []):
                code = str(row.get("ts_code", "")).split(".")[0]
                if code not in required or _date(row.get("end_date")) != period:
                    continue
                stamp = _date(row.get("f_ann_date") or row.get("ann_date"))
                if not period <= stamp <= cutoff:
                    continue
                try:
                    amount = Decimal(str(row.get(key)))
                except InvalidOperation:
                    continue
                if amount.is_finite():
                    values[code].setdefault(key, set()).add(amount)
    return {code: {k: next(iter(v)) for k, v in amounts.items()} for code, amounts in values.items()
            if all(len(amounts.get(field["key"], ())) == 1 for field in request["fields"])}


def statement_table(spec, calls, question):
    """Render only aligned, conflict-free items if the prose review fails."""
    if not spec.get("statement"):
        return ""
    codes = list(dict.fromkeys(re.findall(r"(?<!\d)[03648]\d{5}(?!\d)", question)))
    if not codes and spec.get("issuer"):
        codes = [spec["issuer"].split(".")[0]]
    values = statement_values(spec, calls, codes)
    if not codes or len(values) != len(codes):
        return ""
    request = spec["statement"]
    stamp = request["period"]
    title = f"### 财报核对 · 报告期截至 {stamp[:4]}-{stamp[4:6]}-{stamp[6:]}（亿元）"
    diff = [f"{codes[0]} − {codes[1]}"] if len(codes) == 2 else []
    headers = ["项目", *codes, *diff]
    lines = [title, "", "| " + " | ".join(headers) + " |", "|---|" + "---:|" * (len(headers) - 1)]
    for field in request["fields"]:
        amounts = [values[code][field["key"]] for code in codes]
        if diff:
            amounts.append(amounts[0] - amounts[1])
        formatted = [format(n / Decimal("100000000"), ".10f" if 0 < abs(n) < 10000 else ".4f")
                     for n in amounts]
        lines.append("| " + " | ".join([field["label"], *formatted]) + " |")
    return "\n".join(lines + ["", "来源为本轮财务报表查询。金额以元为基础计算后换算为亿元，报表范围以原始披露为准。"])
