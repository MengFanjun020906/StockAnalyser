import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import NewsSignalsPage from '../NewsSignalsPage';

const mocks = vi.hoisted(() => ({
  list: vi.fn(), get: vi.fn(), feedback: vi.fn(), graph: vi.fn(), metrics: vi.fn(),
}));
vi.mock('../../api/newsSignals', () => ({ newsSignalsApi: mocks }));

const row = { cardId: 'one', summaryShort: '【甲公司公告】摘要', publishedAt: '2026-12-23T02:05:00Z', signalScore: 91 };
const second = { cardId: 'two', summaryShort: '【央行开展逆回购】维护流动性合理充裕。' };
const detail = {
  ...row,
  rawEpisodes: [{ source: 'cls_telegraph', content: '【甲公司公告】甲公司签署采购合同，交付时间尚未确定。',
    stocks: [{ name: '甲公司', code: '600001' }, { name: '乙公司', code: '600002' }],
    url: 'https://example.org/news' }],
  transmissionPaths: [{ conclusion: '对实时快讯形成中强催化。', eventScore: 72.5 }],
  extractedEvents: [{ verificationStatus: 'source_verified' }],
  companyImpacts: [{ name: '乙公司', direction: 'benefit' }],
};

describe('消息时间线', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    mocks.list.mockResolvedValue({ items: [row, second] });
    mocks.get.mockImplementation(async id => id === 'one' ? detail : second);
  });

  it('只按需读取原文，移除推测、重复标题和技术评分', async () => {
    render(<NewsSignalsPage />);
    const button = await screen.findByRole('button', { name: /甲公司公告/ });
    expect(button).toHaveTextContent('10:05');
    expect(mocks.get).not.toHaveBeenCalled();
    fireEvent.click(button);
    expect(await screen.findByText('甲公司签署采购合同，交付时间尚未确定。')).toBeInTheDocument();
    expect(screen.getByText('600001')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: '财联社电报' })).toHaveAttribute('href', 'https://example.org/news');
    expect(screen.queryByText(/乙公司|600002|分数|91|中强催化|source_verified|信号分|数据维护|传导路径/)).toBeNull();
    expect(mocks.graph).not.toHaveBeenCalled();
    expect(mocks.metrics).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /央行开展/ }));
    expect(await screen.findByText('维护流动性合理充裕。')).toBeInTheDocument();
    expect(screen.queryByText('文中提及')).toBeNull();
    expect(mocks.list).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: /央行开展/ }));
    expect(screen.queryByText('维护流动性合理充裕。')).toBeNull();
  });

  it('按原文和来源区分关联，不把规则分当作概率', async () => {
    mocks.get.mockResolvedValue({ ...detail,
      rawEpisodes: [{ source: 'cls_telegraph', content: '益方生物与甲公司签订合作协议，首付款为600002元。',
        stocks: [{ name: '益方生物-U', code: '688382.SH' }, { name: '乙公司', code: '600002' }] }],
      companyImpacts: [
        { name: '益方生物-U', symbol: '688382', mappingStatus: 'mapped' },
        { name: '甲公司', symbol: '600001', mappingStatus: 'mapped', confidence: 0.9 },
        { name: '乙公司', symbol: '600002', mappingStatus: 'mapped' },
      ],
    });
    render(<NewsSignalsPage />);
    fireEvent.click(await screen.findByText('甲公司公告'));
    const section = await screen.findByRole('region', { name: '关联依据' });
    expect(section).toHaveTextContent(/关联置信度 · 高.*益方生物-U.*关联置信度 · 中.*甲公司/);
    expect(section).not.toHaveTextContent(/乙公司|90%|0.9/);
    expect(screen.getAllByText('688382')).toHaveLength(1);
  });

  it('主题不推导个股，摘要不冒充原文', async () => {
    mocks.get.mockResolvedValue({ ...detail, primaryIndustries: ['光伏', '实时快讯', '煤炭'],
      rawEpisodes: [{ source: 'news_theme_daily', summary: '光伏行业协会召开会议', content: '关键词：甲公司', stocks: [{ name: '甲公司', code: '600001' }] }] });
    render(<NewsSignalsPage />);
    fireEvent.click(await screen.findByText('甲公司公告'));
    expect(await screen.findByText('涉及主题 · 光伏')).toBeInTheDocument();
    expect(screen.getByText(/个股关联待确认/)).toBeInTheDocument();
    expect(screen.queryByText('600001')).toBeNull();
  });

  it('按时间串联前后消息，可读关联原文、返回，并分开显示待验证的传导路径', async () => {
    const first = { ...detail,
      rawEpisodes: [{ content: '甲公司收到订单', publishedAt: '2026-12-23T09:30:00' }],
      reportedStep: { topic: '订单履约', label: '合同与订单', question: '是否验收？', hypothesis: '中标或签约 → 排产交付 → 验收 → 收入和回款' },
      storyContext: [
        { cardId: 'later', headline: '甲公司完成交付', relatedTopic: '订单履约', stage: '交付验收', publishedAt: '2026-12-24T11:00:00', kind: 'company', shared: ['甲公司'] },
        { cardId: 'prior', headline: '甲公司入围订单', publishedAt: '2026-12-22T11:00:00', kind: 'company', shared: ['甲公司', '订单'] },
        { cardId: 'other', headline: '甲公司股东变更', publishedAt: '2026-12-21T11:00:00', kind: 'company', shared: ['甲公司'] },
      ] };
    mocks.get.mockImplementation(async id => id === 'one' ? first : { cardId: id, rawEpisodes: [{ content: '中标候选名单公布' }] });
    render(<NewsSignalsPage />);
    fireEvent.click(await screen.findByText('甲公司公告'));
    const section = await screen.findByRole('region', { name: '消息脉络' });
    expect(section).toHaveTextContent(/甲公司入围.*当前消息.*交付验收.*甲公司完成交付/);
    fireEvent.click(screen.getByText(/可能的传导路径/));
    expect(screen.getByText(/排产交付/)).toBeVisible();
    expect(screen.getByText(/是否验收/)).toBeVisible();
    expect(screen.getByText('甲公司股东变更')).not.toBeVisible();
    fireEvent.click(screen.getByText('甲公司入围订单'));
    expect(await screen.findByText('中标候选名单公布')).toBeInTheDocument();
    fireEvent.click(screen.getByText(/返回上一条/));
    expect(await screen.findByText('甲公司收到订单')).toBeInTheDocument();
    expect(mocks.list).toHaveBeenCalledTimes(1);
  });

  it('澄清消息不继续推演，提示重新核对', async () => {
    mocks.get.mockResolvedValue({ ...detail,
      reportedStep: { topic: '订单履约', label: '澄清或尚未确认', question: '合同是否存在？' } });
    render(<NewsSignalsPage />);
    fireEvent.click(await screen.findByText('甲公司公告'));
    fireEvent.click(await screen.findByText(/原有判断需复核/));
    expect(screen.getByText(/合同是否存在/)).toBeVisible();
    expect(screen.queryByText(/排产交付/)).toBeNull();
  });

  it('翻页去重，切换分类从头读取', async () => {
    mocks.list.mockResolvedValueOnce({ items: [row], hasMore: true });
    render(<NewsSignalsPage />);
    fireEvent.click(await screen.findByRole('button', { name: '查看更早的消息' }));
    await screen.findByText('央行开展逆回购');
    expect(screen.getAllByText('甲公司公告')).toHaveLength(1);
    expect(mocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 80, timeline: true }));
    fireEvent.click(screen.getByRole('button', { name: '宏观' }));
    await waitFor(() => expect(mocks.list).toHaveBeenLastCalledWith(expect.objectContaining({ signalLayer: 'macro', offset: 0 })));
  });

  it('忽略不安全链接，反馈不重新拉取列表', async () => {
    mocks.get.mockResolvedValue({ ...detail, rawEpisodes: [{ url: 'javascript:alert(1)' }] });
    render(<NewsSignalsPage />);
    fireEvent.click(await screen.findByText('甲公司公告'));
    fireEvent.click(await screen.findByText('有用'));
    expect(await screen.findByText('已反馈 · 有用')).toBeInTheDocument();
    expect(screen.queryByRole('link')).toBeNull();
    expect(mocks.feedback).toHaveBeenCalledWith('one', 'useful');
    expect(mocks.list).toHaveBeenCalledTimes(1);
  });

  it('详情失败可重试，不清空列表', async () => {
    mocks.get.mockRejectedValueOnce(new Error('not available'));
    render(<NewsSignalsPage />);
    fireEvent.click(await screen.findByText('甲公司公告'));
    fireEvent.click(await screen.findByRole('button', { name: '重试' }));
    await screen.findByText('600001');
    expect(mocks.list).toHaveBeenCalledTimes(1);
  });
});
