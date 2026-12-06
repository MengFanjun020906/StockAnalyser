import type React from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Pie, PieChart, ResponsiveContainer, Tooltip, Legend, Cell } from 'recharts';
import { portfolioApi } from '../api/portfolio';
import type { ParsedApiError } from '../api/error';
import { getParsedApiError } from '../api/error';
import { Plus, RefreshCw, Trash2, Upload } from 'lucide-react';
import {
  ApiErrorAlert,
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Field,
  FIELD_INPUT_CLASS,
  FIELD_SELECT_CLASS,
  InlineAlert,
  KeyValueList,
  PageHeader,
  Pagination,
  StatCard,
  Tabs,
} from '../components/common';
import type { TabItem } from '../components/common';
import { cn } from '../utils/cn';
import { toDateInputValue } from '../utils/format';
import type {
  PortfolioAccountItem,
  PortfolioBaselinePositionInput,
  PortfolioBaselineResetResponse,
  PortfolioCashDirection,
  PortfolioCashLedgerListItem,
  PortfolioCorporateActionListItem,
  PortfolioCorporateActionType,
  PortfolioCostMethod,
  PortfolioFxRefreshResponse,
  PortfolioImportBrokerItem,
  PortfolioImportCommitResponse,
  PortfolioImportParseResponse,
  PortfolioPositionItem,
  PortfolioRiskResponse,
  PortfolioSide,
  PortfolioSnapshotResponse,
  PortfolioTradeListItem,
} from '../types/portfolio';

const PIE_COLORS = ['#D4785B', '#7D8F69', '#C9A45C', '#8A7FA8', '#5F8FA6', '#B8695F'];
const DEFAULT_PAGE_SIZE = 20;
const FALLBACK_BROKERS: PortfolioImportBrokerItem[] = [
  { broker: 'huatai', aliases: [], displayName: '华泰' },
  { broker: 'citic', aliases: ['zhongxin'], displayName: '中信' },
  { broker: 'cmb', aliases: ['cmbchina', 'zhaoshang'], displayName: '招商' },
];

type AccountOption = 'all' | number;
type EventType = 'trade' | 'cash' | 'corporate';
type PortfolioTab = 'positions' | 'entry' | 'import' | 'events';

type FlatPosition = PortfolioPositionItem & {
  accountId: number;
  accountName: string;
};

type PendingDelete =
  | { eventType: 'trade'; id: number; message: string }
  | { eventType: 'cash'; id: number; message: string }
  | { eventType: 'corporate'; id: number; message: string };

type FxRefreshFeedback = {
  tone: 'neutral' | 'success' | 'warning';
  text: string;
};

type FxRefreshContext = {
  viewKey: string;
  requestId: number;
};

type PortfolioAlertVariant = 'info' | 'success' | 'warning' | 'danger';
type BaselineResetPositionRow = {
  id: string;
  symbol: string;
  quantity: string;
  price: string;
  market: '' | 'cn' | 'hk' | 'us';
  currency: string;
};

function getTodayIso(): string {
  return toDateInputValue(new Date());
}

function formatMoney(value: number | undefined | null, currency = 'CNY'): string {
  if (value == null || Number.isNaN(value)) return '--';
  return `${currency} ${Number(value).toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatPct(value: number | undefined | null): string {
  if (value == null || Number.isNaN(value)) return '--';
  return `${value.toFixed(2)}%`;
}

function formatSignedPct(value: number | undefined | null): string {
  if (value == null || Number.isNaN(value)) return '--';
  const sign = value > 0 ? '+' : '';
  return `${sign}${value.toFixed(2)}%`;
}

function hasPositionPrice(row: PortfolioPositionItem): boolean {
  return row.priceAvailable !== false && row.priceSource !== 'missing';
}

function formatPositionPrice(row: PortfolioPositionItem): string {
  if (!hasPositionPrice(row)) return '--';
  return row.lastPrice.toFixed(4);
}

function formatPositionMoney(value: number, row: PortfolioPositionItem): string {
  if (!hasPositionPrice(row)) return '--';
  return formatMoney(value, row.valuationCurrency);
}

function getPositionPriceLabel(row: PortfolioPositionItem): string {
  if (!hasPositionPrice(row)) return '缺价';
  if (row.priceSource === 'realtime_quote') {
    return row.priceProvider ? `实时价 · ${row.priceProvider}` : '实时价';
  }
  if (row.priceSource === 'history_close') {
    return row.priceStale && row.priceDate ? `收盘价 · ${row.priceDate}` : '收盘价';
  }
  return row.priceSource || '未知来源';
}

function formatSideLabel(value: PortfolioSide): string {
  return value === 'buy' ? '买入' : '卖出';
}

function formatCashDirectionLabel(value: PortfolioCashDirection): string {
  return value === 'in' ? '流入' : '流出';
}

function formatCorporateActionLabel(value: PortfolioCorporateActionType): string {
  return value === 'cash_dividend' ? '现金分红' : '拆并股调整';
}

function formatBrokerLabel(value: string, displayName?: string): string {
  if (displayName && displayName.trim()) return `${value}（${displayName.trim()}）`;
  if (value === 'huatai') return 'huatai（华泰）';
  if (value === 'citic') return 'citic（中信）';
  if (value === 'cmb') return 'cmb（招商）';
  return value;
}

function buildFxRefreshFeedback(data: PortfolioFxRefreshResponse): FxRefreshFeedback {
  if (data.refreshEnabled === false) {
    return {
      tone: 'neutral',
      text: '汇率在线刷新已被禁用。',
    };
  }

  if (data.pairCount === 0) {
    return {
      tone: 'neutral',
      text: '当前范围无可刷新的汇率对。',
    };
  }

  if (data.updatedCount > 0 && data.staleCount === 0 && data.errorCount === 0) {
    return {
      tone: 'success',
      text: `汇率已刷新，共更新 ${data.updatedCount} 对。`,
    };
  }

  const summary = `更新 ${data.updatedCount} 对，仍过期 ${data.staleCount} 对，失败 ${data.errorCount} 对。`;
  if (data.staleCount > 0) {
    return {
      tone: 'warning',
      text: `已尝试刷新，但仍有部分货币对使用 stale/fallback 汇率。${summary}`,
    };
  }

  return {
    tone: 'warning',
    text: `在线刷新未完全成功。${summary}`,
  };
}

function getFxRefreshFeedbackVariant(tone: FxRefreshFeedback['tone']): PortfolioAlertVariant {
  if (tone === 'success') return 'success';
  if (tone === 'warning') return 'warning';
  return 'info';
}

function getCsvParseVariant(result: PortfolioImportParseResponse): PortfolioAlertVariant {
  return result.errorCount > 0 || result.skippedCount > 0 ? 'warning' : 'info';
}

function getCsvCommitVariant(result: PortfolioImportCommitResponse, isDryRun: boolean): PortfolioAlertVariant {
  if (isDryRun) return 'info';
  return result.failedCount > 0 || result.duplicateCount > 0 ? 'warning' : 'success';
}

function createEmptyBaselineRow(): BaselineResetPositionRow {
  const id = typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `baseline-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return { id, symbol: '', quantity: '', price: '', market: '', currency: '' };
}

function baselineRowsFromPositions(rows: FlatPosition[]): BaselineResetPositionRow[] {
  if (rows.length === 0) return [createEmptyBaselineRow()];
  return rows.map((row) => ({
    id: `${row.accountId}-${row.symbol}-${row.market}-${row.currency}`,
    symbol: row.symbol,
    quantity: String(Number(row.quantity || 0)),
    price: String(Number(row.avgCost || 0)),
    market: (row.market === 'cn' || row.market === 'hk' || row.market === 'us') ? row.market : '',
    currency: row.currency || '',
  }));
}

function parseBaselineRows(rows: BaselineResetPositionRow[]): PortfolioBaselinePositionInput[] {
  const positions: PortfolioBaselinePositionInput[] = [];
  const errors: string[] = [];
  rows.forEach((row, index) => {
    const symbol = row.symbol.trim();
    const hasAnyValue = Boolean(symbol || row.quantity.trim() || row.price.trim() || row.market || row.currency.trim());
    if (!hasAnyValue) {
      return;
    }
    if (!symbol) {
      errors.push(`第 ${index + 1} 行代码不能为空`);
    }
    const quantity = Number(row.quantity);
    const price = Number(row.price);
    if (!Number.isFinite(quantity) || quantity <= 0) {
      errors.push(`第 ${index + 1} 行数量必须大于 0`);
    }
    if (!Number.isFinite(price) || price <= 0) {
      errors.push(`第 ${index + 1} 行成本价必须大于 0`);
    }
    positions.push({
      symbol,
      quantity,
      price,
      market: row.market || undefined,
      currency: row.currency.trim().toUpperCase() || undefined,
    });
  });
  if (errors.length > 0) {
    throw new Error(errors.join('；'));
  }
  return positions;
}

const PortfolioPage: React.FC = () => {
  // Set page title
  useEffect(() => {
    document.title = '持仓分析 - StockAnalyser';
  }, []);

  const [accounts, setAccounts] = useState<PortfolioAccountItem[]>([]);
  const [selectedAccount, setSelectedAccount] = useState<AccountOption>('all');
  const [showCreateAccount, setShowCreateAccount] = useState(false);
  const [accountCreating, setAccountCreating] = useState(false);
  const [accountCreateError, setAccountCreateError] = useState<string | null>(null);
  const [accountCreateSuccess, setAccountCreateSuccess] = useState<string | null>(null);
  const [accountForm, setAccountForm] = useState({
    name: '',
    broker: 'Demo',
    market: 'cn' as 'cn' | 'hk' | 'us',
    baseCurrency: 'CNY',
  });
  const [costMethod, setCostMethod] = useState<PortfolioCostMethod>('fifo');
  const [snapshot, setSnapshot] = useState<PortfolioSnapshotResponse | null>(null);
  const [risk, setRisk] = useState<PortfolioRiskResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [fxRefreshing, setFxRefreshing] = useState(false);
  const [fxRefreshFeedback, setFxRefreshFeedback] = useState<FxRefreshFeedback | null>(null);
  const [error, setError] = useState<ParsedApiError | null>(null);
  const [riskWarning, setRiskWarning] = useState<string | null>(null);
  const [writeWarning, setWriteWarning] = useState<string | null>(null);
  const [showBaselineReset, setShowBaselineReset] = useState(false);
  const [baselineResetting, setBaselineResetting] = useState(false);
  const [baselineResetConfirm, setBaselineResetConfirm] = useState(false);
  const [baselineResetFeedback, setBaselineResetFeedback] = useState<PortfolioBaselineResetResponse | null>(null);
  const [baselineResetForm, setBaselineResetForm] = useState({
    asOf: getTodayIso(),
    cashAmount: '',
    note: '',
  });
  const [baselineResetRows, setBaselineResetRows] = useState<BaselineResetPositionRow[]>(() => [createEmptyBaselineRow()]);

  const [brokers, setBrokers] = useState<PortfolioImportBrokerItem[]>([]);
  const [selectedBroker, setSelectedBroker] = useState('huatai');
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvDryRun, setCsvDryRun] = useState(true);
  const [csvParsing, setCsvParsing] = useState(false);
  const [csvCommitting, setCsvCommitting] = useState(false);
  const [csvParseResult, setCsvParseResult] = useState<PortfolioImportParseResponse | null>(null);
  const [csvCommitResult, setCsvCommitResult] = useState<PortfolioImportCommitResponse | null>(null);
  const [brokerLoadWarning, setBrokerLoadWarning] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<PortfolioTab>('positions');
  const [entryType, setEntryType] = useState<EventType>('trade');
  const [eventType, setEventType] = useState<EventType>('trade');
  const [eventDateFrom, setEventDateFrom] = useState('');
  const [eventDateTo, setEventDateTo] = useState('');
  const [eventSymbol, setEventSymbol] = useState('');
  const [eventSide, setEventSide] = useState<'' | PortfolioSide>('');
  const [eventDirection, setEventDirection] = useState<'' | PortfolioCashDirection>('');
  const [eventActionType, setEventActionType] = useState<'' | PortfolioCorporateActionType>('');
  const [eventPage, setEventPage] = useState(1);
  const [eventTotal, setEventTotal] = useState(0);
  const [eventLoading, setEventLoading] = useState(false);
  const [tradeEvents, setTradeEvents] = useState<PortfolioTradeListItem[]>([]);
  const [cashEvents, setCashEvents] = useState<PortfolioCashLedgerListItem[]>([]);
  const [corporateEvents, setCorporateEvents] = useState<PortfolioCorporateActionListItem[]>([]);
  const [pendingDelete, setPendingDelete] = useState<PendingDelete | null>(null);
  const [deleteLoading, setDeleteLoading] = useState(false);

  const [tradeForm, setTradeForm] = useState({
    symbol: '',
    tradeDate: getTodayIso(),
    side: 'buy' as PortfolioSide,
    quantity: '',
    price: '',
    fee: '',
    tax: '',
    tradeUid: '',
    note: '',
  });
  const [cashForm, setCashForm] = useState({
    eventDate: getTodayIso(),
    direction: 'in' as PortfolioCashDirection,
    amount: '',
    currency: '',
    note: '',
  });
  const [corpForm, setCorpForm] = useState({
    symbol: '',
    effectiveDate: getTodayIso(),
    actionType: 'cash_dividend' as PortfolioCorporateActionType,
    cashDividendPerShare: '',
    splitRatio: '',
    note: '',
  });

  const queryAccountId = selectedAccount === 'all' ? undefined : selectedAccount;
  const refreshViewKey = `${selectedAccount === 'all' ? 'all' : `account:${selectedAccount}`}:cost:${costMethod}`;
  const refreshContextRef = useRef<FxRefreshContext>({ viewKey: refreshViewKey, requestId: 0 });
  const hasAccounts = accounts.length > 0;
  const writableAccount = selectedAccount === 'all' ? undefined : accounts.find((item) => item.id === selectedAccount);
  const writableAccountId = writableAccount?.id;
  const writeBlocked = !writableAccountId;
  const totalEventPages = Math.max(1, Math.ceil(eventTotal / DEFAULT_PAGE_SIZE));
  const currentEventCount = eventType === 'trade'
    ? tradeEvents.length
    : eventType === 'cash'
      ? cashEvents.length
      : corporateEvents.length;

  const isActiveRefreshContext = (requestedViewKey: string, requestedRequestId: number) => {
    return (
      refreshContextRef.current.viewKey === requestedViewKey
      && refreshContextRef.current.requestId === requestedRequestId
    );
  };

  const loadAccounts = useCallback(async () => {
    try {
      const response = await portfolioApi.getAccounts(false);
      const items = response.accounts || [];
      setAccounts(items);
      setSelectedAccount((prev) => {
        if (items.length === 0) return 'all';
        if (prev !== 'all' && !items.some((item) => item.id === prev)) return items[0].id;
        return prev;
      });
      if (items.length === 0) setShowCreateAccount(true);
    } catch (err) {
      setError(getParsedApiError(err));
    }
  }, []);

  const loadBrokers = useCallback(async () => {
    try {
      const response = await portfolioApi.listImportBrokers();
      const brokerItems = response.brokers || [];
      if (brokerItems.length === 0) {
        setBrokers(FALLBACK_BROKERS);
        setBrokerLoadWarning('券商列表接口返回为空，已回退为内置券商列表（华泰/中信/招商）。');
        if (!FALLBACK_BROKERS.some((item) => item.broker === selectedBroker)) {
          setSelectedBroker(FALLBACK_BROKERS[0].broker);
        }
        return;
      }
      setBrokers(brokerItems);
      setBrokerLoadWarning(null);
      if (!brokerItems.some((item) => item.broker === selectedBroker)) {
        setSelectedBroker(brokerItems[0].broker);
      }
    } catch {
      setBrokers(FALLBACK_BROKERS);
      setBrokerLoadWarning('券商列表接口不可用，已回退为内置券商列表（华泰/中信/招商）。');
      if (!FALLBACK_BROKERS.some((item) => item.broker === selectedBroker)) {
        setSelectedBroker(FALLBACK_BROKERS[0].broker);
      }
    }
  }, [selectedBroker]);

  const loadSnapshotAndRisk = useCallback(async () => {
    setIsLoading(true);
    setRiskWarning(null);
    try {
      const snapshotData = await portfolioApi.getSnapshot({
        accountId: queryAccountId,
        costMethod,
      });
      setSnapshot(snapshotData);
      setError(null);

      try {
        const riskData = await portfolioApi.getRisk({
          accountId: queryAccountId,
          costMethod,
        });
        setRisk(riskData);
      } catch (riskErr) {
        setRisk(null);
        const parsed = getParsedApiError(riskErr);
        setRiskWarning(parsed.message || '风险数据获取失败，已降级为仅展示快照数据。');
      }
    } catch (err) {
      setSnapshot(null);
      setRisk(null);
      setError(getParsedApiError(err));
    } finally {
      setIsLoading(false);
    }
  }, [queryAccountId, costMethod]);

  const loadEventsPage = useCallback(async (page: number) => {
    setEventLoading(true);
    try {
      if (eventType === 'trade') {
        const response = await portfolioApi.listTrades({
          accountId: queryAccountId,
          dateFrom: eventDateFrom || undefined,
          dateTo: eventDateTo || undefined,
          symbol: eventSymbol || undefined,
          side: eventSide || undefined,
          page,
          pageSize: DEFAULT_PAGE_SIZE,
        });
        setTradeEvents(response.items || []);
        setEventTotal(response.total || 0);
      } else if (eventType === 'cash') {
        const response = await portfolioApi.listCashLedger({
          accountId: queryAccountId,
          dateFrom: eventDateFrom || undefined,
          dateTo: eventDateTo || undefined,
          direction: eventDirection || undefined,
          page,
          pageSize: DEFAULT_PAGE_SIZE,
        });
        setCashEvents(response.items || []);
        setEventTotal(response.total || 0);
      } else {
        const response = await portfolioApi.listCorporateActions({
          accountId: queryAccountId,
          dateFrom: eventDateFrom || undefined,
          dateTo: eventDateTo || undefined,
          symbol: eventSymbol || undefined,
          actionType: eventActionType || undefined,
          page,
          pageSize: DEFAULT_PAGE_SIZE,
        });
        setCorporateEvents(response.items || []);
        setEventTotal(response.total || 0);
      }
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setEventLoading(false);
    }
  }, [
    eventActionType,
    eventDateFrom,
    eventDateTo,
    eventDirection,
    eventSide,
    eventSymbol,
    eventType,
    queryAccountId,
  ]);

  const loadEvents = useCallback(async () => {
    await loadEventsPage(eventPage);
  }, [eventPage, loadEventsPage]);

  const refreshPortfolioData = useCallback(async (page = eventPage) => {
    await Promise.all([loadSnapshotAndRisk(), loadEventsPage(page)]);
  }, [eventPage, loadEventsPage, loadSnapshotAndRisk]);

  useEffect(() => {
    void loadAccounts();
    void loadBrokers();
  }, [loadAccounts, loadBrokers]);

  useEffect(() => {
    void loadSnapshotAndRisk();
  }, [loadSnapshotAndRisk]);

  useEffect(() => {
    void loadEvents();
  }, [loadEvents]);

  useEffect(() => {
    refreshContextRef.current = {
      viewKey: refreshViewKey,
      requestId: refreshContextRef.current.requestId + 1,
    };
    setFxRefreshing(false);
    setFxRefreshFeedback(null);
  }, [refreshViewKey]);

  useEffect(() => {
    setEventPage(1);
  }, [eventType, queryAccountId, eventDateFrom, eventDateTo, eventSymbol, eventSide, eventDirection, eventActionType]);

  useEffect(() => {
    if (!writeBlocked) {
      setWriteWarning(null);
    }
  }, [writeBlocked]);

  const positionRows: FlatPosition[] = useMemo(() => {
    if (!snapshot) return [];
    const rows: FlatPosition[] = [];
    for (const account of snapshot.accounts || []) {
      for (const position of account.positions || []) {
        rows.push({
          ...position,
          accountId: account.accountId,
          accountName: account.accountName,
        });
      }
    }
    rows.sort((a, b) => Number(b.marketValueBase || 0) - Number(a.marketValueBase || 0));
    return rows;
  }, [snapshot]);

  const selectedAccountSnapshot = useMemo(() => {
    if (!snapshot || !writableAccountId) return null;
    return (snapshot.accounts || []).find((account) => account.accountId === writableAccountId) || null;
  }, [snapshot, writableAccountId]);

  const sectorPieData = useMemo(() => {
    const sectors = risk?.sectorConcentration?.topSectors || [];
    return sectors
      .slice(0, 6)
      .map((item) => ({
        name: item.sector,
        value: Number(item.weightPct || 0),
      }))
      .filter((item) => item.value > 0);
  }, [risk]);

  const positionFallbackPieData = useMemo(() => {
    if (!risk?.concentration?.topPositions?.length) {
      return [];
    }
    return risk.concentration.topPositions
      .slice(0, 6)
      .map((item) => ({
        name: item.symbol,
        value: Number(item.weightPct || 0),
      }))
      .filter((item) => item.value > 0);
  }, [risk]);

  const concentrationPieData = sectorPieData.length > 0 ? sectorPieData : positionFallbackPieData;
  const concentrationMode = sectorPieData.length > 0 ? 'sector' : 'position';

  const handleTradeSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writableAccountId) {
      setWriteWarning('请先在右上角选择具体账户，再进行录入或导入提交。');
      return;
    }
    try {
      setWriteWarning(null);
      await portfolioApi.createTrade({
        accountId: writableAccountId,
        symbol: tradeForm.symbol,
        tradeDate: tradeForm.tradeDate,
        side: tradeForm.side,
        quantity: Number(tradeForm.quantity),
        price: Number(tradeForm.price),
        fee: Number(tradeForm.fee || 0),
        tax: Number(tradeForm.tax || 0),
        tradeUid: tradeForm.tradeUid || undefined,
        note: tradeForm.note || undefined,
      });
      await refreshPortfolioData();
      setTradeForm((prev) => ({ ...prev, symbol: '', tradeUid: '', note: '' }));
    } catch (err) {
      setError(getParsedApiError(err));
    }
  };

  const handleCashSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writableAccountId) {
      setWriteWarning('请先在右上角选择具体账户，再进行录入或导入提交。');
      return;
    }
    try {
      setWriteWarning(null);
      await portfolioApi.createCashLedger({
        accountId: writableAccountId,
        eventDate: cashForm.eventDate,
        direction: cashForm.direction,
        amount: Number(cashForm.amount),
        currency: cashForm.currency || undefined,
        note: cashForm.note || undefined,
      });
      await refreshPortfolioData();
      setCashForm((prev) => ({ ...prev, note: '' }));
    } catch (err) {
      setError(getParsedApiError(err));
    }
  };

  const handleCorporateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writableAccountId) {
      setWriteWarning('请先在右上角选择具体账户，再进行录入或导入提交。');
      return;
    }
    try {
      setWriteWarning(null);
      await portfolioApi.createCorporateAction({
        accountId: writableAccountId,
        symbol: corpForm.symbol,
        effectiveDate: corpForm.effectiveDate,
        actionType: corpForm.actionType,
        cashDividendPerShare: corpForm.cashDividendPerShare ? Number(corpForm.cashDividendPerShare) : undefined,
        splitRatio: corpForm.splitRatio ? Number(corpForm.splitRatio) : undefined,
        note: corpForm.note || undefined,
      });
      await refreshPortfolioData();
      setCorpForm((prev) => ({ ...prev, symbol: '', note: '' }));
    } catch (err) {
      setError(getParsedApiError(err));
    }
  };

  const fillBaselineResetFromCurrent = () => {
    if (!selectedAccountSnapshot) return;
    const rows = positionRows.filter((row) => row.accountId === selectedAccountSnapshot.accountId);
    setBaselineResetForm((prev) => ({
      ...prev,
      cashAmount: String(Number(selectedAccountSnapshot.totalCash || 0)),
    }));
    setBaselineResetRows(baselineRowsFromPositions(rows));
    setBaselineResetFeedback(null);
  };

  const updateBaselineResetRow = (rowId: string, patch: Partial<BaselineResetPositionRow>) => {
    setBaselineResetRows((prev) => prev.map((row) => (row.id === rowId ? { ...row, ...patch } : row)));
    setBaselineResetFeedback(null);
  };

  const addBaselineResetRow = () => {
    setBaselineResetRows((prev) => [...prev, createEmptyBaselineRow()]);
    setBaselineResetFeedback(null);
  };

  const removeBaselineResetRow = (rowId: string) => {
    setBaselineResetRows((prev) => {
      const next = prev.filter((row) => row.id !== rowId);
      return next.length > 0 ? next : [createEmptyBaselineRow()];
    });
    setBaselineResetFeedback(null);
  };

  const handleBaselineResetSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!writableAccountId) {
      setWriteWarning('请先在右上角选择具体账户，再重设持仓基准。');
      return;
    }
    if (!baselineResetConfirm) {
      setWriteWarning('请先勾选确认清空当前账户流水。');
      return;
    }
    const cashAmount = Number(baselineResetForm.cashAmount || 0);
    if (!Number.isFinite(cashAmount) || cashAmount < 0) {
      setWriteWarning('本金/现金余额必须是大于等于 0 的数字。');
      return;
    }
    let positions: PortfolioBaselinePositionInput[];
    try {
      positions = parseBaselineRows(baselineResetRows);
    } catch (parseErr) {
      setWriteWarning(parseErr instanceof Error ? parseErr.message : '持仓格式不正确。');
      return;
    }
    try {
      setBaselineResetting(true);
      setWriteWarning(null);
      setBaselineResetFeedback(null);
      const result = await portfolioApi.resetBaseline(writableAccountId, {
        asOf: baselineResetForm.asOf,
        cashAmount,
        positions,
        note: baselineResetForm.note || undefined,
      });
      setBaselineResetFeedback(result);
      setBaselineResetConfirm(false);
      await refreshPortfolioData(1);
      if (eventPage !== 1) {
        setEventPage(1);
      }
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setBaselineResetting(false);
    }
  };

  const handleParseCsv = async () => {
    if (!csvFile) return;
    try {
      setCsvParsing(true);
      const parsed = await portfolioApi.parseCsvImport(selectedBroker, csvFile);
      setCsvParseResult(parsed);
      setCsvCommitResult(null);
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setCsvParsing(false);
    }
  };

  const handleCommitCsv = async () => {
    if (!csvFile) return;
    if (!writableAccountId) {
      setWriteWarning('请先在右上角选择具体账户，再进行录入或导入提交。');
      return;
    }
    try {
      setWriteWarning(null);
      setCsvCommitting(true);
      const committed = await portfolioApi.commitCsvImport(writableAccountId, selectedBroker, csvFile, csvDryRun);
      setCsvCommitResult(committed);
      if (!csvDryRun) {
        await refreshPortfolioData();
      }
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setCsvCommitting(false);
    }
  };

  const openDeleteDialog = (item: PendingDelete) => {
    if (!writableAccountId) {
      setWriteWarning('请先在右上角选择具体账户，再进行删除修正。');
      return;
    }
    setPendingDelete(item);
  };

  const handleConfirmDelete = async () => {
    if (!pendingDelete || deleteLoading) return;
    if (!writableAccountId) {
      setWriteWarning('请先在右上角选择具体账户，再进行删除修正。');
      setPendingDelete(null);
      return;
    }

    const nextPage = currentEventCount === 1 && eventPage > 1 ? eventPage - 1 : eventPage;
    try {
      setDeleteLoading(true);
      setWriteWarning(null);
      if (pendingDelete.eventType === 'trade') {
        await portfolioApi.deleteTrade(pendingDelete.id);
      } else if (pendingDelete.eventType === 'cash') {
        await portfolioApi.deleteCashLedger(pendingDelete.id);
      } else {
        await portfolioApi.deleteCorporateAction(pendingDelete.id);
      }
      setPendingDelete(null);
      if (nextPage !== eventPage) {
        setEventPage(nextPage);
      }
      await refreshPortfolioData(nextPage);
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setDeleteLoading(false);
    }
  };

  const handleCreateAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    const name = accountForm.name.trim();
    if (!name) {
      setAccountCreateError('账户名称不能为空。');
      setAccountCreateSuccess(null);
      return;
    }
    try {
      setAccountCreating(true);
      setAccountCreateError(null);
      setAccountCreateSuccess(null);
      const created = await portfolioApi.createAccount({
        name,
        broker: accountForm.broker.trim() || undefined,
        market: accountForm.market,
        baseCurrency: accountForm.baseCurrency.trim() || 'CNY',
      });
      await loadAccounts();
      setSelectedAccount(created.id);
      setShowCreateAccount(false);
      setWriteWarning(null);
      setAccountForm({
        name: '',
        broker: 'Demo',
        market: accountForm.market,
        baseCurrency: accountForm.baseCurrency,
      });
      setAccountCreateSuccess('账户创建成功，已自动切换到该账户。');
    } catch (err) {
      const parsed = getParsedApiError(err);
      setAccountCreateError(parsed.message || '创建账户失败，请稍后重试。');
      setAccountCreateSuccess(null);
    } finally {
      setAccountCreating(false);
    }
  };

  const handleRefresh = async () => {
    await Promise.all([loadAccounts(), loadSnapshotAndRisk(), loadEvents(), loadBrokers()]);
  };

  const reloadSnapshotAndRiskForScope = useCallback(async (
    requestedViewKey: string,
    requestedRequestId: number,
    requestedAccountId: number | undefined,
    requestedCostMethod: PortfolioCostMethod,
  ): Promise<boolean> => {
    if (!isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
      return false;
    }

    setRiskWarning(null);

    try {
      const snapshotData = await portfolioApi.getSnapshot({
        accountId: requestedAccountId,
        costMethod: requestedCostMethod,
      });
      if (!isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
        return false;
      }
      setSnapshot(snapshotData);
      setError(null);

      try {
        const riskData = await portfolioApi.getRisk({
          accountId: requestedAccountId,
          costMethod: requestedCostMethod,
        });
        if (!isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
          return false;
        }
        setRisk(riskData);
        setRiskWarning(null);
      } catch (riskErr) {
        if (!isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
          return false;
        }
        setRisk(null);
        const parsed = getParsedApiError(riskErr);
        setRiskWarning(parsed.message || '风险数据获取失败，已降级为仅展示快照数据。');
      }
      return true;
    } catch (err) {
      if (!isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
        return false;
      }
      setSnapshot(null);
      setRisk(null);
      setError(getParsedApiError(err));
      return false;
    }
  }, []);

  const handleRefreshFx = async () => {
    if (!hasAccounts || isLoading || fxRefreshing) {
      return;
    }

    const requestedViewKey = refreshViewKey;
    const requestedAccountId = queryAccountId;
    const requestedCostMethod = costMethod;
    const requestedRequestId = refreshContextRef.current.requestId + 1;
    refreshContextRef.current = {
      viewKey: requestedViewKey,
      requestId: requestedRequestId,
    };

    try {
      setFxRefreshing(true);
      setFxRefreshFeedback(null);
      const result = await portfolioApi.refreshFx({
        accountId: requestedAccountId,
      });
      if (!isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
        return;
      }
      const reloaded = await reloadSnapshotAndRiskForScope(
        requestedViewKey,
        requestedRequestId,
        requestedAccountId,
        requestedCostMethod,
      );
      if (!reloaded || !isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
        return;
      }
      setFxRefreshFeedback(buildFxRefreshFeedback(result));
    } catch (err) {
      if (!isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
        return;
      }
      setError(getParsedApiError(err));
    } finally {
      if (isActiveRefreshContext(requestedViewKey, requestedRequestId)) {
        setFxRefreshing(false);
      }
    }
  };

  const pnlToneClass = (value: number | null | undefined, available = true) => {
    if (!available || value == null || Number.isNaN(value)) return 'text-secondary';
    return value >= 0 ? 'text-success' : 'text-danger';
  };

  const writeBlockedHint = writeBlocked && hasAccounts ? (
    <InlineAlert
      variant="warning"
      message="当前为「全部账户」视图。为避免误写，请先在顶部选择一个具体账户。"
    />
  ) : null;

  const tabItems: TabItem<PortfolioTab>[] = [
    { value: 'positions', label: '持仓', meta: positionRows.length },
    { value: 'entry', label: '录入' },
    { value: 'import', label: '导入' },
    { value: 'events', label: '流水', meta: eventTotal || undefined },
  ];

  return (
    <div className="mx-auto w-full max-w-[1440px] space-y-5 px-4 pb-12 pt-5 sm:px-6 lg:px-8">
      <PageHeader
        title="组合持仓"
        description="账户快照、风险监控、手工录入与券商流水导入。"
        actions={hasAccounts ? (
          <>
            <select
              aria-label="账户视图"
              value={String(selectedAccount)}
              onChange={(e) => setSelectedAccount(e.target.value === 'all' ? 'all' : Number(e.target.value))}
              className={cn(FIELD_SELECT_CLASS, 'w-auto min-w-[160px]')}
            >
              <option value="all">全部账户</option>
              {accounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.name} (#{account.id})
                </option>
              ))}
            </select>
            <select
              aria-label="成本口径"
              value={costMethod}
              onChange={(e) => setCostMethod(e.target.value as PortfolioCostMethod)}
              className={cn(FIELD_SELECT_CLASS, 'w-auto')}
            >
              <option value="fifo">先进先出 FIFO</option>
              <option value="avg">均价成本 AVG</option>
            </select>
            <Button
              variant="secondary"
              onClick={() => {
                setShowCreateAccount((prev) => !prev);
                setAccountCreateError(null);
                setAccountCreateSuccess(null);
              }}
            >
              <Plus className="h-3.5 w-3.5" />
              {showCreateAccount ? '收起新建' : '新建账户'}
            </Button>
            <Button
              variant="secondary"
              onClick={() => void handleRefresh()}
              disabled={isLoading || fxRefreshing}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? 'animate-spin' : ''}`} />
              {isLoading ? '刷新中...' : '刷新数据'}
            </Button>
          </>
        ) : null}
      />

      {!hasAccounts ? (
        <InlineAlert variant="warning" message="还没有可用账户，请先创建账户后再录入交易或导入 CSV。" />
      ) : null}
      {error ? <ApiErrorAlert error={error} onDismiss={() => setError(null)} /> : null}
      {riskWarning ? <InlineAlert variant="warning" title="风险模块降级" message={riskWarning} /> : null}
      {writeWarning ? <InlineAlert variant="warning" title="操作提示" message={writeWarning} /> : null}

      {(showCreateAccount || !hasAccounts) ? (
        <Card padding="md">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-[15px] font-semibold text-foreground">新建账户</h2>
              <p className="mt-0.5 text-xs text-muted-text">创建后自动切换到该账户</p>
            </div>
            {hasAccounts ? (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setShowCreateAccount(false);
                  setAccountCreateError(null);
                  setAccountCreateSuccess(null);
                }}
              >
                收起
              </Button>
            ) : null}
          </div>
          {accountCreateError ? (
            <InlineAlert variant="danger" className="mb-3" title="创建账户失败" message={accountCreateError} />
          ) : null}
          {accountCreateSuccess ? (
            <InlineAlert variant="success" className="mb-3" title="创建账户成功" message={accountCreateSuccess} />
          ) : null}
          <form className="grid grid-cols-1 gap-3 md:grid-cols-[2fr_1fr_1fr_1fr_auto] md:items-end" onSubmit={handleCreateAccount}>
            <Field label="账户名称" htmlFor="account-name">
              <input
                id="account-name"
                className={FIELD_INPUT_CLASS}
                placeholder="必填"
                value={accountForm.name}
                onChange={(e) => setAccountForm((prev) => ({ ...prev, name: e.target.value }))}
              />
            </Field>
            <Field label="券商" htmlFor="account-broker">
              <input
                id="account-broker"
                className={FIELD_INPUT_CLASS}
                placeholder="可选，如 华泰"
                value={accountForm.broker}
                onChange={(e) => setAccountForm((prev) => ({ ...prev, broker: e.target.value }))}
              />
            </Field>
            <Field label="基准币" htmlFor="account-currency">
              <input
                id="account-currency"
                className={FIELD_INPUT_CLASS}
                placeholder="CNY / USD / HKD"
                value={accountForm.baseCurrency}
                onChange={(e) => setAccountForm((prev) => ({ ...prev, baseCurrency: e.target.value.toUpperCase() }))}
              />
            </Field>
            <Field label="市场" htmlFor="account-market">
              <select
                id="account-market"
                className={FIELD_SELECT_CLASS}
                value={accountForm.market}
                onChange={(e) => setAccountForm((prev) => ({ ...prev, market: e.target.value as 'cn' | 'hk' | 'us' }))}
              >
                <option value="cn">A 股</option>
                <option value="hk">港股</option>
                <option value="us">美股</option>
              </select>
            </Field>
            <Button type="submit" variant="primary" disabled={accountCreating}>
              {accountCreating ? '创建中...' : '创建账户'}
            </Button>
          </form>
        </Card>
      ) : null}

      <section className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <StatCard label="总权益" value={formatMoney(snapshot?.totalEquity, snapshot?.currency || 'CNY')} />
        <StatCard label="总市值" value={formatMoney(snapshot?.totalMarketValue, snapshot?.currency || 'CNY')} />
        <StatCard label="总现金" value={formatMoney(snapshot?.totalCash, snapshot?.currency || 'CNY')} />
        <div className="rounded-xl border border-border bg-card p-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs text-muted-text">汇率状态</p>
              <div className="mt-2">
                {snapshot?.fxStale ? <Badge variant="warning">过期</Badge> : <Badge variant="success">最新</Badge>}
              </div>
            </div>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void handleRefreshFx()}
              disabled={!hasAccounts || isLoading || fxRefreshing}
            >
              {fxRefreshing ? '刷新中...' : '刷新汇率'}
            </Button>
          </div>
          {fxRefreshFeedback ? (
            <InlineAlert
              variant={getFxRefreshFeedbackVariant(fxRefreshFeedback.tone)}
              title="汇率刷新结果"
              message={fxRefreshFeedback.text}
              className="mt-3"
            />
          ) : null}
        </div>
      </section>

      <Tabs items={tabItems} value={activeTab} onChange={setActiveTab} ariaLabel="持仓分区" />

      {activeTab === 'positions' ? (
        <div className="space-y-4">
          <section className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
            <Card padding="none" className="overflow-hidden">
              <div className="flex items-center justify-between border-b border-border px-5 py-3">
                <h2 className="text-[15px] font-semibold text-foreground">持仓明细</h2>
                <span className="text-xs text-muted-text">共 {positionRows.length} 项</span>
              </div>
              {positionRows.length === 0 ? (
                <EmptyState
                  title="当前无持仓数据"
                  description="录入交易或导入 CSV 后，这里会展示按账户汇总的持仓明细。"
                  className="rounded-none border-none"
                />
              ) : (
                <div className="overflow-x-auto">
                  <table className="ds-table">
                    <thead>
                      <tr>
                        <th>账户</th>
                        <th>代码</th>
                        <th className="ds-table-num">数量</th>
                        <th className="ds-table-num">均价</th>
                        <th className="ds-table-num">现价</th>
                        <th className="ds-table-num">市值</th>
                        <th className="ds-table-num">未实现盈亏</th>
                        <th className="ds-table-num">收益率</th>
                      </tr>
                    </thead>
                    <tbody>
                      {positionRows.map((row) => {
                        const priced = hasPositionPrice(row);
                        return (
                          <tr key={`${row.accountId}-${row.symbol}-${row.market}`}>
                            <td className="text-secondary">{row.accountName}</td>
                            <td className="font-mono text-[12px] font-medium text-foreground">{row.symbol}</td>
                            <td className="ds-table-num">{row.quantity.toFixed(2)}</td>
                            <td className="ds-table-num">{row.avgCost.toFixed(4)}</td>
                            <td className="ds-table-num">
                              <div className="text-foreground">{formatPositionPrice(row)}</div>
                              <div className={`text-[11px] ${priced ? 'text-muted-text' : 'text-warning'}`}>
                                {getPositionPriceLabel(row)}
                              </div>
                            </td>
                            <td className="ds-table-num text-foreground">{formatPositionMoney(row.marketValueBase, row)}</td>
                            <td className={`ds-table-num ${pnlToneClass(row.unrealizedPnlBase, priced)}`}>
                              {formatPositionMoney(row.unrealizedPnlBase, row)}
                            </td>
                            <td className={`ds-table-num font-medium ${pnlToneClass(row.unrealizedPnlPct, priced)}`}>
                              {formatSignedPct(row.unrealizedPnlPct)}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>

            <div className="space-y-4">
              <Card padding="md">
                <h2 className="text-[15px] font-semibold text-foreground">
                  {concentrationMode === 'sector' ? '行业集中度' : '个股集中度'}
                </h2>
                <p className="mt-0.5 text-xs text-muted-text">
                  {concentrationMode === 'sector' ? '按行业维度' : '行业数据暂不可用，降级为个股维度'}
                </p>
                {concentrationPieData.length > 0 ? (
                  <div className="mt-3 h-52">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie
                          data={concentrationPieData}
                          dataKey="value"
                          nameKey="name"
                          cx="50%"
                          cy="50%"
                          innerRadius={48}
                          outerRadius={76}
                          paddingAngle={2}
                          stroke="none"
                        >
                          {concentrationPieData.map((entry, index) => (
                            <Cell key={`cell-${entry.name}`} fill={PIE_COLORS[index % PIE_COLORS.length]} />
                          ))}
                        </Pie>
                        <Tooltip formatter={(value) => `${Number(value).toFixed(2)}%`} />
                        <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
                      </PieChart>
                    </ResponsiveContainer>
                  </div>
                ) : (
                  <p className="py-8 text-center text-[13px] text-muted-text">风险模块完成计算后展示集中度分布</p>
                )}
                <KeyValueList
                  className="mt-2"
                  items={[
                    {
                      label: 'Top1 权重',
                      value: formatPct(risk?.sectorConcentration?.topWeightPct ?? risk?.concentration?.topWeightPct),
                    },
                    {
                      label: '集中度告警',
                      value: risk?.sectorConcentration?.alert ? '是' : '否',
                      tone: risk?.sectorConcentration?.alert ? 'warning' : 'default',
                    },
                  ]}
                />
              </Card>

              <Card padding="md">
                <h2 className="text-[15px] font-semibold text-foreground">风险监控</h2>
                <KeyValueList
                  className="mt-2"
                  items={[
                    { label: '最大回撤', value: formatPct(risk?.drawdown?.maxDrawdownPct) },
                    {
                      label: '当前回撤',
                      value: formatPct(risk?.drawdown?.currentDrawdownPct),
                      tone: risk?.drawdown?.alert ? 'danger' : 'default',
                    },
                    {
                      label: '止损触发 / 接近',
                      value: `${risk?.stopLoss?.triggeredCount ?? 0} / ${risk?.stopLoss?.nearCount ?? 0}`,
                      tone: risk?.stopLoss?.nearAlert ? 'warning' : 'default',
                    },
                    { label: '账户数', value: snapshot?.accountCount ?? 0 },
                    {
                      label: '计价 · 成本法',
                      value: `${snapshot?.currency || 'CNY'} · ${(snapshot?.costMethod || costMethod).toUpperCase()}`,
                    },
                  ]}
                />
              </Card>
            </div>
          </section>

          {hasAccounts ? (
            <Card padding="md">
              <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
                <div>
                  <h2 className="text-[15px] font-semibold text-foreground">重设持仓基准</h2>
                  <p className="mt-0.5 text-xs text-muted-text">
                    选择单账户后，可清空旧流水并重建本金、持仓数量与成本价。
                  </p>
                </div>
                <div className="flex gap-2">
                  {showBaselineReset ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={!selectedAccountSnapshot}
                      onClick={fillBaselineResetFromCurrent}
                    >
                      填入当前
                    </Button>
                  ) : null}
                  <Button
                    variant={showBaselineReset ? 'ghost' : 'secondary'}
                    size="sm"
                    disabled={!writableAccountId}
                    onClick={() => {
                      setShowBaselineReset((prev) => !prev);
                      setBaselineResetFeedback(null);
                      setWriteWarning(null);
                    }}
                  >
                    {showBaselineReset ? '收起' : '重设基准'}
                  </Button>
                </div>
              </div>
              {showBaselineReset ? (
                <form className="mt-5 space-y-4" onSubmit={handleBaselineResetSubmit}>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                    <Field label="基准日期" htmlFor="baseline-as-of">
                      <input
                        id="baseline-as-of"
                        className={FIELD_INPUT_CLASS}
                        type="date"
                        value={baselineResetForm.asOf}
                        onChange={(e) => setBaselineResetForm((prev) => ({ ...prev, asOf: e.target.value }))}
                        required
                      />
                    </Field>
                    <Field label="现金 / 本金余额" htmlFor="baseline-cash">
                      <input
                        id="baseline-cash"
                        className={FIELD_INPUT_CLASS}
                        type="number"
                        min="0"
                        step="0.0001"
                        placeholder="重设后现金/本金余额"
                        value={baselineResetForm.cashAmount}
                        onChange={(e) => setBaselineResetForm((prev) => ({ ...prev, cashAmount: e.target.value }))}
                      />
                    </Field>
                    <Field label="备注" htmlFor="baseline-note">
                      <input
                        id="baseline-note"
                        className={FIELD_INPUT_CLASS}
                        placeholder="可选"
                        value={baselineResetForm.note}
                        onChange={(e) => setBaselineResetForm((prev) => ({ ...prev, note: e.target.value }))}
                      />
                    </Field>
                  </div>

                  <div className="overflow-hidden rounded-lg border border-border">
                    <div className="hidden grid-cols-[minmax(120px,1.2fr)_minmax(100px,1fr)_minmax(100px,1fr)_110px_100px_40px] gap-2 border-b border-border bg-background px-3 py-2 text-[11px] font-medium uppercase tracking-[0.06em] text-muted-text md:grid">
                      <span>代码</span>
                      <span>数量</span>
                      <span>成本价</span>
                      <span>市场</span>
                      <span>币种</span>
                      <span />
                    </div>
                    <div className="divide-y divide-border/70">
                      {baselineResetRows.map((row, index) => (
                        <div
                          key={row.id}
                          className="grid grid-cols-2 gap-2 px-3 py-2 md:grid-cols-[minmax(120px,1.2fr)_minmax(100px,1fr)_minmax(100px,1fr)_110px_100px_40px]"
                        >
                          <input
                            className={FIELD_INPUT_CLASS}
                            aria-label={`重设持仓代码 ${index + 1}`}
                            placeholder={`代码 ${index + 1}`}
                            value={row.symbol}
                            onChange={(e) => updateBaselineResetRow(row.id, { symbol: e.target.value.trim().toUpperCase() })}
                          />
                          <input
                            className={FIELD_INPUT_CLASS}
                            aria-label={`重设持仓数量 ${index + 1}`}
                            type="number"
                            min="0"
                            step="0.0001"
                            placeholder="数量"
                            value={row.quantity}
                            onChange={(e) => updateBaselineResetRow(row.id, { quantity: e.target.value })}
                          />
                          <input
                            className={FIELD_INPUT_CLASS}
                            aria-label={`重设持仓成本价 ${index + 1}`}
                            type="number"
                            min="0"
                            step="0.0001"
                            placeholder="成本价"
                            value={row.price}
                            onChange={(e) => updateBaselineResetRow(row.id, { price: e.target.value })}
                          />
                          <select
                            className={FIELD_SELECT_CLASS}
                            aria-label={`重设持仓市场 ${index + 1}`}
                            value={row.market}
                            onChange={(e) => updateBaselineResetRow(row.id, { market: e.target.value as BaselineResetPositionRow['market'] })}
                          >
                            <option value="">默认</option>
                            <option value="cn">A 股</option>
                            <option value="hk">港股</option>
                            <option value="us">美股</option>
                          </select>
                          <input
                            className={FIELD_INPUT_CLASS}
                            aria-label={`重设持仓币种 ${index + 1}`}
                            placeholder="币种"
                            value={row.currency}
                            onChange={(e) => updateBaselineResetRow(row.id, { currency: e.target.value.toUpperCase() })}
                          />
                          <button
                            type="button"
                            aria-label={`删除第 ${index + 1} 行`}
                            className="inline-flex h-9 w-9 items-center justify-center rounded-md text-muted-text transition-colors hover:bg-danger/10 hover:text-danger"
                            onClick={() => removeBaselineResetRow(row.id)}
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </div>
                      ))}
                    </div>
                    <div className="border-t border-border bg-background px-3 py-2">
                      <Button variant="ghost" size="sm" onClick={addBaselineResetRow}>
                        <Plus className="h-3.5 w-3.5" />
                        新增持仓
                      </Button>
                    </div>
                  </div>

                  <div className="flex flex-col gap-3 rounded-lg border border-warning/25 bg-warning/5 px-3 py-2.5 md:flex-row md:items-center md:justify-between">
                    <label className="flex items-center gap-2 text-[13px] text-warning">
                      <input
                        type="checkbox"
                        className="h-4 w-4 accent-primary"
                        checked={baselineResetConfirm}
                        onChange={(e) => setBaselineResetConfirm(e.target.checked)}
                      />
                      确认清空当前账户旧流水后重建
                    </label>
                    <Button
                      type="submit"
                      variant="danger"
                      size="sm"
                      disabled={!writableAccountId || !baselineResetConfirm || baselineResetting}
                    >
                      {baselineResetting ? '重设中...' : '提交重设'}
                    </Button>
                  </div>
                  {baselineResetFeedback ? (
                    <InlineAlert
                      variant="success"
                      title="重设完成"
                      message={`删除交易 ${baselineResetFeedback.deletedTrades} 条、资金流水 ${baselineResetFeedback.deletedCashLedger} 条、公司行为 ${baselineResetFeedback.deletedCorporateActions} 条；新建持仓 ${baselineResetFeedback.positionCount} 项。`}
                    />
                  ) : null}
                </form>
              ) : null}
            </Card>
          ) : null}
        </div>
      ) : null}

      {activeTab === 'entry' ? (
        <div className="space-y-4">
          {writeBlockedHint}
          <Card padding="md">
            <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="text-[15px] font-semibold text-foreground">手工录入</h2>
                <p className="mt-0.5 text-xs text-muted-text">
                  写入到当前选中的账户{writableAccount ? `：${writableAccount.name}` : ''}
                </p>
              </div>
              <Tabs
                variant="segmented"
                ariaLabel="录入类型"
                value={entryType}
                onChange={setEntryType}
                items={[
                  { value: 'trade', label: '交易' },
                  { value: 'cash', label: '资金流水' },
                  { value: 'corporate', label: '公司行为' },
                ]}
              />
            </div>

            {entryType === 'trade' ? (
              <form className="grid grid-cols-1 gap-4 md:grid-cols-4" onSubmit={handleTradeSubmit}>
                <Field label="股票代码" htmlFor="trade-symbol" className="md:col-span-2">
                  <input id="trade-symbol" className={FIELD_INPUT_CLASS} placeholder="例如 600519" value={tradeForm.symbol}
                    onChange={(e) => setTradeForm((prev) => ({ ...prev, symbol: e.target.value }))} required />
                </Field>
                <Field label="成交日期" htmlFor="trade-date">
                  <input id="trade-date" className={FIELD_INPUT_CLASS} type="date" value={tradeForm.tradeDate}
                    onChange={(e) => setTradeForm((prev) => ({ ...prev, tradeDate: e.target.value }))} required />
                </Field>
                <Field label="方向" htmlFor="trade-side">
                  <select id="trade-side" className={FIELD_SELECT_CLASS} value={tradeForm.side}
                    onChange={(e) => setTradeForm((prev) => ({ ...prev, side: e.target.value as PortfolioSide }))}>
                    <option value="buy">买入</option>
                    <option value="sell">卖出</option>
                  </select>
                </Field>
                <Field label="数量" htmlFor="trade-qty">
                  <input id="trade-qty" className={FIELD_INPUT_CLASS} type="number" min="0" step="0.0001" placeholder="必填" value={tradeForm.quantity}
                    onChange={(e) => setTradeForm((prev) => ({ ...prev, quantity: e.target.value }))} required />
                </Field>
                <Field label="成交价" htmlFor="trade-price">
                  <input id="trade-price" className={FIELD_INPUT_CLASS} type="number" min="0" step="0.0001" placeholder="必填" value={tradeForm.price}
                    onChange={(e) => setTradeForm((prev) => ({ ...prev, price: e.target.value }))} required />
                </Field>
                <Field label="手续费" htmlFor="trade-fee" hint="留空按 0 处理">
                  <input id="trade-fee" className={FIELD_INPUT_CLASS} type="number" min="0" step="0.0001" placeholder="0" value={tradeForm.fee}
                    onChange={(e) => setTradeForm((prev) => ({ ...prev, fee: e.target.value }))} />
                </Field>
                <Field label="税费" htmlFor="trade-tax" hint="留空按 0 处理">
                  <input id="trade-tax" className={FIELD_INPUT_CLASS} type="number" min="0" step="0.0001" placeholder="0" value={tradeForm.tax}
                    onChange={(e) => setTradeForm((prev) => ({ ...prev, tax: e.target.value }))} />
                </Field>
                <div className="flex justify-end md:col-span-4">
                  <Button type="submit" variant="primary" disabled={!writableAccountId}>提交交易</Button>
                </div>
              </form>
            ) : null}

            {entryType === 'cash' ? (
              <form className="grid grid-cols-1 gap-4 md:grid-cols-4" onSubmit={handleCashSubmit}>
                <Field label="日期" htmlFor="cash-date">
                  <input id="cash-date" className={FIELD_INPUT_CLASS} type="date" value={cashForm.eventDate}
                    onChange={(e) => setCashForm((prev) => ({ ...prev, eventDate: e.target.value }))} required />
                </Field>
                <Field label="方向" htmlFor="cash-direction">
                  <select id="cash-direction" className={FIELD_SELECT_CLASS} value={cashForm.direction}
                    onChange={(e) => setCashForm((prev) => ({ ...prev, direction: e.target.value as PortfolioCashDirection }))}>
                    <option value="in">流入</option>
                    <option value="out">流出</option>
                  </select>
                </Field>
                <Field label="金额" htmlFor="cash-amount">
                  <input id="cash-amount" className={FIELD_INPUT_CLASS} type="number" min="0" step="0.0001" placeholder="必填"
                    value={cashForm.amount} onChange={(e) => setCashForm((prev) => ({ ...prev, amount: e.target.value }))} required />
                </Field>
                <Field label="币种" htmlFor="cash-currency" hint={`默认 ${writableAccount?.baseCurrency || '账户基准币'}`}>
                  <input id="cash-currency" className={FIELD_INPUT_CLASS} placeholder="可选" value={cashForm.currency}
                    onChange={(e) => setCashForm((prev) => ({ ...prev, currency: e.target.value }))} />
                </Field>
                <div className="flex justify-end md:col-span-4">
                  <Button type="submit" variant="primary" disabled={!writableAccountId}>提交资金流水</Button>
                </div>
              </form>
            ) : null}

            {entryType === 'corporate' ? (
              <form className="grid grid-cols-1 gap-4 md:grid-cols-4" onSubmit={handleCorporateSubmit}>
                <Field label="股票代码" htmlFor="corp-symbol">
                  <input id="corp-symbol" className={FIELD_INPUT_CLASS} placeholder="必填" value={corpForm.symbol}
                    onChange={(e) => setCorpForm((prev) => ({ ...prev, symbol: e.target.value }))} required />
                </Field>
                <Field label="生效日期" htmlFor="corp-date">
                  <input id="corp-date" className={FIELD_INPUT_CLASS} type="date" value={corpForm.effectiveDate}
                    onChange={(e) => setCorpForm((prev) => ({ ...prev, effectiveDate: e.target.value }))} required />
                </Field>
                <Field label="类型" htmlFor="corp-type">
                  <select id="corp-type" className={FIELD_SELECT_CLASS} value={corpForm.actionType}
                    onChange={(e) => setCorpForm((prev) => ({ ...prev, actionType: e.target.value as PortfolioCorporateActionType }))}>
                    <option value="cash_dividend">现金分红</option>
                    <option value="split_adjustment">拆并股调整</option>
                  </select>
                </Field>
                {corpForm.actionType === 'cash_dividend' ? (
                  <Field label="每股分红" htmlFor="corp-dividend">
                    <input id="corp-dividend" className={FIELD_INPUT_CLASS} type="number" min="0" step="0.000001" placeholder="必填"
                      value={corpForm.cashDividendPerShare}
                      onChange={(e) => setCorpForm((prev) => ({ ...prev, cashDividendPerShare: e.target.value, splitRatio: '' }))} required />
                  </Field>
                ) : (
                  <Field label="拆并股比例" htmlFor="corp-split">
                    <input id="corp-split" className={FIELD_INPUT_CLASS} type="number" min="0" step="0.000001" placeholder="必填"
                      value={corpForm.splitRatio}
                      onChange={(e) => setCorpForm((prev) => ({ ...prev, splitRatio: e.target.value, cashDividendPerShare: '' }))} required />
                  </Field>
                )}
                <div className="flex justify-end md:col-span-4">
                  <Button type="submit" variant="primary" disabled={!writableAccountId}>提交公司行为</Button>
                </div>
              </form>
            ) : null}
          </Card>
        </div>
      ) : null}

      {activeTab === 'import' ? (
        <div className="space-y-4">
          {writeBlockedHint}
          <Card padding="md" className="max-w-3xl">
            <h2 className="text-[15px] font-semibold text-foreground">券商 CSV 导入</h2>
            <p className="mt-0.5 text-xs text-muted-text">先解析检查，再提交写入。勾选「仅预演」时不会落库。</p>
            {brokerLoadWarning ? <InlineAlert variant="warning" className="mt-4" message={brokerLoadWarning} /> : null}

            <div className="mt-5 grid grid-cols-1 gap-4 md:grid-cols-2">
              <Field label="券商格式" htmlFor="csv-broker">
                <select id="csv-broker" className={FIELD_SELECT_CLASS} value={selectedBroker} onChange={(e) => setSelectedBroker(e.target.value)}>
                  {brokers.length > 0 ? (
                    brokers.map((item) => <option key={item.broker} value={item.broker}>{formatBrokerLabel(item.broker, item.displayName)}</option>)
                  ) : (
                    <option value="huatai">huatai（华泰）</option>
                  )}
                </select>
              </Field>
              <Field label="文件">
                <label className="flex h-9 cursor-pointer items-center gap-2 rounded-lg border border-dashed border-border bg-background px-3 text-[13px] text-secondary-text transition-colors hover:border-primary/40 hover:bg-primary-soft/50">
                  <Upload className="h-3.5 w-3.5 text-muted-text" />
                  <span className="truncate">{csvFile ? csvFile.name : '选择 CSV 文件'}</span>
                  <input type="file" accept=".csv" className="hidden"
                    onChange={(e) => setCsvFile(e.target.files && e.target.files[0] ? e.target.files[0] : null)} />
                </label>
              </Field>
            </div>

            <div className="mt-5 flex flex-col gap-3 border-t border-border pt-4 sm:flex-row sm:items-center sm:justify-between">
              <label htmlFor="csv-dry-run" className="flex items-center gap-2 text-[13px] text-secondary-text">
                <input id="csv-dry-run" type="checkbox" className="h-4 w-4 accent-primary" checked={csvDryRun} onChange={(e) => setCsvDryRun(e.target.checked)} />
                仅预演（不写入）
              </label>
              <div className="flex gap-2">
                <Button variant="secondary" disabled={!csvFile || csvParsing} onClick={() => void handleParseCsv()}>
                  {csvParsing ? '解析中...' : '解析文件'}
                </Button>
                <Button variant="primary" disabled={!csvFile || !writableAccountId || csvCommitting} onClick={() => void handleCommitCsv()}>
                  {csvCommitting ? '提交中...' : '提交导入'}
                </Button>
              </div>
            </div>

            {csvParseResult ? (
              <InlineAlert
                variant={getCsvParseVariant(csvParseResult)}
                title="CSV 解析结果"
                message={`有效 ${csvParseResult.recordCount} 条，跳过 ${csvParseResult.skippedCount} 条，错误 ${csvParseResult.errorCount} 条。`}
                className="mt-4"
              />
            ) : null}
            {csvCommitResult ? (
              <InlineAlert
                variant={getCsvCommitVariant(csvCommitResult, csvDryRun)}
                title={csvDryRun ? 'CSV 预演结果' : 'CSV 提交结果'}
                message={`${csvDryRun ? '预演检查' : '实际写入'}：写入 ${csvCommitResult.insertedCount} 条，重复 ${csvCommitResult.duplicateCount} 条，失败 ${csvCommitResult.failedCount} 条。`}
                className="mt-3"
              />
            ) : null}
          </Card>
        </div>
      ) : null}

      {activeTab === 'events' ? (
        <Card padding="none" className="overflow-hidden">
          <div className="flex flex-col gap-3 border-b border-border px-4 py-3 lg:flex-row lg:items-center lg:justify-between">
            <Tabs
              variant="segmented"
              ariaLabel="流水类型"
              value={eventType}
              onChange={setEventType}
              items={[
                { value: 'trade', label: '交易' },
                { value: 'cash', label: '资金' },
                { value: 'corporate', label: '公司行为' },
              ]}
            />
            <div className="flex flex-wrap items-center gap-2">
              <input aria-label="开始日期" className={cn(FIELD_INPUT_CLASS, 'w-[140px]')} type="date" value={eventDateFrom} onChange={(e) => setEventDateFrom(e.target.value)} />
              <span className="text-xs text-muted-text">至</span>
              <input aria-label="结束日期" className={cn(FIELD_INPUT_CLASS, 'w-[140px]')} type="date" value={eventDateTo} onChange={(e) => setEventDateTo(e.target.value)} />
              {(eventType === 'trade' || eventType === 'corporate') ? (
                <input aria-label="代码筛选" className={cn(FIELD_INPUT_CLASS, 'w-[120px]')} placeholder="代码" value={eventSymbol}
                  onChange={(e) => setEventSymbol(e.target.value)} />
              ) : null}
              {eventType === 'trade' ? (
                <select aria-label="买卖方向" className={cn(FIELD_SELECT_CLASS, 'w-[110px]')} value={eventSide} onChange={(e) => setEventSide(e.target.value as '' | PortfolioSide)}>
                  <option value="">全部方向</option>
                  <option value="buy">买入</option>
                  <option value="sell">卖出</option>
                </select>
              ) : null}
              {eventType === 'cash' ? (
                <select aria-label="资金方向" className={cn(FIELD_SELECT_CLASS, 'w-[110px]')} value={eventDirection}
                  onChange={(e) => setEventDirection(e.target.value as '' | PortfolioCashDirection)}>
                  <option value="">全部方向</option>
                  <option value="in">流入</option>
                  <option value="out">流出</option>
                </select>
              ) : null}
              {eventType === 'corporate' ? (
                <select aria-label="公司行为类型" className={cn(FIELD_SELECT_CLASS, 'w-[130px]')} value={eventActionType}
                  onChange={(e) => setEventActionType(e.target.value as '' | PortfolioCorporateActionType)}>
                  <option value="">全部类型</option>
                  <option value="cash_dividend">现金分红</option>
                  <option value="split_adjustment">拆并股调整</option>
                </select>
              ) : null}
              <Button variant="secondary" size="sm" onClick={() => void loadEvents()} disabled={eventLoading}>
                <RefreshCw className={`h-3.5 w-3.5 ${eventLoading ? 'animate-spin' : ''}`} />
                {eventLoading ? '加载中...' : '刷新'}
              </Button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="ds-table">
              <thead>
                {eventType === 'trade' ? (
                  <tr><th>日期</th><th>方向</th><th>代码</th><th className="ds-table-num">数量</th><th className="ds-table-num">价格</th><th className="w-16" /></tr>
                ) : eventType === 'cash' ? (
                  <tr><th>日期</th><th>方向</th><th className="ds-table-num">金额</th><th>币种</th><th className="w-16" /></tr>
                ) : (
                  <tr><th>生效日期</th><th>类型</th><th>代码</th><th className="w-16" /></tr>
                )}
              </thead>
              <tbody>
                {eventType === 'trade' && tradeEvents.map((item) => (
                  <tr key={`t-${item.id}`}>
                    <td className="tabular-nums">{item.tradeDate}</td>
                    <td><Badge variant={item.side === 'buy' ? 'success' : 'danger'}>{formatSideLabel(item.side)}</Badge></td>
                    <td className="font-mono text-[12px] text-foreground">{item.symbol}</td>
                    <td className="ds-table-num">{item.quantity}</td>
                    <td className="ds-table-num">{item.price}</td>
                    <td className="text-right">
                      {!writeBlocked ? (
                        <Button
                          variant="ghost"
                          size="xsm"
                          onClick={() => openDeleteDialog({
                            eventType: 'trade',
                            id: item.id,
                            message: `确认删除 ${item.tradeDate} 的${formatSideLabel(item.side)}流水 ${item.symbol}（数量 ${item.quantity}，价格 ${item.price}）吗？`,
                          })}
                        >
                          删除
                        </Button>
                      ) : null}
                    </td>
                  </tr>
                ))}
                {eventType === 'cash' && cashEvents.map((item) => (
                  <tr key={`c-${item.id}`}>
                    <td className="tabular-nums">{item.eventDate}</td>
                    <td><Badge variant={item.direction === 'in' ? 'success' : 'default'}>{formatCashDirectionLabel(item.direction)}</Badge></td>
                    <td className="ds-table-num text-foreground">{item.amount}</td>
                    <td>{item.currency}</td>
                    <td className="text-right">
                      {!writeBlocked ? (
                        <Button
                          variant="ghost"
                          size="xsm"
                          onClick={() => openDeleteDialog({
                            eventType: 'cash',
                            id: item.id,
                            message: `确认删除 ${item.eventDate} 的资金流水（${formatCashDirectionLabel(item.direction)} ${item.amount} ${item.currency}）吗？`,
                          })}
                        >
                          删除
                        </Button>
                      ) : null}
                    </td>
                  </tr>
                ))}
                {eventType === 'corporate' && corporateEvents.map((item) => (
                  <tr key={`ca-${item.id}`}>
                    <td className="tabular-nums">{item.effectiveDate}</td>
                    <td>{formatCorporateActionLabel(item.actionType)}</td>
                    <td className="font-mono text-[12px] text-foreground">{item.symbol}</td>
                    <td className="text-right">
                      {!writeBlocked ? (
                        <Button
                          variant="ghost"
                          size="xsm"
                          onClick={() => openDeleteDialog({
                            eventType: 'corporate',
                            id: item.id,
                            message: `确认删除 ${item.effectiveDate} 的公司行为 ${formatCorporateActionLabel(item.actionType)}（${item.symbol}）吗？`,
                          })}
                        >
                          删除
                        </Button>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!eventLoading && currentEventCount === 0 ? (
              <EmptyState
                title="暂无流水"
                description="调整筛选条件，或先录入一笔交易、资金流水或公司行为。"
                className="rounded-none border-none"
              />
            ) : null}
          </div>

          <div className="flex items-center justify-between border-t border-border px-4 py-2.5 text-xs text-muted-text">
            <span>
              {writeBlocked ? '删除仅在单账户视图可用' : `共 ${eventTotal} 条`}
            </span>
            <Pagination currentPage={eventPage} totalPages={totalEventPages} onPageChange={setEventPage} />
          </div>
        </Card>
      ) : null}

      <ConfirmDialog
        isOpen={Boolean(pendingDelete)}
        title="删除错误流水"
        message={pendingDelete?.message || '确认删除这条流水吗？'}
        confirmText={deleteLoading ? '删除中...' : '确认删除'}
        cancelText="取消"
        isDanger
        onConfirm={() => void handleConfirmDelete()}
        onCancel={() => {
          if (!deleteLoading) {
            setPendingDelete(null);
          }
        }}
      />
    </div>
  );
};

export default PortfolioPage;
