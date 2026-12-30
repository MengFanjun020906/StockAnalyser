import pytest

from src.services.news_story_evidence import card_step, reported_step


@pytest.mark.parametrize("title, topic, stage", [
    ("甲公司签订设备采购合同", "订单履约", "合同与订单"),
    ("甲公司拟发布多款新产品", "产品落地", "计划或预期"),
    ("甲公司签订大功率芯片采购订单", "订单履约", "合同与订单"),
    ("甲公司完成交付", "订单履约", "交付验收"),
    ("甲公司拟投建新工厂", "产能建设", "计划或预期"),
    ("甲公司新工厂正式投产", "产能建设", "投产"),
    ("甲公司产品价格上调", "价格与供需", "调价与报价"),
    ("甲公司披露实际成交价", "价格与供需", "成交价格"),
    ("补贴政策公开征求意见", "政策执行", "征求意见"),
    ("甲公司收到政府补助", "政策执行", "资金落实"),
    ("甲公司预计净利润增长", "业绩披露", "计划或预期"),
    ("甲公司公布季度报告", "业绩披露", "财务数据"),
    ("甲公司产品通过客户认证", "产品落地", "客户验证"),
    ("甲公司芯片将受出口管制影响", "供应链", "供应限制"),
    ("央行开展逆回购操作", "资金面", "公开市场操作"),
    ("甲公司首次回购公司股份", "股份回购", "回购进展"),
    ("甲公司控股股东拟增持", "股东持股", "计划或预期"),
    ("甲公司终止重大资产重组", "并购重组", "变更或中止"),
    ("甲公司存在终止上市风险", "上市状态", "风险提示"),
    ("甲公司澄清尚未获得订单", "订单履约", "澄清或尚未确认"),
])
def test_stage_requires_source_text(title, topic, stage):
    result = reported_step(title, title)
    assert (result["topic"], result["label"]) == (topic, stage)
    assert result["question"]
    assert ("hypothesis" in result) == (stage not in {"澄清或尚未确认", "变更或中止"})
    assert reported_step(title, "不相关的原始消息") is None


def test_no_synthetic_topic_or_unrelated_summary():
    assert not card_step({"summary_short": "【甲公司完成交付】", "raw_episodes": [
        {"source": "news_theme_daily", "content": "甲公司完成交付", "summary": "关键词"}]})
    assert not reported_step("周末要闻", "周末要闻")


def test_mixed_cluster_does_not_use_newer_unrelated_article():
    from src.services.news_story_evidence import reader_sources

    first = {"content": "甲公司拟回购股份", "published_at": "2026-12-03"}
    second = {"content": "乙公司首次回购股份", "published_at": "2026-12-04"}
    card = {"summary_short": "【甲公司拟回购股份】", "raw_episodes": [second, first]}
    assert reader_sources(card) == [first]
    assert card_step(card)["label"] == "计划或预期"
    card["summary_short"] = "【丙公司回购股份】"
    assert reader_sources(card) == []
    assert card_step(card) is None


def test_ratings_and_denials_are_not_execution():
    assert reported_step("券商给予增持评级", "券商给予增持评级") is None
    title = "甲公司未取得相关业务量产订单"
    assert reported_step(title, title)["label"] == "澄清或尚未确认"
