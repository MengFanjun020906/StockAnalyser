import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { Shell } from '../Shell';

const mockLogout = vi.fn().mockResolvedValue(undefined);

vi.mock('../../../contexts/AuthContext', () => ({
  useAuth: () => ({
    authEnabled: true,
    logout: mockLogout,
  }),
}));

describe('Shell', () => {
  it('renders navigation and page content', () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <Shell>
          <div>page content</div>
        </Shell>
      </MemoryRouter>
    );

    expect(screen.getByRole('link', { name: '研究工作台' })).toBeInTheDocument();
    expect(document.title).toBe('研究工作台 · StockAnalyser');
    expect(screen.getByText('page content')).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: '主导航' })).toBeInTheDocument();
  });

  it('exposes the grouped navigation sections', () => {
    render(
      <MemoryRouter initialEntries={['/portfolio']}>
        <Shell>
          <div>page content</div>
        </Shell>
      </MemoryRouter>
    );

    for (const label of ['研究', '交易', '系统']) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
  });

  it('shows a confirmation dialog before logout', async () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <Shell>
          <div>page content</div>
        </Shell>
      </MemoryRouter>
    );

    fireEvent.click(screen.getAllByRole('button', { name: '退出登录' })[0]);

    expect(await screen.findByRole('heading', { name: '退出登录' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '确认退出' }));
    expect(mockLogout).toHaveBeenCalled();
  });
});
