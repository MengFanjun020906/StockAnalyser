"""Source-backed evidence for reported milestones. Never advance a story by elapsed time."""

from __future__ import annotations

import re

_HYPOTHESES = {
  '股份回购': '回购计划 → 实际买入 → 注销或用于激励 → 股本变化',
  '订单履约': '中标或签约 → 排产交付 → 验收 → 收入和回款',
  '产能建设': '投资审批 → 开工建设 → 试产 → 产能利用率和单位成本',
  '价格与供需': '报价变动 → 实际成交价 → 上下游毛利',
  '产品落地': '技术进展 → 客户认证 → 批量供货 → 销售收入',
  '供应链': '供应约束 → 寻找替代 → 供应商认证 → 新订单',
  '资金面': '资金供给 → 市场利率 → 企业融资成本',
  '政策执行': '政策草案 → 正式细则 → 执行范围和资金落实',
  '业绩披露': '业绩预告 → 正式财报 → 扣非利润和经营现金流验证',
  '股东持股': '持股变动计划 → 实际交易 → 持股比例变化',
  '并购重组': '交易方案 → 审批 → 交割 → 整合和业绩兑现',
  '上市状态': '风险提示或主动申请 → 交易所决定 → 交易安排',
}

# Each milestone needs its own literal source match. Questions are not reported facts.
_TOPICS = (
    ("资金面", (
        ("公开市场操作", r"逆回购|中期借贷便利|净投放|净回笼", "扣除同期到期量后，资金是净投放还是净回笼？"),
        ("利率与准备金", r"降准|降息|贷款市场报价利率", "银行间利率和企业实际贷款利率是否跟随变化？"),
    )),
    ("股份回购", (
        ("股份注销", r"已注销.{0,8}回购|回购.{0,12}注销完成", "注销后股本实际减少了多少？"),
        ("回购进展", r"首次回购|累计回购|已回购|回购实施完毕", "已买入多少？股份将用于注销还是激励？"),
        ("回购安排", r"(?<!逆)回购.{0,12}(?:股份|股票|A股|公司股|亿元|万元)|股份回购", "是否披露了首次实际买入的金额和日期？"),
    )),
    ("订单履约", (
        ("回款", r"收到.{0,10}(?:合同款|货款|回款)|完成回款", "累计到账金额占合同额多少？"),
        ("交付验收", r"完成交付|已交付|通过验收|首批交付|交付完成", "客户确认验收了吗？对应货款是否到账？"),
        ("合同与订单", r"签[订署].{0,30}(?:合同|订单)|获得订单|收到订单|新增订单|供货合同|采购合同", "排产交付时间、验收条件和付款节点是否明确？"),
        ("招投标", r"中标|入围|预中标", "是否已签正式合同？最终金额和履约条件是什么？"),
    )),
    ("产能建设", (
        ("投产", r"正式投产|建成投产|试生产|试投产|达产", "实际产量、产能利用率和订单覆盖率是多少？"),
        ("施工", r"开工建设|项目开工|开工仪式", "设备何时进场？试生产时间是否变化？"),
        ("投资建设", r"扩产|投建|投资建设|新建.{0,12}生产线", "审批和资金是否落实？是否已开工？"),
    )),
    ("价格与供需", (
        ("成交价格", r"成交均价|实际成交价|结算价格", "销量和单位成本如何变化？毛利率是否改善？"),
        ("调价与报价", r"涨价|提价|降价|调价|价格上调|价格下调|上调.{0,8}售价|下调.{0,8}售价", "新报价何时执行？客户实际成交价是否跟随？"),
    )),
    ("政策执行", (
        ("征求意见", r"征求意见|政策草案", "正式文件保留了哪些条款？何时生效？"),
        ("资金落实", r"拨付.{0,10}(?:资金|补贴)|收到.{0,10}政府补助", "哪些主体实际收到资金？如何计入财报？"),
        ("政策文件", r"印发.{0,20}(?:方案|通知|办法)|正式施行|补贴政策|实施细则", "适用对象、执行时间和资金来源明确了吗？"),
    )),
    ("业绩披露", (
        ("预告与快报", r"业绩预告|业绩快报|预盈|预亏|预计.{0,12}净利润", "正式财报与预告是否一致？扣非净利润变化多少？"),
        ("财务数据", r"净利润|经营现金流|季度报告|年度报告", "利润变化来自主营业务还是一次性损益？现金流同步吗？"),
    )),
    ("产品落地", (
        ("产品发布", r"发布.{0,12}新品|发布.{0,12}新产品|新品发布", "实际发布了哪些产品？是否已有客户订单和出货记录？"),
        ("出货情况", r"出货量|新产品.{0,8}放量", "实际出货规模与预期是否一致？"),
        ("量产供货", r"批量供货|批量生产|量产", "出货规模、良率和客户验收是否有数据支持？"),
        ("客户验证", r"客户认证|客户验证|客户定点|送样", "是否拿到正式采购订单？何时批量供货？"),
        ("技术进展", r"技术突破|取得专利|研发成功|样机", "是否有独立测试结果或客户认证？"),
    )),
    ("供应链", (
        ("供应限制", r"断供|出口管制|出口限制|进口禁令|供应受限", "具体限制哪些产品？现有库存能支撑多久？"),
        ("替代供应", r"国产替代|进口替代|第二供应商", "替代方案是否通过客户认证并签订供货合同？"),
    )),
    ("股东持股", (
        ("增持", r"增持", "实际增持了多少股？占原计划多少？"),
        ("减持", r"减持", "已减持多少股？剩余计划和期限如何？"),
    )),
    ("并购重组", (
        ("交割", r"完成过户|完成交割", "何时并表？后续整合成本和业绩承诺如何？"),
        ("交易进展", r"重大资产重组|收购.{0,15}股权|要约收购|拟收购|计划收购", "股东和监管审批是否完成？交割条件是否满足？"),
    )),
    ("上市状态", (
        ("风险提示", r"退市风险|终止上市风险|可能.{0,28}(?:退市|终止上市)", "触发条件是否持续满足？交易所有没有作出正式决定？"),
        ("上市进度", r"终止上市|退市申请|退市决定", "是申请、受理还是正式决定？最后交易日何时确定？"),
    )),
)


def source_text(raw: dict) -> str:
    if raw.get("source") == "news_theme_daily":
        return raw.get("summary") or ""
    title = raw.get("title") if raw.get("source") == "cls_telegraph" else ""
    return f"{title or ''} {raw.get('content') or raw.get('summary') or ''}"


def headline_of(summary: str) -> str:
    match = re.match(r"【([^】]+)】", summary or "")
    title = match.group(1) if match else (summary or "").split("。")[0]
    return re.sub(r"^财联社\d+月\d+日电[，,、 ]*", "", title).strip()


def reader_sources(card: dict) -> list[dict]:
    """Old event clusters may contain a newer bulletin about a different issuer."""
    sources = card.get("raw_episodes") or []
    if len(sources) <= 1:
        return sources
    title = headline_of(card.get("summary_short"))
    return [r for r in sources if title and title in source_text(r)]


def card_step(card: dict) -> dict | None:
    raw = max(reader_sources(card) or [{}], key=lambda r: r.get("published_at") or "")
    return reported_step(headline_of(card.get("summary_short")), source_text(raw))


def reported_step(headline: str, original: str) -> dict | None:
    """Only label wording present in the source. Preserve conditionals and denials."""
    headline = (headline or "").strip()
    if not headline or headline not in original:
        return None
    if re.search(r"要闻|大事提醒|一周综述|新闻汇总|投资日历|早间速递", headline):
        return None
    for topic, milestones in _TOPICS:
        if topic == "股东持股" and re.search(r"评级|研报|给予|维持.{0,8}增持", headline):
            continue
        for label, pattern, question in milestones:
            if not re.search(pattern, headline):
                continue
            if re.search(r"澄清|不实|否认|未取得|未实现|未达成|未进行|不涉及|尚未|未获|不存在|未签|并未|未能|没有|未收到|未通过", headline):
                label = "澄清或尚未确认"
                question = "原有说法哪些被否认？有无更新的公告或合同依据？"
            elif re.search(r"取消|终止(?!上市)|暂停|延期|推迟|撤回|中止|未达", headline):
                label = "变更或中止"
                question = "原计划哪些部分仍然有效？是否披露了新的时间表？"
            elif label != "风险提示" and re.search(r"拟|有望|将于|预计|预期|将逐步|或将|可能|传闻|据悉|消息人士|计划(?!完成|实施完毕)", headline):
                label = "计划或预期"
                if topic == "订单履约":
                    question = "是否正式签约？合同约定的金额、交货和付款时间是什么？"
                elif topic == "产能建设":
                    question = "项目是否已获批并实际开工？预计投产日期有无变化？"
                elif topic == "资金面":
                    question = "实际操作规模和到期量分别是多少？"
                elif topic not in {"股份回购", "业绩披露", "上市状态", "并购重组"}:
                    question = "是否有正式执行公告？实际时间和规模与原计划相符吗？"
            step = {"topic": topic, "label": label, "question": question}
            if label not in {"澄清或尚未确认", "变更或中止"}:
                step["hypothesis"] = _HYPOTHESES[topic]
            return step
    return None
