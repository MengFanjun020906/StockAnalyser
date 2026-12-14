import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { SidebarNav } from '../SidebarNav';

const mockLogout = vi.fn().mockResolvedValue(undefined);

vi.mock('../../../contexts/AuthContext', () => ({
  useAuth: () => ({
    authEnabled: true,
    logout: mockLogout,
  }),
}));

describe('SidebarNav', () => {
  it('does not render removed home, chat, or Jev entries', () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <SidebarNav />
      </MemoryRouter>,
    );

    expect(screen.queryByRole('link', { name: '首页' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: '问股' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Jev' })).not.toBeInTheDocument();
  });

  it('groups navigation into research, trading and system sections', () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <SidebarNav />
      </MemoryRouter>,
    );

    for (const label of ['研究', '交易', '系统']) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
  });

  it('links the research workspace to the existing trace route', () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <SidebarNav />
      </MemoryRouter>,
    );

    expect(screen.getByRole('link', { name: '研究工作台' })).toHaveAttribute('href', '/agent-trace');
  });

  it('renders the verdict review navigation item in the research group', () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <SidebarNav />
      </MemoryRouter>,
    );

    expect(screen.getByRole('link', { name: '后验复盘' })).toHaveAttribute('href', '/agent-verdict-reviews');
  });

  it('renders the Kronos K-line navigation item', () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <SidebarNav />
      </MemoryRouter>,
    );

    expect(screen.getByRole('link', { name: 'K 线预测' })).toHaveAttribute('href', '/kronos');
  });

  it('links the signal navigation item to the preview page', () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <SidebarNav />
      </MemoryRouter>,
    );

    expect(screen.getByRole('link', { name: '信号预览' })).toHaveAttribute('href', '/signal-preview');
    expect(screen.queryByRole('link', { name: '复盘' })).not.toBeInTheDocument();
  });

  it('exposes both entry backtests and the candidate pool', () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <SidebarNav />
      </MemoryRouter>,
    );

    expect(screen.getByRole('link', { name: '入场回测' })).toHaveAttribute(
      'href',
      '/agent-entry-execution-backtests',
    );
    expect(screen.getByRole('link', { name: '候选池' })).toHaveAttribute('href', '/candidate-pool');
  });

  it('opens the logout confirmation and confirms logout', async () => {
    render(
      <MemoryRouter initialEntries={['/agent-trace']}>
        <SidebarNav />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('button', { name: '退出登录' }));

    expect(await screen.findByRole('heading', { name: '退出登录' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '确认退出' }));
    expect(mockLogout).toHaveBeenCalled();
  });
});
