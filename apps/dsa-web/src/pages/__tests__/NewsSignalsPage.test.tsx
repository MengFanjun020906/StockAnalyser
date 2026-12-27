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
