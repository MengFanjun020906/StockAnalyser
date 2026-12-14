import type React from 'react';
import {
  Activity,
  BarChart3,
  BriefcaseBusiness,
  ChartCandlestick,
  Crosshair,
  LayoutGrid,
  Newspaper,
  NotebookPen,
  Route,
  Settings2,
  SlidersHorizontal,
  Wallet,
} from 'lucide-react';

export type NavItem = {
  key: string;
  label: string;
  to: string;
  icon: React.ComponentType<{ className?: string }>;
};

export type NavGroup = {
  key: string;
  label: string;
  items: NavItem[];
};

export const NAV_GROUPS: NavGroup[] = [
  {
    key: 'research',
    label: '研究',
    items: [
      { key: 'agent-trace', label: '研究工作台', to: '/agent-trace', icon: Route },
      { key: 'news-signals', label: '消息信号', to: '/news-signals', icon: Newspaper },
      { key: 'signal-preview', label: '信号预览', to: '/signal-preview', icon: Activity },
      { key: 'candidate-pool', label: '候选池', to: '/candidate-pool', icon: LayoutGrid },
      { key: 'agent-verdict-reviews', label: '后验复盘', to: '/agent-verdict-reviews', icon: NotebookPen },
    ],
  },
  {
    key: 'trading',
    label: '交易',
    items: [
      { key: 'portfolio', label: '组合持仓', to: '/portfolio', icon: BriefcaseBusiness },
      { key: 'paper-trading', label: '模拟盘', to: '/paper-trading', icon: Wallet },
      { key: 'backtest', label: '回测中心', to: '/backtest', icon: BarChart3 },
      { key: 'entry-backtests', label: '入场回测', to: '/agent-entry-execution-backtests', icon: Crosshair },
      { key: 'kronos', label: 'K 线预测', to: '/kronos', icon: ChartCandlestick },
    ],
  },
  {
    key: 'system',
    label: '系统',
    items: [
      { key: 'seed-pool-quality', label: '种子池质量', to: '/seed-pool-quality', icon: SlidersHorizontal },
      { key: 'settings', label: '设置', to: '/settings', icon: Settings2 },
    ],
  },
];
