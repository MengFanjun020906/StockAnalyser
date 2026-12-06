import { useState } from 'react';
import BacktestPage from './BacktestPage';
import BacktestRunsPage from './BacktestRunsPage';
import { PageHeader, Tabs } from '../components/common';

type CenterTab = 'runs' | 'diagnostics';

const TABS: Array<{ key: CenterTab; label: string; description: string }> = [
  { key: 'runs', label: '组合实验', description: '资金账户、净值、订单与成交审计' },
  { key: 'diagnostics', label: '历史分析诊断', description: '保留原有固定窗口后验评估' },
];

export const BacktestCenterPage = () => {
  const [tab, setTab] = useState<CenterTab>('runs');
  const current = TABS.find((item) => item.key === tab) ?? TABS[0];
  return (
    <div className="ds-page space-y-5">
      <PageHeader title="回测中心" description={current.description} />
      <Tabs
        ariaLabel="回测视图"
        items={TABS.map((item) => ({ value: item.key, label: item.label }))}
        value={tab}
        onChange={setTab}
      />
      {tab === 'runs' ? <BacktestRunsPage /> : <BacktestPage />}
    </div>
  );
};

export default BacktestCenterPage;
