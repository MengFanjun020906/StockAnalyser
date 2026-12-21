import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BrainCircuit,
  ChartCandlestick,
  Check,
  ChevronDown,
  Circle,
  History,
  PanelLeftClose,
  PanelLeftOpen,
  Loader2,
  Download,
  Play,
  Plus,
  RotateCcw,
  SlidersHorizontal,
  ArrowUpRight,
  ListFilter,
  ShieldCheck,
  Trash2,
  UserRound,
  Wrench,
} from 'lucide-react';
import Markdown, { type Components } from 'react-markdown';
import './researchReport.css';
import remarkGfm from 'remark-gfm';
import { useNavigate, useParams } from 'react-router-dom';
import {
  agentApi,
  type AgentTraceHistoryItemResponse,
  type AgentTraceRunResponse,
  type AgentTraceThread,
  type AgentTraceThreadRun,
  type AgentTraceToolCall,
} from '../api/agent';
import { portfolioApi } from '../api/portfolio';
import { CandidateDecisionTable, type CandidateDecisionAction, type CandidateDecisionRow, type CandidateDecisionTone } from '../components/candidates/CandidateDecisionTable';
import { TraceStepNav, type TraceNavStep } from '../components/agent/TraceStepNav';
import { TraceVerdictPanel } from '../components/agent/TraceVerdictPanel';
import {
  ApiErrorAlert,
  Button,
  Collapsible,
  Drawer,
  Field,
  FIELD_INPUT_CLASS,
  FIELD_SELECT_CLASS,
  JsonViewer,
  KeyValueList,
  PageHeader,
  Tabs,
  type TabItem,
} from '../components/common';
import { createParsedApiError, getParsedApiError, type ParsedApiError } from '../api/error';
import type { PortfolioAccountItem } from '../types/portfolio';
import { cn } from '../utils/cn';
import { traceActionLabel } from '../utils/traceAction';

/* ═══════════════════════════════════════════════
   Constants & Types
   ═══════════════════════════════════════════════ */

const DEFAULT_PROMPT = '帮我选一下下周可以入手的股票，并说明候选池来源、入池理由、主要风险和等待确认条件。';
const DEFAULT_STOCK_CODE = '';
const HISTORY_CONTENT_PREVIEW_CHARS = 4000;
const TOOL_PREVIEW_RENDER_CHARS = 6000;
const RISK_OPTIONS = [
  { value: 'conservative', label: '保守' },
  { value: 'balanced', label: '均衡' },
  { value: 'aggressive', label: '进取' },
];
const HORIZON_OPTIONS = [
  { value: 'short_term', label: '短线' },
  { value: 'swing', label: '波段' },
  { value: 'medium_term', label: '中线' },
  { value: 'long_term', label: '长线' },
];
const REPORT_INTENT_OPTIONS = [
  { value: 'auto', label: '自动识别' },
  { value: 'qa', label: '金融研究' },
  { value: 'watchlist_scan', label: '选股候选池' },
  { value: 'position_review', label: '持仓诊断' },
  { value: 'entry_analysis', label: '入场分析' },
  { value: 'risk_review', label: '账户风控' },
  { value: 'event_impact', label: '事件影响' },
];
const SINGLE_REPORT_INTENT_VALUES = ['entry_analysis', 'position_review', 'risk_review', 'event_impact'];
const TRACE_INTENT_LABELS: Record<string, string> = {
  watchlist_scan: '候选池',
  entry_analysis: '入场分析',
  position_review: '持仓诊断',
  risk_review: '风险复盘',
  event_impact: '事件影响',
};
type TraceRoute = 'auto' | 'selection' | 'single' | 'research';
const TRACE_ROUTE_OPTIONS: Array<{ value: TraceRoute; label: string; desc: string }> = [
  { value: 'auto', label: '自动识别', desc: '由后端根据问题判断走哪条链路' },
  { value: 'research', label: '金融研究', desc: '按问题查证，支持市场、行业、比较与知识问答' },
  { value: 'selection', label: '选股', desc: '生成候选池，不针对单只股票' },
  { value: 'single', label: '单股询问', desc: '围绕一只股票做入场、持仓或风险分析' },
];
const CANDIDATE_DISCOVERY_OPTIONS = [
  { value: 'thesis_desk_committee', label: '打法席位委员会 (P4)', desc: '当前调试阶段只允许四席位链路：召回层 → 低位启动/动量/质量修复/主题催化 → Regime 分配名额' },
] as const;
const CANDIDATE_DISCOVERY_STORAGE_KEY = 'dsa.candidateDiscoveryMode';
const TRACE_HISTORY_KEY = 'dsa.agentTrace.history.v1';
const TRACE_HISTORY_LIMIT = 30;
const TRACE_SESSION_PREFIX = 'trace-';
const INVESTOR_PROFILE_STORAGE_KEY = 'dsa.agentTrace.investorProfile.v1';
const HISTORY_COLLAPSED_KEY = 'dsa.agentTrace.historyCollapsed.v1';

type InvestorProfile = {
  riskPreference: string;
  tradingHorizon: string;
  maxSinglePositionPct: string;
  maxTotalEquityExposurePct: string;
  maxAcceptableDrawdownPct: string;
  defaultStopLossPct: string;
  investorNotes: string;
};

const DEFAULT_INVESTOR_PROFILE: InvestorProfile = {
  riskPreference: 'balanced',
  tradingHorizon: 'long_term',
  maxSinglePositionPct: '20',
  maxTotalEquityExposurePct: '80',
  maxAcceptableDrawdownPct: '15',
  defaultStopLossPct: '8',
  investorNotes: '偏长期持有，关注回撤控制和分批操作。',
};

const loadInvestorProfile = (): InvestorProfile => {
  if (typeof window === 'undefined') return DEFAULT_INVESTOR_PROFILE;
  try {
    const raw = JSON.parse(window.localStorage.getItem(INVESTOR_PROFILE_STORAGE_KEY) || 'null') as unknown;
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return DEFAULT_INVESTOR_PROFILE;
    const stored = raw as Record<string, unknown>;
    const pick = (key: keyof InvestorProfile): string => (
      typeof stored[key] === 'string' ? stored[key] as string : DEFAULT_INVESTOR_PROFILE[key]
    );
    return {
      riskPreference: pick('riskPreference'),
      tradingHorizon: pick('tradingHorizon'),
      maxSinglePositionPct: pick('maxSinglePositionPct'),
      maxTotalEquityExposurePct: pick('maxTotalEquityExposurePct'),
      maxAcceptableDrawdownPct: pick('maxAcceptableDrawdownPct'),
      defaultStopLossPct: pick('defaultStopLossPct'),
      investorNotes: pick('investorNotes'),
    };
  } catch {
    return DEFAULT_INVESTOR_PROFILE;
  }
};

const saveInvestorProfile = (profile: InvestorProfile) => {
  try {
    window.localStorage.setItem(INVESTOR_PROFILE_STORAGE_KEY, JSON.stringify(profile));
  } catch {
    // Storage can be unavailable (private mode / quota); the profile still applies to this session.
  }
};

const loadHistoryCollapsed = (): boolean => {
  if (typeof window === 'undefined') return false;
  try {
    return window.localStorage.getItem(HISTORY_COLLAPSED_KEY) === '1';
  } catch {
    return false;
  }
};

const saveHistoryCollapsed = (collapsed: boolean) => {
  try {
    window.localStorage.setItem(HISTORY_COLLAPSED_KEY, collapsed ? '1' : '0');
  } catch {
    // Storage can be unavailable (private mode / quota); the toggle still works for this session.
  }
};

type TraceTab = 'verdict' | 'chain' | 'score' | 'report' | 'observability';

const EXAMPLE_PROMPTS: Array<{ route: TraceRoute; title: string; icon: typeof ListFilter; text: string }> = [
  { route: 'selection', title: '筛选候选股', icon: ListFilter, text: '筛选下周值得跟踪的股票，列出入选依据和需要确认的信号。' },
  { route: 'single', title: '分析个股', icon: ChartCandlestick, text: '分析贵州茅台（600519）的估值和走势，哪些信号支持或反对入场？' },
  { route: 'research', title: '研究市场', icon: ShieldCheck, text: '如果人民币持续升值，航空与出口制造行业分别会受到什么影响？' },
];

type TraceStatus = 'idle' | 'loading' | 'running' | 'done' | 'error';
type TraceStreamEvent = Record<string, unknown> & {
  type?: string;
  message?: string;
  tool?: string;
  display_name?: string;
  step?: number;
  success?: boolean;
  duration?: number;
  arguments?: Record<string, unknown>;
  result_preview?: string;
  result_length?: number;
};
type TraceHistoryItem = {
  id: string;
  run_id?: string;
  createdAt: string;
  message: string;
  stockCode: string;
  accountId?: number;
  status: 'success' | 'error';
  route?: Exclude<TraceRoute, 'auto'>;
  result: AgentTraceRunResponse;
  isCompact?: boolean;
};

/* ═══════════════════════════════════════════════
   Helpers
   ═══════════════════════════════════════════════ */

const formatHistoryTime = (value: string): string => {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '--';
  return date.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
};

const formatDuration = (duration?: number): string => {
  if (typeof duration !== 'number' || !Number.isFinite(duration)) return '-';
  return `${duration.toFixed(2)}s`;
};

const toFiniteNumber = (value: unknown): number | null => {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
};

const formatCount = (value: unknown): string => {
  const numberValue = toFiniteNumber(value);
  if (numberValue == null) return '-';
  return Math.round(numberValue).toLocaleString();
};

const formatLatencyMs = (value: unknown): string => {
  const numberValue = toFiniteNumber(value);
  if (numberValue == null) return '-';
  if (numberValue >= 1000) return `${(numberValue / 1000).toFixed(2)}s`;
  return `${numberValue.toFixed(0)}ms`;
};

const formatCost = (value: unknown): string => {
  const numberValue = toFiniteNumber(value);
  if (numberValue == null || numberValue <= 0) return '-';
  return `$${numberValue.toFixed(6)}`;
};

const compositeStatusLabel = (value: unknown): string => {
  const status = String(value || 'unknown');
  if (status === 'ok' || status === 'evaluable') return '可评估';
  if (status === 'partial') return '部分可用';
  if (status === 'not_implemented') return '历史不足';
  if (status === 'not_evaluable') return '暂不可评估';
  if (status === 'insufficient') return '数据不足';
  return status;
};

const formatPercentInput = (value: unknown): string => {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  return String(value);
};

const parseOptionalPercent = (value: string): number | undefined => {
  const normalized = value.trim();
  if (!normalized) return undefined;
  const parsed = Number(normalized);
  if (!Number.isFinite(parsed)) return undefined;
  return Math.min(100, Math.max(0, parsed));
};

const NON_TICKER_WORDS = new Set(['ADR', 'AGENT', 'AI', 'API', 'ATR', 'BOLL', 'BOS', 'CNY', 'CPI', 'CSI',
  'EMA', 'EPS', 'ESG', 'ETF', 'EXECUTE', 'FED', 'FOF', 'GDR', 'GDP', 'HKEX', 'HKD', 'HSI', 'IPO', 'KDJ',
  'LLM', 'LOF', 'MA', 'MACD', 'MSCI', 'N', 'OHLCV', 'PB', 'PE', 'PLAN', 'PMI', 'PPI', 'QDII', 'QFII',
  'REIT', 'ROE', 'RQFII', 'RSI', 'SEC', 'SMA', 'SMC', 'SPAC', 'SSE', 'ST', 'SZSE', 'T', 'USD', 'A']);

const extractStockCodeFromMessage = (message: string): string => {
  const matches = message.match(/(?<![A-Za-z0-9])(?:(?:[Ss][HhZz]|[Bb][Jj])?\d{6}(?:\.(?:[Ss][HhZzSs]|[Bb][Jj]))?|[Hh][Kk]\s?\d{1,5}|\d{1,5}\.[Hh][Kk]|[A-Z]{1,5}(?:\.[A-Z])?)(?![A-Za-z0-9])/g) || [];
  const reserved = NON_TICKER_WORDS;
  const normalize = (value: string) => {
    const text = value.toUpperCase().replace(/\s/g, '');
    const hk = /^(?:HK(\d{1,5})|(\d{1,5})\.HK)$/.exec(text);
    return hk ? 'HK' + (hk[1] || hk[2]).padStart(5, '0') : text.replace(/^(SH|SZ|BJ)(?=\d{6}$)/, '').replace(/\.(SH|SZ|BJ|SS)$/, '');
  };
  const candidate = matches.find((value) => !reserved.has(value.toUpperCase()));
  return candidate ? normalize(candidate) : '';
};

const shouldSendStockCode = (message: string, stockCode: string): boolean => {
  const code = stockCode.trim();
  if (!code) return false;
  const reserved = NON_TICKER_WORDS;
  const normalize = (value: string) => {
    const text = value.toUpperCase().replace(/\s/g, '');
    const hk = /^(?:HK(\d{1,5})|(\d{1,5})\.HK)$/.exec(text);
    return hk ? `HK${(hk[1] || hk[2]).padStart(5, '0')}` : text.replace(/^(SH|SZ|BJ)(?=\d{6}$)/, '').replace(/\.(SH|SZ|BJ|SS)$/, '');
  };
  const matches = message.match(/(?<![A-Za-z0-9])(?:(?:[Ss][HhZz]|[Bb][Jj])?\d{6}(?:\.(?:[Ss][HhZzSs]|[Bb][Jj]))?|[Hh][Kk]\s?\d{1,5}|\d{1,5}\.[Hh][Kk]|[A-Z]{1,5}(?:\.[A-Z])?)(?![A-Za-z0-9])/g) || [];
  const symbols = [...new Set(matches.filter((value) => !reserved.has(value)).map(normalize))];
  return symbols.length !== 1 || symbols[0] === normalize(code);
};

const toStringList = (value: unknown): string[] => {
  if (!value) return [];
  if (Array.isArray(value)) return value.map((item) => String(item)).filter(Boolean);
  if (typeof value === 'string') return value ? [value] : [];
  return [String(value)];
};

const APPENDIX_SEPARATOR = '<!-- APPENDIX_SEPARATOR -->';
const APPENDIX_HEADING_RE = /\n##\s+附录[一二三四五六七八九十]+[、，]|$/;

const splitReportContent = (content: string): { main: string; appendix: string } => {
  if (!content) return { main: '', appendix: '' };
  if (content.includes(APPENDIX_SEPARATOR)) {
    const [main, ...rest] = content.split(APPENDIX_SEPARATOR);
    return { main: main.trimEnd(), appendix: rest.join(APPENDIX_SEPARATOR).trim() };
  }
  const match = APPENDIX_HEADING_RE.exec(content);
  if (match && match.index > 0 && match.index < content.length) {
    return { main: content.slice(0, match.index).trimEnd(), appendix: content.slice(match.index).trim() };
  }
  return { main: content, appendix: '' };
};

const sanitizeMarkdownFileNamePart = (value: string): string => value
  .trim()
  .replace(/\s+/g, '-')
  .replace(/[^a-zA-Z0-9._-]+/g, '-')
  .replace(/-+/g, '-')
  .replace(/^-+|-+$/g, '');

const buildTraceMarkdownFileName = (result: AgentTraceRunResponse): string => {
  const sessionPart = sanitizeMarkdownFileNamePart(result.session_id || 'trace');
  const datePart = new Date().toISOString().slice(0, 10);
  return `agent-trace-${sessionPart}-${datePart}.md`;
};

const downloadMarkdownReport = (result: AgentTraceRunResponse): void => {
  if (!result.content) return;
  const blob = new Blob([result.content], { type: 'text/markdown;charset=utf-8' });
  const url = window.URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = buildTraceMarkdownFileName(result);
  anchor.rel = 'noopener noreferrer';
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  window.URL.revokeObjectURL(url);
};

const toRecordList = (value: unknown): Record<string, unknown>[] => {
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object' && !Array.isArray(item));
};

const asRecord = (value: unknown): Record<string, unknown> | null => (
  value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : null
);

const normalizeSeedDateForUrl = (value?: string | null): string => {
  const text = String(value || '').trim();
  const compact = /^(\d{4})(\d{2})(\d{2})$/.exec(text);
  if (compact) return `${compact[1]}-${compact[2]}-${compact[3]}`;
  return text;
};

const createEmptyTraceResult = (): AgentTraceRunResponse => ({
  success: false, session_id: '', content: '', error: null,
  total_steps: 0, total_tokens: 0, provider: '', model: '', mode: 'planning_execute',
  events: [], tool_calls: [], planner: null, agent_user_context: null,
  context_summary: null, report_quality: null, debate: null, stock_selection: null, composite_verdict: null, risk_gate: null, artifact_dir: null,
  dimension_evidence: null, llm_telemetry: null, judge_sanity: null, runtime_config: null,
});

const eventToToolCall = (event: TraceStreamEvent): AgentTraceToolCall => ({
  step: typeof event.step === 'number' ? event.step : 0,
  tool: String(event.tool || ''),
  arguments: event.arguments || {},
  success: event.success === true,
  duration: typeof event.duration === 'number' ? event.duration : undefined,
  result_length: typeof event.result_length === 'number' ? event.result_length : undefined,
  result_preview: typeof event.result_preview === 'string' ? event.result_preview : undefined,
  result_json: event.result_json,
  cached: typeof event.cached === 'boolean' ? event.cached : undefined,
  timeout: typeof event.timeout === 'boolean' ? event.timeout : undefined,
});

const eventToTraceEvent = (event: TraceStreamEvent): AgentTraceRunResponse['events'][number] => ({
  ...event,
  type: event.type || 'unknown',
  success: event.success === true ? true : event.success === false ? false : undefined,
});

const mergeSelectionProgress = (
  stockSelection: Record<string, unknown> | null | undefined,
  event: TraceStreamEvent,
): Record<string, unknown> | null | undefined => {
  const type = String(event.type || '');
  if (type.startsWith('selection_') && type !== 'selection_expert_graph_done') {
    const payload = asRecord(event.payload);
    const existing = normalizeStockSelectionPayload(stockSelection) || {};
    const selectionContext = asRecord(existing.selection_context) || {};
    const stages = asRecord(selectionContext.stages) || {};
    const stageName = selectionStageNameFromEvent(type, payload);
    return {
      ...existing,
      enabled: existing.enabled ?? true,
      selection_context: {
        ...selectionContext,
        stages: stageName && payload ? { ...stages, [stageName]: payload } : stages,
      },
    };
  }
  if (type !== 'selection_expert_graph_done') return stockSelection;
  const payload = asRecord(event.payload) || {};
  const mode = String(payload.orchestration_mode || 'expert_graph');
  const existing = normalizeStockSelectionPayload(stockSelection) || {};
  const finalReport = asRecord(existing.final_report_json) || {};
  const selectionContext = asRecord(existing.selection_context) || {};
  return {
    ...existing,
    enabled: existing.enabled ?? true,
    final_report_json: {
      ...finalReport,
      orchestration_mode: finalReport.orchestration_mode || mode,
      expert_state: finalReport.expert_state || payload.expert_state || null,
    },
    selection_context: {
      ...selectionContext,
      orchestration_mode: selectionContext.orchestration_mode || mode,
      expert_state: selectionContext.expert_state || payload.expert_state || null,
    },
  };
};

const selectionStageNameFromEvent = (
  type: string,
  payload: Record<string, unknown> | null,
): string | null => {
  const explicitStage = typeof payload?.stage === 'string' ? payload.stage : '';
  if (explicitStage && !explicitStage.startsWith('selection_')) return explicitStage;
  const mapping: Record<string, string> = {
    selection_candidate_discovery_done: 'candidate_discovery',
    selection_balanced_candidate_evidence_done: 'balanced_candidate_evidence',
    selection_candidate_screening_done: 'candidate_screening',
    selection_deep_dive_done: 'single_stock_deep_dive',
    selection_meta_orchestrator_done: 'meta_orchestrator',
    selection_pricing_agent_done: 'pricing_agent',
    selection_allocation_done: 'portfolio_allocation',
    selection_adversarial_done: 'adversarial_review',
    selection_judge_done: 'judge_decision',
  };
  return mapping[type] || null;
};

const looksLikeFinalReport = (value: Record<string, unknown>): boolean => (
  Boolean(value.orchestration_mode || value.expert_state || value.selection_context || value.candidate_discovery)
);

const normalizeStockSelectionPayload = (
  value: Record<string, unknown> | null | undefined,
): Record<string, unknown> | null => {
  const record = asRecord(value);
  if (!record) return null;
  if (asRecord(record.final_report_json)) return record;
  if (!looksLikeFinalReport(record)) return record;
  return {
    enabled: record.enabled ?? true,
    success: record.success ?? true,
    ...record,
    final_report_json: record,
    selection_context: asRecord(record.selection_context) || {},
  };
};

const getStockSelectionMode = (stockSelection: Record<string, unknown> | null): string => {
  const normalized = normalizeStockSelectionPayload(stockSelection);
  const finalReport = asRecord(normalized?.final_report_json) || {};
  const selCtx = asRecord(normalized?.selection_context) || {};
  return String(finalReport.orchestration_mode || selCtx.orchestration_mode || 'legacy');
};

const mergeStockSelectionResult = (
  existingValue: Record<string, unknown> | null | undefined,
  incomingValue: Record<string, unknown> | null | undefined,
): Record<string, unknown> | null | undefined => {
  const existing = normalizeStockSelectionPayload(existingValue);
  const incoming = normalizeStockSelectionPayload(incomingValue);
  if (!incoming) return existing;
  if (!existing) return incoming;

  const existingMode = getStockSelectionMode(existing);
  const incomingMode = getStockSelectionMode(incoming);
  const existingExpertState = extractExpertState(existing);
  const incomingExpertState = extractExpertState(incoming);

  if (existingMode === 'expert_graph' && incomingMode !== 'expert_graph' && !incomingExpertState) {
    return {
      ...incoming,
      final_report_json: {
        ...(asRecord(incoming.final_report_json) || {}),
        orchestration_mode: 'expert_graph',
        expert_state: existingExpertState || (asRecord(incoming.final_report_json) || {}).expert_state || null,
      },
      selection_context: {
        ...(asRecord(incoming.selection_context) || {}),
        orchestration_mode: 'expert_graph',
        expert_state: existingExpertState || (asRecord(incoming.selection_context) || {}).expert_state || null,
      },
    };
  }

  if (existingMode === 'expert_graph' && incomingMode === 'expert_graph' && existingExpertState && !incomingExpertState) {
    return {
      ...incoming,
      final_report_json: {
        ...(asRecord(incoming.final_report_json) || {}),
        expert_state: existingExpertState,
      },
      selection_context: {
        ...(asRecord(incoming.selection_context) || {}),
        expert_state: existingExpertState,
      },
    };
  }

  return incoming;
};

const loadTraceHistory = (): TraceHistoryItem[] => {
  try {
    const raw = window.localStorage.getItem(TRACE_HISTORY_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.slice(0, TRACE_HISTORY_LIMIT).map(compactTraceHistoryItem) as TraceHistoryItem[]
      : [];
  } catch { return []; }
};

const saveTraceHistory = (items: TraceHistoryItem[]) => {
  const compactItems = items.slice(0, TRACE_HISTORY_LIMIT).map(compactTraceHistoryItem);
  try {
    window.localStorage.setItem(TRACE_HISTORY_KEY, JSON.stringify(compactItems));
  } catch (error) {
    try {
      window.localStorage.setItem(TRACE_HISTORY_KEY, JSON.stringify(compactItems.slice(0, 1)));
    } catch {
      // History is only a convenience index. Ignore quota/security errors so the trace page keeps rendering.
    }
    if (import.meta.env.DEV) {
      console.warn('Agent Trace history save skipped:', error);
    }
  }
};

const persistTraceHistory = (items: TraceHistoryItem[], next: TraceHistoryItem): TraceHistoryItem[] => {
  const compactNext = compactTraceHistoryItem(next);
  const merged = [compactNext, ...items.map(compactTraceHistoryItem).filter((item) => item.id !== compactNext.id)].slice(0, TRACE_HISTORY_LIMIT);
  saveTraceHistory(merged);
  return merged;
};

const traceHistoryTimestamp = (item: TraceHistoryItem): number => {
  const timestamp = new Date(item.createdAt).getTime();
  return Number.isFinite(timestamp) ? timestamp : 0;
};

const toTraceHistoryItem = (item: AgentTraceHistoryItemResponse): TraceHistoryItem => ({
  ...item,
  accountId: item.accountId ?? undefined,
});

const mergeTraceHistory = (
  localItems: TraceHistoryItem[],
  serverItems: AgentTraceHistoryItemResponse[],
): TraceHistoryItem[] => {
  const byId = new Map<string, TraceHistoryItem>();
  // Server artifacts win over the browser index so stale localStorage entries
  // cannot hide a run that still exists on disk.
  [...serverItems.map(toTraceHistoryItem), ...localItems].forEach((item) => {
    if (!item.id || byId.has(item.id)) return;
    byId.set(item.id, item);
  });
  return [...byId.values()]
    .sort((a, b) => traceHistoryTimestamp(b) - traceHistoryTimestamp(a))
    .slice(0, TRACE_HISTORY_LIMIT)
    .map(compactTraceHistoryItem);
};

const compactTraceHistoryItem = (item: TraceHistoryItem): TraceHistoryItem => {
  const result = item.result || createEmptyTraceResult();
  const finalReport = asRecord(result.stock_selection?.final_report_json) || {};
  const selectionContext = asRecord(result.stock_selection?.selection_context) || {};
  const compactStockSelection = result.stock_selection ? {
    enabled: result.stock_selection.enabled ?? true,
    success: result.stock_selection.success ?? result.success,
    final_report_json: {
      orchestration_mode: finalReport.orchestration_mode,
    },
    selection_context: {
      orchestration_mode: selectionContext.orchestration_mode,
    },
  } : null;

  return {
    ...item,
    route: item.route || inferTraceRoute(result, item.stockCode),
    isCompact: true,
    result: {
      ...createEmptyTraceResult(),
      success: result.success,
      session_id: result.session_id || item.id,
      content: truncateText(result.content || '', HISTORY_CONTENT_PREVIEW_CHARS),
      error: result.error ?? null,
      total_steps: result.total_steps || 0,
      total_tokens: result.total_tokens || 0,
      provider: result.provider || '',
      model: result.model || '',
      mode: result.mode || 'planning_execute',
      events: [],
      tool_calls: [],
      planner: result.planner ? { intent: result.planner.intent, primary_symbol: result.planner.primary_symbol } : null,
      agent_user_context: null,
      context_summary: result.context_summary ? {
        account_count: result.context_summary.account_count,
        position_count: result.context_summary.position_count,
        investor: asRecord(result.context_summary.investor),
      } : null,
      report_quality: result.report_quality ? { status: result.report_quality.status, source: result.report_quality.source,
        review_status: result.report_quality.review_status, review_missing: result.report_quality.review_missing } : null,
      debate: null,
      stock_selection: compactStockSelection,
      risk_gate: null,
      llm_telemetry: null,
      judge_sanity: null,
      artifact_dir: result.artifact_dir || null,
      runtime_config: result.runtime_config || null,
    },
  };
};

const shouldLoadFullTraceFromBackend = (item: TraceHistoryItem | undefined): boolean => (
  Boolean(item?.isCompact && item.result?.artifact_dir && item.result?.session_id)
);

const traceRunIdFromArtifactDir = (artifactDir: string | null | undefined): string => {
  const raw = String(artifactDir || '').trim();
  if (!raw) return '';
  return raw.split(/[\\/]/).filter(Boolean).pop() || '';
};

const truncateText = (value: string, maxChars: number): string => {
  if (!value || value.length <= maxChars) return value;
  return `${value.slice(0, maxChars)}\n\n...[已截断 ${value.length - maxChars} 字，完整内容请从后端 Trace artifact 读取]`;
};

const normalizeTraceSessionId = (value: string | undefined | null): string => {
  const raw = String(value || '').trim();
  if (!raw) return '';
  return raw.startsWith(TRACE_SESSION_PREFIX) ? raw : `${TRACE_SESSION_PREFIX}${raw}`;
};

const createTraceSessionId = (): string => {
  const random =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID().replace(/-/g, '')
      : `${Date.now().toString(16)}${Math.random().toString(16).slice(2)}`;
  return `${TRACE_SESSION_PREFIX}${random}`;
};

const DIMENSION_LABELS: Record<string, string> = {
  account_risk: '账户风险', technical: '技术面', capital_flow: '资金面',
  news_event: '消息面', fundamental: '基本面', data_quality: '数据质量',
  chip_distribution: '筹码面', market_state: '市场状态',
};

type CandidateReasonDimension = {
  dimension: string;
  label: string;
  detail: string;
};

type SectorFlowDisplay = {
  status?: string;
  state?: string;
  score?: number;
  scorePartial?: boolean;
  asOfDate?: string;
  bkCode?: string;
  bkName?: string;
  industryKey?: string;
  mappingMethod?: string;
  mappingConfidence?: string;
  windowDays?: number;
  sampleDays?: number;
  unit?: string;
  netInflowSum?: number;
  mainInflowPctAvg?: number;
  positiveInflowDays?: number;
  latestNetInflow?: number;
  inflowAcceleration?: number;
  largeOrderPositiveDays?: number;
  sectorReturnWindow?: number;
  composite?: number;
  overheatPenalty?: number;
  overheatStatus?: string;
  missingReason?: string;
  qualityNotes?: string[];
};

type DisplayCandidate = {
  code: string;
  name: string;
  source: string;
  recallSources: string[];
  candidateExperts: string[];
  candidateDimensions: string[];
  strategies: string[];
  tags: string[];
  reason: string;
  score?: number;
  scoreKind?: string;
  scoreLabel?: string;
  scoreNote?: string;
  latestDate: string;
  metrics: Record<string, unknown>;
  reasonDimensions: CandidateReasonDimension[];
  lifecycleStatus: string;
  consensusBonus?: number;
  mixedEvidence: boolean;
  setupType?: string;
  primaryDesk?: string;
  stance?: string;
  desks: string[];
  multiDeskConviction: boolean;
  conflictFlags: string[];
  sectorFlow?: SectorFlowDisplay;
};

type CandidateDimensionGroup = {
  dimension: string;
  label: string;
  candidates: Array<{
    candidate: DisplayCandidate;
    details: string[];
  }>;
};

type CandidateExpertPacketDisplay = {
  expert: string;
  dimension: string;
  label: string;
  dimensionLabel: string;
  status: string;
  count: number;
  themeCount: number;
  freshness: string;
  asOf: string;
  sourceChain: Record<string, unknown>[];
  diagnostics: Record<string, unknown>[];
  warnings: string[];
  errors: string[];
  required: boolean;
  directStockCandidate: boolean;
  goal: string;
};

type SeedPoolPreviewItem = {
  code: string;
  name: string;
  source: string;
  hint: string;
  sourceDiagnostics?: Record<string, unknown>;
  freshness: string;
  triggerSignals: string[];
};

type SeedPoolDisplay = {
  seedDate?: string;
  seedCount: number;
  totalLimit?: number;
  sourceCounts: Record<string, number>;
  dimensionCounts: Record<string, number>;
  preview: SeedPoolPreviewItem[];
};

type ThesisDeskPacketDisplay = {
  expert: string;
  label: string;
  status: string;
  seedCount: number;
  acceptedCount: number;
  rejectedCount: number;
  elapsedMs?: number;
  candidates: Array<{
    code: string;
    name: string;
    stance: string;
    setupType: string;
    reason: string;
    confidence?: number;
  }>;
  rejected: Array<{ code: string; name: string; reason: string }>;
  diagnostics: string[];
  errors: string[];
  reason: string;
  toolCallCount: number;
  perSeedPackets: Array<{
    code: string;
    name: string;
    status: string;
    elapsedMs?: number;
    candidateCount: number;
    rejectedCount: number;
    toolCallCount: number;
    errors: string[];
    diagnostics: string[];
    reason: string;
  }>;
};

type CandidateThemeDisplay = {
  theme: string;
  eventTitle: string;
  status: string;
  reason: string;
  confidence?: number;
};

type CandidateCapacityDisplay = {
  maxCandidatesToDeepDive?: number;
  minPerExpert?: number;
  maxPerExpert?: number;
  maxThemeWatchItems?: number;
  softQuotas?: Record<string, { min?: number; max?: number }>;
};

type CandidateQualityDisplay = {
  candidateCount: number;
  hardStrategyTrunkMissing: boolean;
  hardExclusionCount: number;
  fallbackCount: number;
  multiSourceCount: number;
  dimensionCounts: Record<string, number>;
  sourceCounts: Record<string, number>;
  lifecycleCounts: Record<string, number>;
};

type CandidateHardExclusionDisplay = {
  excludedCount: number;
  reasonCounts: Record<string, number>;
  examples: Array<{ code: string; name: string; reason: string; source?: string }>;
  policy: Record<string, unknown>;
};

type EventImpactWatch = {
  eventId: string;
  title: string;
  snippet: string;
  eventType: string;
  maturity: string;
  impactVariables: string[];
  watchThemes: string[];
  validationWindowDays?: number;
  source: string;
  url: string;
  publishedDate: string;
  validationMatches: Array<{
    theme: string;
    status: string;
    resultCount: number;
    titles: string[];
  }>;
};

const STRATEGY_LABELS: Record<string, string> = {
  ma_volume: '均线放量突破',
  turtle_trade: '海龟突破',
  high_tight_flag: '高窄旗形',
  limit_up_shakeout: '涨停洗盘',
  uptrend_limit_down: '上升趋势跌停错杀',
  rps_breakout: 'RPS 强势突破',
  volume_breakout: '放量突破',
  capital_heat: '资金热度',
  quality_value: '质量价值',
  shrink_pullback: '缩量回踩',
  balanced_alpha: '均衡 Alpha',
  dual_low: '双低价值',
  momentum_quality: '动量质量',
  oversold_reversal: '超跌反转',
  hot_sector: '强势板块',
  breakout: '突破',
  rps: 'RPS 强势',
  momentum: '动量',
  relative_strength: '相对强势',
  liquidity: '流动性',
  consolidation: '平台整理',
  volume_shrink: '缩量',
};

const SOURCE_LABEL_PREFIXES: Array<[string, string]> = [
  ['alphasift:', 'AlphaSift 多因子'],
  ['sequoia:', 'Sequoia 形态'],
  ['event_impact:', '事件影响链'],
  ['news_momentum:', '消息面动量'],
  ['news_sentiment:', '新闻情绪热点'],
  ['akshare:industry:', '强势行业板块'],
  ['akshare:concept:', '强势概念板块'],
  ['fallback_seed_pool', '固定兜底观察池'],
  ['user_seed', '用户输入'],
];

const DESK_LABELS: Record<string, string> = {
  early_turn_desk: '低位启动席',
  momentum_desk: '动量席',
  quality_repair_desk: '质量修复席',
  theme_catalyst_desk: '主题催化席',
};

const SETUP_TYPE_LABELS: Record<string, string> = {
  trend_continuation: '趋势延续',
  early_turn: '低位启动',
  theme_follow: '题材跟随',
  theme_catalyst: '主题催化',
  quality_repair: '质量修复',
  capital_momentum: '资金动量',
  unknown: '未分类',
};

const STANCE_LABELS: Record<string, string> = {
  support: '支持',
  watch: '观察',
  neutral: '中性',
  oppose: '反对',
  invalid: '无效',
};

const deskLabel = (key: string): string => DESK_LABELS[key] || key;
const setupTypeLabel = (key: string): string => SETUP_TYPE_LABELS[key] || key;
const stanceLabel = (key: string): string => STANCE_LABELS[key] || key;

const CANDIDATE_EXPERT_LABELS: Record<string, string> = {
  strategy_factor_expert: 'AlphaSift 策略多因子专家',
  technical_candidate_expert: 'Sequoia 技术形态专家',
  sector_theme_expert: '板块主题专家',
  capital_flow_expert: '资金发现专家',
  news_event_expert: '消息事件专家',
  sentiment_theme_expert: '情绪/宏观专家',
  fundamental_expert: '基本面发现专家',
  early_turn_desk: '低位启动席',
  momentum_desk: '动量席',
  quality_repair_desk: '质量修复席',
  theme_catalyst_desk: '主题催化席',
};

const CANDIDATE_EXPERT_META: Record<string, { goal: string; required: boolean; directStockCandidate: boolean }> = {
  strategy_factor_expert: { goal: 'YAML 多策略硬筛', required: true, directStockCandidate: true },
  technical_candidate_expert: { goal: '技术形态/突破/RPS', required: true, directStockCandidate: true },
  capital_flow_expert: { goal: '主力、龙虎榜、两融、板块资金', required: true, directStockCandidate: true },
  fundamental_expert: { goal: '成长、质量、估值、安全边际', required: true, directStockCandidate: true },
  sector_theme_expert: { goal: '强势板块扩散到个股', required: false, directStockCandidate: true },
  news_event_expert: { goal: '公司级硬事件', required: false, directStockCandidate: true },
  sentiment_theme_expert: { goal: '主题观察和验证线索', required: false, directStockCandidate: false },
  early_turn_desk: { goal: '低位区间、资金回补、拐点启动', required: true, directStockCandidate: true },
  momentum_desk: { goal: '趋势延续、放量突破、强势动量', required: true, directStockCandidate: true },
  quality_repair_desk: { goal: '基本面质量、低估修复、困境反转', required: true, directStockCandidate: true },
  theme_catalyst_desk: { goal: '日报主题、业务匹配、板块资金验证', required: true, directStockCandidate: true },
};

const DIMENSION_GROUP_LABELS: Record<string, string> = {
  strategy: '策略候选',
  technical: '技术面候选',
  capital: '资金面候选',
  sentiment: '情绪/热点候选',
  message: '消息面候选',
  fundamental: '基本面候选',
  market_regime: '市场环境约束',
  portfolio_risk: '组合风控约束',
  fallback: '兜底观察池',
  other: '其他候选',
};

const DIMENSION_GROUP_ORDER = ['strategy', 'technical', 'capital', 'sentiment', 'message', 'fundamental', 'market_regime', 'portfolio_risk', 'fallback', 'other'];

const displayStrategyName = (name: string): string => STRATEGY_LABELS[name] || name;

const displayCandidateExpertName = (expert: string): string => (
  CANDIDATE_EXPERT_LABELS[expert] || expert.replace(/_/g, ' ')
);

const displaySourceName = (source: string): string => {
  if (source === 'thesis_desk_committee') return '策略委员会';
  if (source === 'alphasift:multi_strategy') return 'AlphaSift 多策略共振';
  if (source === 'sequoia:multi_strategy') return 'Sequoia 多策略共振';
  if (source === 'expert_graph_discovery') return '多专家候选发现';
  if (source === 'multi_expert_recall') return '多专家候选共振';
  if (source.startsWith('candidate_expert:')) {
    return displayCandidateExpertName(source.slice('candidate_expert:'.length));
  }
  for (const [prefix, label] of SOURCE_LABEL_PREFIXES) {
    if (source === prefix || source.startsWith(prefix)) {
      const suffix = source.slice(prefix.length);
      if (suffix === 'multi_strategy') return `${label}：多策略共振`;
      return suffix ? `${label}：${suffix}` : label;
    }
  }
  if (source === 'multi_recall') return '多路召回';
  return source;
};

const STAGE_LABELS: Record<string, string> = {
  candidate_discovery: '候选发现',
  balanced_candidate_evidence: '候选证据均衡',
  candidate_screening: '候选初筛',
  single_stock_deep_dive: '个股深度分析',
  deterministic_scoring: '确定性评分',
  meta_orchestrator: '总调度',
  pricing_agent: '定价分析',
  portfolio_allocation: '组合配置',
  adversarial_review: '对抗复核',
  judge_decision: '裁决决策',
  symbol_regime_probability: '个股状态概率',
};

const TOOL_NAME_LABELS: Record<string, string> = {
  detect_market_regime: '市场状态识别',
  get_sector_rankings: '板块排行',
  get_market_indices: '市场指数',
  get_market_stats: '涨跌家数',
  get_market_capital_flow: '市场资金流',
  get_northbound_capital_flow: '北向资金',
  get_margin_trading_summary: '两融数据',
  get_stock_data: '个股行情',
  get_stock_quote: '个股报价',
  get_realtime_quote: '实时行情',
  analyze_trend: '趋势分析',
  analyze_technical: '技术分析',
  get_capital_flow: '个股资金流',
  get_stock_news: '个股新闻',
  search_news: '新闻检索',
  get_financial_data: '财务数据',
};

const displayStageName = (stage: string): string => STAGE_LABELS[stage] || stage.replace(/_/g, ' ');
const displayToolName = (tool: string): string => TOOL_NAME_LABELS[tool] || tool;

const displayReasonText = (reason: string): string => {
  let text = reason;
  Object.entries(STRATEGY_LABELS).forEach(([raw, label]) => {
    text = text.replaceAll(raw, label);
  });
  text = text.replaceAll('market_regime', '市场环境');
  text = text.replaceAll('technical', '技术结构');
  text = text.replaceAll('capital_chip', '资金筹码');
  text = text.replaceAll('news_sentiment', '消息情绪');
  text = text.replaceAll('fundamental', '基本面');
  text = text.replaceAll('portfolio_risk', '组合风控');
  text = text.replaceAll('detect_market_regime/get_sector_rankings', '市场状态/板块排行工具');
  text = text.replaceAll('analyze_trend', '趋势分析工具');
  text = text.replaceAll('get_capital_flow', '资金流工具');
  return text;
};

const MARKET_REGIME_ENUM_LABELS: Record<string, string> = {
  trending_up: '上行趋势',
  bull_volatile: '高波动上涨',
  trending_down: '下行趋势',
  range_bound: '震荡市',
  high_volatility: '高波动',
  risk_off: '避险',
  panic: '恐慌',
  extreme_greed: '极度贪婪',
  extreme_fear: '极度恐惧',
  greed: '贪婪',
  fear: '恐惧',
  neutral: '中性',
  very_low: '极低波动',
  elevated: '波动抬升',
  high_vol: '高波动',
  extreme: '极端波动',
  compressing: '收敛',
  expanding: '放大',
  accumulation: '吸筹',
  distribution: '派发',
  markup: '上升推进',
  markdown: '下跌推进',
  medium_high: '中高',
  unknown: '未知',
};

/** 仅替换 JSON 中被引号包裹的枚举值，避免误伤字段名和普通文本。 */
const localizeMarketRegimeEnums = (text: string): string => {
  let output = text;
  Object.keys(MARKET_REGIME_ENUM_LABELS)
    .sort((a, b) => b.length - a.length)
    .forEach((raw) => {
      output = output.replaceAll(`"${raw}"`, `"${MARKET_REGIME_ENUM_LABELS[raw]}"`);
    });
  return output;
};

const STRATEGY_ONLY_TAGS = new Set(['breakout', 'rps', 'momentum', 'relative_strength', 'liquidity', 'ma_cross']);

const isStrategySummaryReason = (reason: string): boolean => {
  const text = reason.trim();
  return text.includes('多策略共振') || text.includes('多路召回共振') || text.includes('策略入池');
};

const strategySourceDetail = (sources: string[], labels: string[]): string => {
  const suffix = labels.length ? `：${labels.join('、')}` : '';
  if (sources.some((s) => s.startsWith('alphasift:'))) return `AlphaSift YAML 多因子策略入池${suffix}`;
  if (sources.some((s) => s.startsWith('sequoia:'))) return `Sequoia 形态/动量策略入池${suffix}`;
  return labels.length ? `命中策略：${labels.join('、')}` : '';
};

const formatMetricValue = (value: unknown): string => {
  if (typeof value !== 'number' || !Number.isFinite(value)) return String(value ?? '');
  if (Math.abs(value) >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿`;
  if (Math.abs(value) >= 10_000) return `${(value / 10_000).toFixed(2)}万`;
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
};

const formatMetricWithSuffix = (value: unknown, suffix = ''): string => {
  if (value == null || value === '') return '';
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return `${num.toLocaleString(undefined, { maximumFractionDigits: 2 })}${suffix}`;
};

const fundamentalMetricBadges = (candidate: DisplayCandidate): string[] => {
  const metrics = candidate.metrics || {};
  return [
    ['ROE', metrics.roe, '%'],
    ['营收增速', metrics.revenue_growth ?? metrics.revenueGrowth, '%'],
    ['利润增速', metrics.profit_growth ?? metrics.profitGrowth, '%'],
    ['现金流/利润', metrics.operating_cashflow_ratio ?? metrics.operatingCashflowRatio, '%'],
    ['PE', metrics.pe_ttm ?? metrics.peTtm, ''],
    ['PB', metrics.pb, ''],
  ]
    .map(([label, value, suffix]) => {
      const formatted = formatMetricWithSuffix(value, String(suffix));
      return formatted ? `${label} ${formatted}` : '';
    })
    .filter(Boolean);
};

const technicalMetricBadges = (candidate: DisplayCandidate): string[] => {
  const metrics = candidate.metrics || {};
  const macdRaw = String(metrics.macd_status || '').trim();
  const macd = macdRaw
    ? ({ bullish: 'MACD 多头', bearish: 'MACD 空头', neutral: 'MACD 中性' } as Record<string, string>)[macdRaw] || `MACD ${macdRaw}`
    : '';
  const rsiValue = formatMetricWithSuffix(metrics.rsi_value, '');
  const rsiRaw = String(metrics.rsi_status || '').trim();
  const rsi = rsiValue
    ? `RSI ${rsiValue}${rsiRaw === 'overbought' ? ' / 超买' : rsiRaw === 'oversold' ? ' / 超卖' : ''}`
    : '';
  const bollRaw = String(metrics.boll_position || '').trim();
  const boll = bollRaw
    ? ({
      above_upper: '布林上轨外',
      upper_half: '布林中上轨',
      lower_half: '布林中下轨',
      below_lower: '布林下轨外',
    } as Record<string, string>)[bollRaw] || `布林 ${bollRaw}`
    : '';
  return [
    ['MA5', metrics.ma5, ''],
    ['MA20', metrics.ma20, ''],
    ['MA60', metrics.ma60, ''],
    ['量比', metrics.volume_ratio, ''],
    ['RPS', metrics.rps, ''],
  ]
    .map(([label, value, suffix]) => {
      const formatted = formatMetricWithSuffix(value, String(suffix));
      return formatted ? `${label} ${formatted}` : '';
    })
    .concat([macd, rsi, boll].filter(Boolean))
    .filter(Boolean);
};

const dimensionTone = (dimension: string): string => {
  if (dimension === 'strategy') return 'border-cyan/25 bg-cyan/10 text-cyan';
  if (dimension === 'technical') return 'border-success/25 bg-success/10 text-success';
  if (dimension === 'capital') return 'border-warning/25 bg-warning/10 text-warning';
  if (dimension === 'sentiment') return 'border-purple/25 bg-purple/10 text-purple';
  if (dimension === 'message') return 'border-cyan/25 bg-cyan/10 text-cyan';
  if (dimension === 'fundamental') return 'border-border/60 bg-surface-2 text-secondary-text';
  if (dimension === 'market_regime') return 'border-danger/25 bg-danger/10 text-danger';
  if (dimension === 'portfolio_risk') return 'border-border/60 bg-surface-2 text-secondary-text';
  return 'border-border/60 bg-surface-2 text-muted-text';
};

const displayEventMaturity = (maturity: string): string => {
  const mapping: Record<string, string> = {
    breaking: '突发观察',
    developing: '等待验证',
    confirmed: '已验证',
  };
  return mapping[maturity] || maturity || '未知';
};

const displayLifecycleStatus = (status: string): string => {
  const mapping: Record<string, string> = {
    new: '新进入',
    active: '持续有效',
    watching: '观察中',
    decayed: '已降权',
    removed: '已移出',
  };
  return mapping[status] || status || '未知';
};

const displayCandidateAction = (action: string): { label: string; tone: CandidateDecisionTone } => {
  const mapping: Record<string, { label: string; tone: CandidateDecisionTone }> = {
    open: { label: '可小仓试探', tone: 'success' },
    add: { label: '可加仓', tone: 'success' },
    hold: { label: '继续持有', tone: 'info' },
    wait: { label: '等待确认', tone: 'warning' },
    monitor: { label: '观察跟踪', tone: 'info' },
    reject: { label: '暂不纳入', tone: 'danger' },
    reduce: { label: '减仓', tone: 'warning' },
    take_profit: { label: '止盈观察', tone: 'warning' },
    stop_loss: { label: '止损', tone: 'danger' },
    insufficient_data: { label: '证据不足', tone: 'warning' },
    deep_dive: { label: '进入深挖', tone: 'success' },
  };
  return mapping[action] || { label: action || '观察跟踪', tone: 'default' };
};

const actionStrengthLabel = (strength: string): string => {
  const mapping: Record<string, string> = {
    strong: '强',
    medium: '中',
    weak: '弱',
    none: '无',
  };
  return mapping[strength] || strength;
};

const inferCandidateActionFromScore = (candidate: DisplayCandidate): CandidateDecisionAction => {
  const isFallback = candidate.source === 'fallback_seed_pool' || candidate.recallSources.includes('fallback_seed_pool');
  if (isFallback) {
    return {
      key: 'monitor',
      label: '观察跟踪',
      tone: 'info',
      reason: '固定种子池只用于维持取证链路，不作为真实推荐。',
    };
  }
  if (candidate.mixedEvidence) {
    return {
      key: 'wait',
      label: '等待确认',
      tone: 'warning',
      reason: '候选存在反证，需等待后续技术、资金或消息证据确认。',
    };
  }
  if (candidate.multiDeskConviction || candidate.recallSources.length > 1) {
    return {
      key: 'monitor',
      label: '重点观察',
      tone: 'info',
      reason: '候选具备多来源或多席位证据，但尚未完成最终 Judge 裁决。',
    };
  }
  return {
    key: 'monitor',
    label: '观察跟踪',
    tone: 'info',
    reason: '候选池阶段只代表值得继续取证，不代表直接买入。',
  };
};

const displayExclusionReason = (reason: string): string => {
  const mapping: Record<string, string> = {
    missing_code: '缺少代码',
    blacklisted: '黑名单',
    st_or_special_treatment: 'ST/特殊处理',
    suspended: '停牌',
    delist_risk: '退市风险',
    untradable_limit_locked: '极端不可成交',
    new_listing_risk: '上市时间过短',
    insufficient_liquidity: '流动性不足',
    name_code_mismatch: '名称代码不一致',
  };
  return mapping[reason] || reason;
};

const displayQualityKey = (key: string): string => (
  DIMENSION_GROUP_LABELS[key]
  || CANDIDATE_EXPERT_LABELS[key]
  || displaySourceName(key)
  || key
);

const formatConfidence = (value: unknown): string => {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '-';
  return `${Math.round(value * 100)}%`;
};

const normalizeReasonDimensions = (item: Record<string, unknown>): CandidateReasonDimension[] => {
  const result: CandidateReasonDimension[] = [];
  const add = (dimension: string, label: string, detail: string) => {
    const text = detail.trim();
    if (!text) return;
    if (result.some((entry) => entry.dimension === dimension && entry.detail === text)) return;
    result.push({ dimension, label, detail: text });
  };

  const source = String(item.source || item.candidate_source || '');
  const recallSources = toStringList(item.recall_sources);
  const sources = recallSources.length ? recallSources : source ? [source] : [];
  const strategies = toStringList(item.matched_strategies || item.strategies).map(displayStrategyName);
  const metrics = asRecord(item.metrics) || {};
  const labels = strategies.filter((label, index, arr) => label && arr.indexOf(label) === index);

  const explicit = toRecordList(item.reason_dimensions).map((entry) => {
    const dimension = String(entry.dimension || 'other');
    const label = String(entry.label || entry.dimension || '理由');
    const rawDetail = String(entry.detail || entry.reason || entry.text || '');
    if (dimension === 'strategy') {
      const detail = strategySourceDetail(sources, labels) || displayReasonText(rawDetail);
      return { dimension, label, detail };
    }
    if (dimension === 'technical' && isStrategySummaryReason(rawDetail)) {
      return { dimension, label, detail: '' };
    }
    if (dimension === 'capital' && rawDetail && !rawDetail.includes('流动性代理')) {
      return { dimension, label, detail: `流动性代理：${displayReasonText(rawDetail)}` };
    }
    return { dimension, label, detail: displayReasonText(rawDetail) };
  }).filter((entry) => entry.detail);
  if (explicit.length) return explicit;

  if (sources.some((s) => s.startsWith('alphasift:'))) {
    add('strategy', '策略', strategySourceDetail(sources, labels));
  } else if (sources.some((s) => s.startsWith('sequoia:'))) {
    add('strategy', '策略', strategySourceDetail(sources, labels));
  } else if (labels.length) {
    add('strategy', '策略', strategySourceDetail(sources, labels));
  }

  sources.filter((s) => s.startsWith('akshare:')).forEach((s) => {
    const sector = s.split(':').pop() || '';
    add('sentiment', '情绪/热点', sector ? `来自强势板块「${sector}」成分股` : '来自强势板块成分股');
  });
  if (sources.some((s) => s.startsWith('news_sentiment:') || s.startsWith('news_momentum:'))) {
    const topic = String(item.news_topic || '');
    const title = String(item.news_title || item.headline || '');
    const sourceName = String(item.news_source || '');
    add(
      sources.some((s) => s.startsWith('news_momentum:')) ? 'message' : 'sentiment',
      sources.some((s) => s.startsWith('news_momentum:')) ? '消息面' : '情绪/热点',
      [
        topic ? `热点主题：${topic}` : '',
        title ? `新闻：${title}` : '',
        sourceName ? `来源：${sourceName}` : '',
      ].filter(Boolean).join('；') || '被近期科技/商业热点新闻提及',
    );
  }
  if (sources.some((s) => s.startsWith('event_impact:'))) {
    const eventTitle = String(item.event_title || '');
    const theme = String(item.validated_theme || '');
    const validationTitle = String(item.validation_title || '');
    add(
      'sentiment',
      '情绪/事件',
      [
        eventTitle ? `事件：${eventTitle}` : '',
        theme ? `验证主题：${theme}` : '',
        validationTitle ? `后续事实：${validationTitle}` : '',
      ].filter(Boolean).join('；') || '事件传导验证后的主题成分候选',
    );
  }

  const reason = String(item.reason || item.candidate_reason || item.entry_reason || '');
  if (reason && !reason.includes('多路召回') && !isStrategySummaryReason(reason)) add('technical', '技术面', displayReasonText(reason));
  if (reason && !result.length) add('strategy', '策略', displayReasonText(reason));

  const technicalBits: string[] = [];
  if (toStringList(item.strategy_tags).some((tag) => ['breakout', 'rps', 'momentum', 'relative_strength', 'ma_cross'].includes(tag))) {
    technicalBits.push('形态/趋势信号满足候选条件');
  }
  [
    ['breakout_20d_pct', '20日突破'],
    ['range_20d_pct', '20日区间'],
    ['pullback_to_ma20_pct', '回踩MA20'],
    ['consolidation_days_20d', '收敛天数'],
    ['rps', 'RPS'],
  ].forEach(([key, label]) => {
    const value = metrics[key];
    if (value != null) technicalBits.push(`${label}=${formatMetricValue(value)}`);
  });
  if (technicalBits.length) add('technical', '技术面', technicalBits.slice(0, 3).join('；'));

  const capitalBits: string[] = [];
  [
    ['amount', '成交额'],
    ['turnover', '成交额'],
    ['turnover_rate', '换手率'],
    ['volume_ratio', '量比'],
    ['volume_ratio_20d', '20日量比'],
  ].forEach(([key, label]) => {
    const value = item[key] ?? metrics[key];
    if (value != null) capitalBits.push(`${label}=${formatMetricValue(value)}`);
  });
  if (capitalBits.length) add('capital', '资金面', `流动性代理：${capitalBits.slice(0, 4).join('；')}`);

  if (source === 'user_seed') add('message', '消息/输入', '用户或上下文提供，优先进入候选池');
  if (source === 'fallback_seed_pool') {
    return [{ dimension: 'fallback', label: '兜底观察', detail: '固定种子池兜底，仅用于保证后续取证链路可运行，不代表策略筛选或推荐' }];
  }
  return result.slice(0, 5);
};

const normalizeSectorFlow = (value: unknown): SectorFlowDisplay | undefined => {
  const record = asRecord(value);
  if (!record) return undefined;
  // NOTE: 0 是合法值（例如净流入 0、过热惩罚 0），这里不使用 `||` 兜底。
  const numeric = (key: string): number | undefined => {
    const raw = record[key];
    if (raw == null || raw === '') return undefined;
    const parsed = typeof raw === 'number' ? raw : Number(raw);
    return Number.isFinite(parsed) ? parsed : undefined;
  };
  const text = (key: string): string | undefined => {
    const raw = record[key];
    return raw == null || raw === '' ? undefined : String(raw);
  };
  const flags = toStringList(record.qualityNotes ?? record.quality_notes);
  return {
    status: text('status'),
    state: text('state'),
    score: numeric('score'),
    scorePartial: Boolean(record.scorePartial ?? record.score_partial),
    asOfDate: text('asOfDate') ?? text('as_of_date'),
    bkCode: text('bkCode') ?? text('bk_code'),
    bkName: text('bkName') ?? text('bk_nameRaw') ?? text('bk_name_raw'),
    industryKey: text('industryKey') ?? text('industry_key'),
    mappingMethod: text('mappingMethod') ?? text('mapping_method'),
    mappingConfidence: text('mappingConfidence') ?? text('mapping_confidence'),
    windowDays: numeric('windowDays') ?? numeric('window_days'),
    sampleDays: numeric('sampleDays') ?? numeric('sample_days'),
    unit: text('unit'),
    netInflowSum: numeric('netInflowSum') ?? numeric('net_inflow_sum'),
    mainInflowPctAvg: numeric('mainInflowPctAvg') ?? numeric('main_inflow_pct_avg'),
    positiveInflowDays: numeric('positiveInflowDays') ?? numeric('positive_inflow_days'),
    latestNetInflow: numeric('latestNetInflow') ?? numeric('latest_net_inflow'),
    inflowAcceleration: numeric('inflowAcceleration') ?? numeric('inflow_acceleration'),
    largeOrderPositiveDays: numeric('largeOrderPositiveDays') ?? numeric('large_order_positive_days'),
    sectorReturnWindow: numeric('sectorReturnWindow') ?? numeric('sector_return_window'),
    composite: numeric('composite'),
    overheatPenalty: numeric('overheatPenalty') ?? numeric('overheat_penalty'),
    overheatStatus: text('overheatStatus') ?? text('overheat_status'),
    missingReason: text('missingReason') ?? text('missing_reason'),
    qualityNotes: flags,
  };
};

const normalizeCandidate = (item: Record<string, unknown>): DisplayCandidate | null => {
  const code = String(item.code || item.stock_code || item.symbol || '').trim();
  if (!code) return null;
  const metrics = asRecord(item.metrics) || {};
  const scoreValue = item.signal_score ?? item.score;
  const score = typeof scoreValue === 'number' ? scoreValue : Number(scoreValue);
  const source = String(item.source || item.candidate_source || '');
  const recallSources = toStringList(item.recall_sources);
  const isFallbackSeed = source === 'fallback_seed_pool' || recallSources.includes('fallback_seed_pool');
  const fallbackReasonDimensions: CandidateReasonDimension[] = [
    { dimension: 'fallback', label: '兜底观察', detail: '固定种子池兜底，仅用于保证后续取证链路可运行，不代表策略筛选或推荐' },
  ];
  return {
    code,
    name: String(item.name || item.stock_name || ''),
    source,
    recallSources,
    candidateExperts: toStringList(item.candidate_experts),
    candidateDimensions: toStringList(item.candidate_dimensions),
    strategies: isFallbackSeed ? [] : toStringList(item.matched_strategies || item.strategies).map(displayStrategyName),
    tags: isFallbackSeed ? [] : toStringList(item.strategy_tags).filter((tag) => !STRATEGY_ONLY_TAGS.has(tag)).map(displayStrategyName),
    reason: displayReasonText(String(item.reason || item.candidate_reason || item.entry_reason || '')),
    score: Number.isFinite(score) ? score : undefined,
    scoreKind: item.score_kind ? String(item.score_kind) : undefined,
    scoreLabel: item.score_label ? String(item.score_label) : undefined,
    scoreNote: item.score_note ? String(item.score_note) : undefined,
    latestDate: String(item.latest_date || item.date || ''),
    metrics,
    reasonDimensions: isFallbackSeed ? fallbackReasonDimensions : normalizeReasonDimensions(item),
    lifecycleStatus: String(item.lifecycle_status || 'new'),
    consensusBonus: typeof item.consensus_bonus === 'number' ? item.consensus_bonus : undefined,
    mixedEvidence: Boolean(item.mixed_evidence),
    setupType: item.setup_type ? String(item.setup_type) : undefined,
    primaryDesk: item.primary_desk ? String(item.primary_desk) : undefined,
    stance: item.stance ? String(item.stance) : undefined,
    desks: toStringList(item.desks),
    multiDeskConviction: Boolean(item.multi_desk_conviction),
    conflictFlags: toStringList(item.conflict_flags),
    sectorFlow: normalizeSectorFlow(item.sector_flow),
  };
};

const mergeDisplayCandidates = (groups: DisplayCandidate[][]): DisplayCandidate[] => {
  const byCode = new Map<string, DisplayCandidate>();
  groups.flat().forEach((candidate) => {
    const current = byCode.get(candidate.code);
    if (!current) {
      byCode.set(candidate.code, { ...candidate });
      return;
    }
    current.name = current.name || candidate.name;
    current.source = current.source || candidate.source;
    current.recallSources = Array.from(new Set([...current.recallSources, ...candidate.recallSources]));
    current.candidateExperts = Array.from(new Set([...current.candidateExperts, ...candidate.candidateExperts]));
    current.candidateDimensions = Array.from(new Set([...current.candidateDimensions, ...candidate.candidateDimensions]));
    current.strategies = Array.from(new Set([...current.strategies, ...candidate.strategies]));
    current.tags = Array.from(new Set([...current.tags, ...candidate.tags]));
    current.reason = current.reason || candidate.reason;
    if (candidate.score != null && (current.score == null || candidate.score > current.score)) {
      current.score = candidate.score;
      current.scoreKind = candidate.scoreKind || current.scoreKind;
      current.scoreLabel = candidate.scoreLabel || current.scoreLabel;
      current.scoreNote = candidate.scoreNote || current.scoreNote;
    }
    current.latestDate = current.latestDate || candidate.latestDate;
    current.metrics = { ...candidate.metrics, ...current.metrics };
    current.lifecycleStatus = current.lifecycleStatus || candidate.lifecycleStatus;
    current.sectorFlow = current.sectorFlow ?? candidate.sectorFlow;
    current.consensusBonus = Math.max(current.consensusBonus ?? 0, candidate.consensusBonus ?? 0) || current.consensusBonus || candidate.consensusBonus;
    current.mixedEvidence = current.mixedEvidence || candidate.mixedEvidence;
    current.reasonDimensions = [...current.reasonDimensions];
    candidate.reasonDimensions.forEach((entry) => {
      if (!current.reasonDimensions.some((item) => item.dimension === entry.dimension && item.detail === entry.detail)) {
        current.reasonDimensions.push(entry);
      }
    });
  });
  return Array.from(byCode.values());
};

type DeskCommitteeStatus = {
  mode: string;
  status: string;
  degraded: boolean;
  fallbackUsed: boolean;
  error: string;
  dimensionsCovered: string[];
  deskDiagnostics: Array<{ desk: string; status: string; picks: number }>;
};

const findCandidateDiscoveryPayload = (
  stockSelection: Record<string, unknown> | null,
): { discovery: Record<string, unknown>; full: Record<string, unknown> } => {
  const stockSel = stockSelection || {};
  const finalReport = asRecord(stockSel.final_report_json) || {};
  const stages = asRecord(asRecord(stockSel.selection_context)?.stages) || {};
  const discovery = asRecord(finalReport.candidate_discovery) || asRecord(stages.candidate_discovery) || {};
  const full = asRecord(discovery.full) || {};
  return { discovery, full };
};

const extractSeedPoolDisplay = (
  result: AgentTraceRunResponse,
  stockSelection: Record<string, unknown> | null,
): SeedPoolDisplay | null => {
  const { discovery, full } = findCandidateDiscoveryPayload(stockSelection);
  const eventSummary = result.events
    .map((event) => asRecord(asRecord(event)?.payload)?.seed_pool_summary)
    .map(asRecord)
    .find(Boolean);
  const summary = (
    asRecord(discovery.seed_pool_summary)
    || asRecord(full.seed_pool_summary)
    || eventSummary
  );
  if (!summary) return null;
  const preview = toRecordList(summary.preview).map((item) => ({
    code: String(item.code || ''),
    name: String(item.name || ''),
    source: String(item.source || ''),
    hint: String(item.hint || ''),
    sourceDiagnostics: asRecord(item.source_diagnostics) || undefined,
    freshness: String(item.freshness || ''),
    triggerSignals: toRecordList(item.trigger_signals)
      .map((signal) => String(signal.summary || signal.kind || signal.dimension || ''))
      .filter(Boolean),
  })).filter((item) => item.code);

  // seed_pool_summary.preview is intentionally capped for the model prompt.
  // The trace view should still show the full seed pool so it matches the
  // seed-pool quality page.
  const seedPackets = toRecordList(full.seed_fact_packets).length
    ? toRecordList(full.seed_fact_packets)
    : toRecordList(discovery.seed_fact_packets);
  const previewCodes = new Set(preview.map((item) => item.code));
  const packetPreview = seedPackets
    .map((packet) => {
      const code = String(packet.code || packet.stock_code || '');
      if (!code || previewCodes.has(code)) return null;
      const flags = toRecordList(packet.flags);
      const recallSources = toStringList(packet.recall_sources);
      const factSheet = asRecord(packet.fact_sheet) || {};
      return {
        code,
        name: String(packet.name || ''),
        source: recallSources[0] || String(packet.source || ''),
        hint: flags.map((flag) => String(flag.summary || flag.detector || '')).filter(Boolean).join('；'),
        sourceDiagnostics: undefined,
        freshness: String(factSheet.freshness || ''),
        triggerSignals: flags.map((flag) => String(flag.summary || flag.kind || '')).filter(Boolean),
      };
    })
    .filter((item): item is NonNullable<typeof item> => Boolean(item));
  const fullPreview = [...preview, ...packetPreview];
  const finalReport = asRecord(asRecord(stockSelection)?.final_report_json);
  const marketRegime = asRecord(finalReport?.market_regime);
  return {
    seedDate: String(summary.seed_date || summary.trade_date || marketRegime?.as_of || '').trim() || undefined,
    seedCount: Number(summary.seed_count || fullPreview.length || 0),
    totalLimit: typeof summary.total_limit === 'number' ? summary.total_limit : undefined,
    sourceCounts: Object.fromEntries(Object.entries(asRecord(summary.seed_sources) || {}).map(([key, value]) => [key, Number(value || 0)])),
    dimensionCounts: Object.fromEntries(Object.entries(asRecord(summary.signal_dimensions) || {}).map(([key, value]) => [key, Number(value || 0)])),
    preview: fullPreview,
  };
};

const extractThesisDeskPackets = (
  stockSelection: Record<string, unknown> | null,
): ThesisDeskPacketDisplay[] => {
  const { discovery, full } = findCandidateDiscoveryPayload(stockSelection);
  const packets = toRecordList(discovery.thesis_desk_packets).length
    ? toRecordList(discovery.thesis_desk_packets)
    : toRecordList(full.thesis_desk_packets);
  return packets.map((packet) => {
    const expert = String(packet.expert || '');
    const seedSummary = asRecord(packet.seed_summary) || {};
    const perSeedPackets = toRecordList(packet.per_seed_packets).map((seedPacket) => {
      const seedCandidates = toRecordList(seedPacket.candidates);
      const seedRejected = toRecordList(seedPacket.rejected);
      const seedDiagnostics = toRecordList(seedPacket.diagnostics);
      const diagnosticCode = seedDiagnostics
        .map((item) => String(item.code || item.expected_code || ''))
        .find(Boolean) || '';
      const firstCandidate = asRecord(seedCandidates[0]) || {};
      const firstRejected = asRecord(seedRejected[0]) || {};
      const seedReason = [
        ...toStringList(seedPacket.errors),
        ...seedDiagnostics
          .map((item) => [item.reason, item.error, item.note, item.source, item.status].filter(Boolean).join(' · '))
          .filter(Boolean),
      ].find(Boolean) || '';
      return {
        code: String(firstCandidate.code || firstRejected.code || diagnosticCode || ''),
        name: String(firstCandidate.name || firstRejected.name || ''),
        status: String(seedPacket.status || 'unknown'),
        elapsedMs: typeof seedPacket.elapsed_ms === 'number' ? seedPacket.elapsed_ms : undefined,
        candidateCount: seedCandidates.length,
        rejectedCount: seedRejected.length,
        toolCallCount: toRecordList(seedPacket.tool_calls).length,
        errors: toStringList(seedPacket.errors),
        diagnostics: seedDiagnostics
          .map((item) => [item.source, item.status, item.reason, item.error].filter(Boolean).join(' · '))
          .filter(Boolean),
        reason: displayReasonText(seedReason),
      };
    });
    const packetDiagnostics = toRecordList(packet.diagnostics)
      .map((item) => [item.source, item.status, item.reason, item.note, item.error].filter(Boolean).join(' · '))
      .filter(Boolean);
    const packetErrors = toStringList(packet.errors);
    const packetReason = [...packetErrors, ...packetDiagnostics].find(Boolean) || '';
    return {
      expert,
      label: displayCandidateExpertName(expert || String(packet.dimension || '')),
      status: String(packet.status || 'unknown'),
      seedCount: Number(seedSummary.seed_count || 0),
      acceptedCount: Number(seedSummary.accepted_count ?? packet.candidate_count ?? toRecordList(packet.candidates).length),
      rejectedCount: Number(seedSummary.rejected_count ?? packet.rejected_count ?? toRecordList(packet.rejected).length),
      elapsedMs: typeof packet.elapsed_ms === 'number' ? packet.elapsed_ms : undefined,
      candidates: toRecordList(packet.candidates).map((candidate) => ({
        code: String(candidate.code || ''),
        name: String(candidate.name || ''),
        stance: String(candidate.stance || ''),
        setupType: String(candidate.setup_type || ''),
        reason: String(candidate.reason || ''),
        confidence: typeof candidate.confidence === 'number' ? candidate.confidence : undefined,
      })).filter((candidate) => candidate.code),
      rejected: toRecordList(packet.rejected).map((item) => ({
        code: String(item.code || ''),
        name: String(item.name || ''),
        reason: String(item.reason || item.summary || ''),
      })).filter((item) => item.code || item.reason),
      diagnostics: packetDiagnostics,
      errors: packetErrors,
      reason: displayReasonText(packetReason),
      toolCallCount: toRecordList(packet.tool_calls).length,
      perSeedPackets,
    };
  }).filter((packet) => packet.expert);
};

const extractDeskCommitteeStatus = (
  stockSelection: Record<string, unknown> | null,
): DeskCommitteeStatus | null => {
  const { discovery, full } = findCandidateDiscoveryPayload(stockSelection);
  let mode = 'thesis_desk_committee';
  let desk = asRecord(discovery.thesis_desk_committee) || asRecord(full.thesis_desk_committee);
  if (!desk) {
    mode = 'llm_expert_committee';
    desk = asRecord(discovery.llm_expert_committee) || asRecord(full.llm_expert_committee);
  }
  if (!desk) return null;
  const diags = toRecordList(desk.thesis_desk_diagnostics).length
    ? toRecordList(desk.thesis_desk_diagnostics)
    : toRecordList(desk.diagnostics);
  return {
    mode,
    status: String(desk.status || ''),
    degraded: Boolean(desk.degraded) || Boolean(discovery.degraded),
    fallbackUsed: Boolean(full.fallback_used || discovery.fallback_used)
      || String(full.candidate_source || discovery.candidate_source || '') === 'fallback',
    error: String(desk.error || ''),
    dimensionsCovered: toStringList(desk.dimensions_covered),
    deskDiagnostics: diags
      .map((d) => ({ desk: String(d.desk || ''), status: String(d.status || ''), picks: Number(d.picks || 0) }))
      .filter((d) => d.desk),
  };
};

const extractDiscoveryCandidates = (
  result: AgentTraceRunResponse,
  stockSelection: Record<string, unknown> | null,
): DisplayCandidate[] => {
  const selCtx = asRecord(stockSelection?.selection_context) || {};
  const stages = asRecord(selCtx.stages) || {};
  const finalReport = asRecord(stockSelection?.final_report_json) || {};
  const discoveryFull = asRecord(asRecord(finalReport.candidate_discovery)?.full) || asRecord(asRecord(stages.candidate_discovery)?.full) || {};
  const stageCandidates = toRecordList(discoveryFull.candidates).map(normalizeCandidate).filter((item): item is DisplayCandidate => Boolean(item));
  const toolCandidates = result.tool_calls
    .filter((call) => call.tool === 'discover_watchlist_candidates')
    .flatMap((call) => toRecordList(asRecord(call.result_json)?.candidates))
    .map(normalizeCandidate)
    .filter((item): item is DisplayCandidate => Boolean(item));
  return mergeDisplayCandidates([toolCandidates, stageCandidates]);
};

const extractDiscoverySteps = (result: AgentTraceRunResponse): Record<string, unknown>[] => (
  result.tool_calls
    .filter((call) => call.tool === 'discover_watchlist_candidates')
    .flatMap((call) => toRecordList(asRecord(call.result_json)?.discovery_steps))
);

const extractCandidateExpertPackets = (result: AgentTraceRunResponse): CandidateExpertPacketDisplay[] => {
  const seen = new Set<string>();
  return result.tool_calls
    .filter((call) => call.tool === 'discover_watchlist_candidates')
    .flatMap((call) => toRecordList(asRecord(call.result_json)?.expert_packets))
    .map((packet) => {
      const expert = String(packet.expert || '');
      const dimension = String(packet.dimension || '');
      const dataQuality = asRecord(packet.data_quality) || {};
      const meta = CANDIDATE_EXPERT_META[expert] || { goal: '', required: false, directStockCandidate: true };
      return {
        expert,
        dimension,
        label: displayCandidateExpertName(expert),
        dimensionLabel: DIMENSION_GROUP_LABELS[dimension] || dimension || '候选维度',
        status: String(packet.status || 'unknown'),
        count: toRecordList(packet.candidates).length,
        themeCount: toRecordList(packet.themes).length,
        freshness: String(dataQuality.freshness || 'unknown'),
        asOf: String(dataQuality.as_of || ''),
        sourceChain: toRecordList(dataQuality.source_chain),
        diagnostics: toRecordList(packet.diagnostics),
        warnings: [...toStringList(dataQuality.warnings), ...toStringList(packet.warnings)],
        errors: toStringList(packet.errors),
        required: meta.required,
        directStockCandidate: meta.directStockCandidate,
        goal: meta.goal,
      };
    })
    .filter((packet) => {
      if (!packet.expert || seen.has(packet.expert)) return false;
      seen.add(packet.expert);
      return true;
    });
};

const extractExpertGroupedCandidates = (result: AgentTraceRunResponse): CandidateDimensionGroup[] => {
  const byDimension = new Map<string, CandidateDimensionGroup>();
  const packetByExpert = new Map<string, CandidateExpertPacketDisplay>();
  extractCandidateExpertPackets(result).forEach((packet) => {
    packetByExpert.set(packet.expert, packet);
  });

  const packetCandidatesByDimension = new Map<string, Array<{ candidate: DisplayCandidate; details: string[] }>>();
  result.tool_calls
    .filter((call) => call.tool === 'discover_watchlist_candidates')
    .flatMap((call) => toRecordList(asRecord(call.result_json)?.expert_packets))
    .forEach((packet) => {
      const expert = String(packet.expert || '');
      const dimension = String(packet.dimension || '') || 'other';
      const normalizedCandidates = toRecordList(packet.candidates)
        .map(normalizeCandidate)
        .filter((item): item is DisplayCandidate => Boolean(item));
      if (!expert || !normalizedCandidates.length) return;

      const key = dimension || 'other';
      const existing = packetCandidatesByDimension.get(key) || [];
      normalizedCandidates.forEach((candidate) => {
        const current = existing.find((item) => item.candidate.code === candidate.code);
        const details = candidate.reasonDimensions
          .filter((entry) => entry.dimension === key)
          .map((entry) => displayReasonText(entry.detail || candidate.reason || '-'))
          .filter(Boolean);
        const fallbackDetails = details.length ? details : [candidate.reason || candidate.source || '-'];
        if (current) {
          fallbackDetails.forEach((detail) => {
            if (detail && !current.details.includes(detail)) current.details.push(detail);
          });
        } else {
          existing.push({ candidate, details: fallbackDetails });
        }
      });
      packetCandidatesByDimension.set(key, existing);
    });

  const assignedCodes = new Set<string>();
  DIMENSION_GROUP_ORDER.forEach((dimension) => {
    const items = packetCandidatesByDimension.get(dimension) || [];
    const uniqueItems = items.filter((item) => {
      if (assignedCodes.has(item.candidate.code)) return false;
      assignedCodes.add(item.candidate.code);
      return true;
    });
    if (!uniqueItems.length) return;
    const packetMeta = Array.from(packetByExpert.values()).find((packet) => packet.dimension === dimension);
    byDimension.set(dimension, {
      dimension,
      label: packetMeta?.dimensionLabel || DIMENSION_GROUP_LABELS[dimension] || dimension,
      candidates: uniqueItems,
    });
  });

  packetCandidatesByDimension.forEach((items, dimension) => {
    if (byDimension.has(dimension)) return;
    const uniqueItems = items.filter((item) => {
      if (assignedCodes.has(item.candidate.code)) return false;
      assignedCodes.add(item.candidate.code);
      return true;
    });
    if (!uniqueItems.length) return;
    const packetMeta = Array.from(packetByExpert.values()).find((packet) => packet.dimension === dimension);
    byDimension.set(dimension, {
      dimension,
      label: packetMeta?.dimensionLabel || DIMENSION_GROUP_LABELS[dimension] || dimension,
      candidates: uniqueItems,
    });
  });

  return Array.from(byDimension.values()).sort((a, b) => {
    const ai = DIMENSION_GROUP_ORDER.indexOf(a.dimension);
    const bi = DIMENSION_GROUP_ORDER.indexOf(b.dimension);
    return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi);
  });
};

const extractCandidateExpertThemes = (result: AgentTraceRunResponse): CandidateThemeDisplay[] => {
  const seen = new Set<string>();
  return result.tool_calls
    .filter((call) => call.tool === 'discover_watchlist_candidates')
    .flatMap((call) => toRecordList(asRecord(call.result_json)?.themes))
    .map((theme) => ({
      theme: String(theme.theme || ''),
      eventTitle: String(theme.event_title || ''),
      status: String(theme.status || 'watch'),
      reason: String(theme.reason || ''),
      confidence: typeof theme.confidence === 'number' ? theme.confidence : undefined,
    }))
    .filter((theme) => {
      const key = `${theme.theme}|${theme.eventTitle}`;
      if (!theme.theme || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
};

const extractCandidateCapacity = (result: AgentTraceRunResponse): CandidateCapacityDisplay | null => {
  const capacity = result.tool_calls
    .filter((call) => call.tool === 'discover_watchlist_candidates')
    .map((call) => asRecord(call.result_json)?.capacity)
    .map(asRecord)
    .find(Boolean);
  if (!capacity) return null;
  return {
    maxCandidatesToDeepDive: typeof capacity.max_candidates_to_deep_dive === 'number' ? capacity.max_candidates_to_deep_dive : undefined,
    minPerExpert: typeof capacity.min_per_expert === 'number' ? capacity.min_per_expert : undefined,
    maxPerExpert: typeof capacity.max_per_expert === 'number' ? capacity.max_per_expert : undefined,
    maxThemeWatchItems: typeof capacity.max_theme_watch_items === 'number' ? capacity.max_theme_watch_items : undefined,
    softQuotas: asRecord(capacity.soft_quotas) as CandidateCapacityDisplay['softQuotas'],
  };
};

const extractCandidateQuality = (result: AgentTraceRunResponse): CandidateQualityDisplay | null => {
  const quality = result.tool_calls
    .filter((call) => call.tool === 'discover_watchlist_candidates')
    .map((call) => asRecord(call.result_json)?.quality)
    .map(asRecord)
    .find(Boolean);
  if (!quality) return null;
  return {
    candidateCount: Number(quality.candidate_count || 0),
    hardStrategyTrunkMissing: Boolean(quality.hard_strategy_trunk_missing),
    hardExclusionCount: Number(quality.hard_exclusion_count || 0),
    fallbackCount: Number(quality.fallback_count || 0),
    multiSourceCount: Number(quality.multi_source_count || 0),
    dimensionCounts: Object.fromEntries(Object.entries(asRecord(quality.dimension_counts) || {}).map(([key, value]) => [key, Number(value || 0)])),
    sourceCounts: Object.fromEntries(Object.entries(asRecord(quality.source_counts) || asRecord(quality.expert_counts) || {}).map(([key, value]) => [key, Number(value || 0)])),
    lifecycleCounts: Object.fromEntries(Object.entries(asRecord(quality.lifecycle_counts) || {}).map(([key, value]) => [key, Number(value || 0)])),
  };
};

const extractCandidateHardExclusion = (result: AgentTraceRunResponse): CandidateHardExclusionDisplay | null => {
  const hardExclusion = result.tool_calls
    .filter((call) => call.tool === 'discover_watchlist_candidates')
    .map((call) => asRecord(call.result_json)?.hard_exclusion)
    .map(asRecord)
    .find(Boolean);
  if (!hardExclusion) return null;
  return {
    excludedCount: Number(hardExclusion.excluded_count || 0),
    reasonCounts: Object.fromEntries(Object.entries(asRecord(hardExclusion.reason_counts) || {}).map(([key, value]) => [key, Number(value || 0)])),
    examples: toRecordList(hardExclusion.examples).map((item) => ({
      code: String(item.code || ''),
      name: String(item.name || ''),
      reason: String(item.reason || ''),
      source: item.source ? String(item.source) : undefined,
    })),
    policy: asRecord(hardExclusion.policy) || {},
  };
};

const findScreeningFull = (stockSelection: Record<string, unknown> | null): Record<string, unknown> => {
  const selCtx = asRecord(stockSelection?.selection_context) || {};
  const stages = asRecord(selCtx.stages) || {};
  const finalReport = asRecord(stockSelection?.final_report_json) || {};
  return asRecord(asRecord(finalReport.candidate_screening)?.full) || asRecord(asRecord(stages.candidate_screening)?.full) || {};
};

const findScreeningSummary = (stockSelection: Record<string, unknown> | null): Record<string, unknown> => {
  const selCtx = asRecord(stockSelection?.selection_context) || {};
  const stages = asRecord(selCtx.stages) || {};
  const finalReport = asRecord(stockSelection?.final_report_json) || {};
  return asRecord(asRecord(finalReport.candidate_screening)?.summary) || asRecord(asRecord(stages.candidate_screening)?.summary) || {};
};

const findDeepDiveFull = (stockSelection: Record<string, unknown> | null): Record<string, unknown> => {
  const selCtx = asRecord(stockSelection?.selection_context) || {};
  const stages = asRecord(selCtx.stages) || {};
  const finalReport = asRecord(stockSelection?.final_report_json) || {};
  return asRecord(asRecord(finalReport.single_stock_deep_dive)?.full) || asRecord(asRecord(stages.single_stock_deep_dive)?.full) || {};
};

const extractDeepDiveSummariesByCode = (stockSelection: Record<string, unknown> | null): Map<string, Record<string, unknown>> => {
  const byCode = new Map<string, Record<string, unknown>>();
  const full = findDeepDiveFull(stockSelection);
  const results = toRecordList(full.results);
  results.forEach((item) => {
    const summary = asRecord(item.summary) || {};
    const stock = asRecord(asRecord(item.full)?.stock) || {};
    const code = String(summary.code || stock.code || '').trim();
    if (!code) return;
    byCode.set(code, summary);
  });
  return byCode;
};

const extractScreeningByCode = (stockSelection: Record<string, unknown> | null): Map<string, Record<string, unknown>> => {
  const byCode = new Map<string, Record<string, unknown>>();
  toRecordList(findScreeningFull(stockSelection).shortlist).forEach((item) => {
    const code = String(item.code || '').trim();
    if (code) byCode.set(code, item);
  });
  return byCode;
};

const suggestTraceCandidateAction = (
  candidate: DisplayCandidate,
  stockSelection: Record<string, unknown> | null,
): CandidateDecisionAction => {
  const report = asRecord(stockSelection?.final_report_json);
  const plan = asRecord(asRecord(report?.decision_plans)?.[candidate.code]);
  if (plan?.entry_status === 'pending_entry') {
    const order = toRecordList(report?.paper_orders).find(item => item.symbol === candidate.code);
    return {
      key: 'pending_entry', label: '等待入场', tone: 'warning',
      entryNote: order
        ? `A 盘仅在 ${order.valid_until} 核验，${order.trigger}（${order.entry_low}–${order.entry_high} 元）。`
        : `需自行确认，不自动下单。${plan.condition || ''}`,
    };
  }
  if (plan?.entry_status === 'watch_only') {
    return {
      key: 'watch_only', label: '暂时观望', tone: 'info',
      entryNote: plan.conflict ? '价格计划有冲突，需重新核对。' : `到价也不开仓。${plan.review_trigger || ''}`,
    };
  }
  if (plan?.mode === 'reject') {
    return { key: 'reject', label: '暂不纳入', tone: 'danger', reason: '本轮已排除。' };
  }
  const screeningSummary = findScreeningSummary(stockSelection);
  const deepTargets = new Set(toStringList(screeningSummary.deep_dive_targets));
  const monitorTargets = new Set(toStringList(screeningSummary.monitor_targets));
  const rejectedTargets = new Set(toStringList(screeningSummary.rejected_targets));
  const screeningByCode = extractScreeningByCode(stockSelection);
  const deepByCode = extractDeepDiveSummariesByCode(stockSelection);
  const deepSummary = deepByCode.get(candidate.code);
  const screening = screeningByCode.get(candidate.code);
  const deepAction = String(deepSummary?.action_bias || '').trim();
  if (deepAction) {
    const display = displayCandidateAction(deepAction);
    const strength = String(deepSummary?.action_strength || '');
    return {
      key: deepAction,
      label: display.label,
      tone: display.tone,
      strength: actionStrengthLabel(strength),
      reason: String(deepSummary?.key_reason || toStringList(deepSummary?.main_supporting_evidence)[0] || '动作来自单股深度取证结果。'),
    };
  }
  if (rejectedTargets.has(candidate.code) || String(screening?.screening_result || '') === 'reject') {
    return { key: 'reject', label: '暂不纳入', tone: 'danger', reason: String(screening?.primary_reason || '初筛阶段已淘汰。') };
  }
  if (deepTargets.has(candidate.code) || String(screening?.screening_result || '') === 'deep_dive') {
    return { key: 'deep_dive', label: '进入深挖', tone: 'success', reason: String(screening?.primary_reason || '初筛认为值得进入单股深度取证。') };
  }
  if (monitorTargets.has(candidate.code) || String(screening?.screening_result || '') === 'monitor') {
    return { key: 'monitor', label: '观察跟踪', tone: 'info', reason: String(screening?.primary_reason || '初筛建议继续观察。') };
  }
  return inferCandidateActionFromScore(candidate);
};

const candidateEvidenceTone = (dimension: string): CandidateDecisionTone => {
  if (dimension === 'strategy' || dimension === 'technical' || dimension === 'fundamental') return 'info';
  if (dimension === 'capital' || dimension === 'sentiment' || dimension === 'message') return 'warning';
  if (dimension === 'fallback') return 'warning';
  return 'default';
};

const candidateMetricHighlights = (candidate: DisplayCandidate): string[] => (
  [...fundamentalMetricBadges(candidate), ...technicalMetricBadges(candidate)].slice(0, 10)
);

const SECTOR_FLOW_STATE_LABELS: Record<string, string> = {
  persistent_inflow: '持续流入',
  net_inflow: '净流入',
  neutral: '中性',
  outflow: '流出',
  unknown: '未知',
};

const SECTOR_FLOW_MISSING_LABELS: Record<string, string> = {
  no_bk_code: '无行业板块代码',
  unmapped_industry: '行业板块未映射',
  insufficient_history: '板块资金流历史不足 2 天',
  provider_failed: '板块资金流数据源失败',
  date_mismatch: '板块快照日期不匹配',
};

const formatSectorAmountYi = (value: number): string => `${(value / 100000000).toFixed(2)}亿`;

const sectorFlowHighlights = (sectorFlow?: SectorFlowDisplay): string[] => {
  if (!sectorFlow || sectorFlow.status === 'missing') return [];
  const items: string[] = [];
  if (typeof sectorFlow.netInflowSum === 'number') items.push(`板块5日净流入 ${formatSectorAmountYi(sectorFlow.netInflowSum)}`);
  if (typeof sectorFlow.positiveInflowDays === 'number') {
    items.push(`正流入 ${sectorFlow.positiveInflowDays}/${sectorFlow.windowDays ?? 5} 天`);
  }
  if (typeof sectorFlow.inflowAcceleration === 'number') {
    items.push(`加速度 ${formatSectorAmountYi(sectorFlow.inflowAcceleration)}`);
  }
  if (typeof sectorFlow.sectorReturnWindow === 'number') {
    items.push(`板块5日涨幅 ${sectorFlow.sectorReturnWindow.toFixed(2)}%`);
  }
  if (typeof sectorFlow.overheatPenalty === 'number' && sectorFlow.overheatPenalty > 0) {
    items.push(`过热惩罚 -${sectorFlow.overheatPenalty.toFixed(2)}`);
  }
  if (sectorFlow.asOfDate) items.push(`板块数据 ${sectorFlow.asOfDate}`);
  return items.slice(0, 4);
};

const sectorFlowBadge = (sectorFlow?: SectorFlowDisplay): { label: string; tone: CandidateDecisionTone } | null => {
  if (!sectorFlow) return null;
  if (sectorFlow.status === 'missing') {
    return { label: '板块资金流:数据不足', tone: 'warning' };
  }
  const stateLabel = SECTOR_FLOW_STATE_LABELS[sectorFlow.state || 'unknown'] || '未知';
  const partial = sectorFlow.scorePartial || sectorFlow.status === 'partial';
  return {
    label: `板块:${stateLabel}${partial ? '(部分)' : ''}`,
    tone: sectorFlow.state === 'outflow' ? 'warning' : 'info',
  };
};

const sectorFlowRiskFlags = (sectorFlow?: SectorFlowDisplay): string[] => {
  if (!sectorFlow) return [];
  const flags: string[] = [];
  if (sectorFlow.status === 'missing') {
    const reason = sectorFlow.missingReason || '';
    flags.push(`板块资金流数据不足：${SECTOR_FLOW_MISSING_LABELS[reason] || reason || '未知原因'}`);
  } else if (sectorFlow.scorePartial || sectorFlow.status === 'partial') {
    flags.push(`板块资金流仅 ${sectorFlow.sampleDays ?? 0}/${sectorFlow.windowDays ?? 5} 天，分数按可用天数重归一`);
  }
  return flags;
};

const candidateDecisionRank = (actionKey: string): number => {
  if (actionKey === 'pending_entry') return -1;
  if (['buy', 'open', 'add', 'conditional_buy', 'deep_dive'].includes(actionKey)) return 0;
  if (['monitor', 'wait', 'watch_only'].includes(actionKey)) return 1;
  if (['hold', 'reduce'].includes(actionKey)) return 2;
  if (['reject', 'avoid'].includes(actionKey)) return 4;
  return 3;
};

const finiteNumber = (value: unknown): number | undefined => {
  const parsed = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : undefined;
};

const toTraceCandidateDecisionRows = (
  candidates: DisplayCandidate[],
  stockSelection: Record<string, unknown> | null,
): CandidateDecisionRow[] => {
  const screeningByCode = extractScreeningByCode(stockSelection);
  const deepByCode = extractDeepDiveSummariesByCode(stockSelection);
  return candidates
    .map((candidate) => {
      const action = suggestTraceCandidateAction(candidate, stockSelection);
      const screening = screeningByCode.get(candidate.code);
      const hasDeepSummary = deepByCode.has(candidate.code);
      const screeningScore = finiteNumber(screening?.score);
      const decisionScore = screeningScore;
      const sources = [candidate.source, ...candidate.recallSources].filter((source, index, arr) => source && arr.indexOf(source) === index);
      const screeningReason = String(screening?.primary_reason || '').trim();
      const reason = hasDeepSummary
        ? (action.reason || screeningReason || candidate.reasonDimensions[0]?.detail || candidate.reason || '')
        : (screeningReason || candidate.reasonDimensions[0]?.detail || candidate.reason || action.reason || '');
      const scoreNote = screeningScore != null
        ? 'candidate_screening 阶段的取证分；seed pool 召回分只保留为来源诊断。'
        : undefined;
      const sectorBadge = sectorFlowBadge(candidate.sectorFlow);
      const evidence = [
        ...(screening ? [{
          label: `初筛：${displayCandidateAction(String(screening.screening_result || 'monitor')).label}`,
          detail: displayReasonText(screeningReason || action.reason || ''),
          tone: action.tone,
        }] : []),
        ...candidate.reasonDimensions.map((entry) => ({
          label: entry.label || DIMENSION_GROUP_LABELS[entry.dimension] || entry.dimension,
          detail: displayReasonText(entry.detail),
          tone: candidateEvidenceTone(entry.dimension),
        })),
        ...(candidate.sectorFlow ? [{
          label: '板块资金流（仅观察，不构成建议）',
          detail: candidate.sectorFlow.status === 'missing'
            ? `数据不足：${SECTOR_FLOW_MISSING_LABELS[candidate.sectorFlow.missingReason || ''] || candidate.sectorFlow.missingReason || '未知原因'}`
            : `${candidate.sectorFlow.bkName || candidate.sectorFlow.industryKey || '板块'} ${SECTOR_FLOW_STATE_LABELS[candidate.sectorFlow.state || 'unknown'] || '未知'}（${candidate.sectorFlow.asOfDate || '日期未知'}）`,
          tone: 'default' as CandidateDecisionTone,
        }] : []),
      ];
      return {
        id: candidate.code,
        code: candidate.code,
        name: candidate.name,
        score: decisionScore,
        scoreLabel: screeningScore != null ? '初筛分' : undefined,
        scoreNote,
        secondaryScores: [],
        action,
        primaryReason: displayReasonText(reason),
        dimensionLabels: candidate.reasonDimensions.map((item) => item.label || DIMENSION_GROUP_LABELS[item.dimension] || item.dimension),
        expertLabels: candidate.candidateExperts.map(displayCandidateExpertName),
        sourceLabels: sources.map(displaySourceName),
        lifecycleLabel: displayLifecycleStatus(candidate.lifecycleStatus),
        dateLabel: candidate.latestDate,
        badges: [
          ...(candidate.primaryDesk ? [{ label: deskLabel(candidate.primaryDesk), tone: 'history' as CandidateDecisionTone }] : []),
          ...(candidate.setupType ? [{ label: setupTypeLabel(candidate.setupType), tone: 'info' as CandidateDecisionTone }] : []),
          ...(candidate.stance && candidate.stance !== 'support' ? [{ label: `席位:${stanceLabel(candidate.stance)}`, tone: 'default' as CandidateDecisionTone }] : []),
          ...(candidate.multiDeskConviction ? [{ label: '多席共振', tone: 'history' as CandidateDecisionTone }] : []),
          ...candidate.conflictFlags.map((flag) => ({ label: `冲突:${flag}`, tone: 'warning' as CandidateDecisionTone })),
          ...(candidate.candidateExperts.length > 1 || candidate.recallSources.length > 1
            ? [{ label: '多专家候选共振', tone: 'history' as CandidateDecisionTone }]
            : []),
          ...(candidate.consensusBonus != null && candidate.consensusBonus > 0 ? [{ label: `共振 +${formatMetricValue(candidate.consensusBonus)}`, tone: 'success' as CandidateDecisionTone }] : []),
          ...(candidate.mixedEvidence ? [{ label: '存在反证', tone: 'warning' as CandidateDecisionTone }] : []),
          ...(sectorBadge ? [sectorBadge] : []),
        ],
        evidence,
        metricHighlights: [...sectorFlowHighlights(candidate.sectorFlow), ...candidateMetricHighlights(candidate)].slice(0, 10),
        riskFlags: [
          ...(candidate.mixedEvidence ? ['存在反证，需要后续取证确认'] : []),
          ...sectorFlowRiskFlags(candidate.sectorFlow),
          ...candidate.reasonDimensions
            .filter((entry) => entry.detail.includes('超买') || entry.detail.includes('追高') || entry.dimension === 'fallback')
            .map((entry) => displayReasonText(entry.detail)),
        ],
        detailNote: '候选池阶段只说明入池价值，最终买卖动作以后续深挖、组合配置和风控为准。',
      };
    })
    .sort((a, b) => {
      const actionDiff = candidateDecisionRank(a.action.key) - candidateDecisionRank(b.action.key);
      if (actionDiff !== 0) return actionDiff;
      return String(a.code).localeCompare(String(b.code));
    });
};

const extractEventImpactWatches = (result: AgentTraceRunResponse): EventImpactWatch[] => {
  const seen = new Set<string>();
  const events: EventImpactWatch[] = [];
  extractDiscoverySteps(result)
    .filter((step) => String(step.source || '') === 'event_impact')
    .flatMap((step) => toRecordList(step.events))
    .forEach((event) => {
      const title = String(event.title || '');
      const eventId = String(event.event_id || title);
      const key = eventId || title;
      if (!key || seen.has(key)) return;
      seen.add(key);
      events.push({
        eventId,
        title,
        snippet: String(event.snippet || ''),
        eventType: String(event.event_type || ''),
        maturity: String(event.maturity || 'breaking'),
        impactVariables: toStringList(event.impact_variables),
        watchThemes: toStringList(event.watch_themes),
        validationWindowDays: typeof event.validation_window_days === 'number' ? event.validation_window_days : undefined,
        source: String(event.source || ''),
        url: String(event.url || ''),
        publishedDate: String(event.published_date || ''),
        validationMatches: toRecordList(event.validation_matches).map((match) => ({
          theme: String(match.theme || ''),
          status: String(match.status || ''),
          resultCount: toRecordList(match.results).length,
          titles: toRecordList(match.results).map((item) => String(item.title || '')).filter(Boolean).slice(0, 2),
        })),
      });
    });
  return events;
};

const extractExpertState = (stockSelection: Record<string, unknown> | null): Record<string, unknown> | null => {
  const normalized = normalizeStockSelectionPayload(stockSelection);
  const finalReport = asRecord(normalized?.final_report_json) || {};
  const selCtx = asRecord(normalized?.selection_context) || {};
  return asRecord(finalReport.expert_state) || asRecord(selCtx.expert_state);
};

const SELECTION_STAGE_LABELS: Record<string, string> = {
  selection_start: '选股流水线启动',
  selection_resume_loaded: '断点信息已加载',
  selection_resume_reused_stage: '历史阶段已复用',
  selection_candidate_discovery_done: '候选发现完成',
  selection_market_regime_done: '市场环境识别完成',
  selection_candidate_screening_done: '候选筛选完成',
  selection_deep_dive_done: '单股深度取证完成',
  selection_allocation_done: '组合配置完成',
  selection_adversarial_done: '反方审查完成',
  selection_judge_done: 'Judge 裁决完成',
  selection_expert_graph_done: '多专家图谱生成完成',
  selection_done: '选股流水线完成',
  selection_error: '选股流水线失败',
};

const getLatestSelectionStage = (result: AgentTraceRunResponse): { type: string; label: string } | null => {
  for (let index = result.events.length - 1; index >= 0; index -= 1) {
    const type = String(result.events[index]?.type || '');
    if (type.startsWith('selection_')) {
      return { type, label: SELECTION_STAGE_LABELS[type] || type };
    }
  }
  return null;
};

const getSelectionOrchestrationMode = (stockSelection: Record<string, unknown> | null): string => {
  const normalized = normalizeStockSelectionPayload(stockSelection);
  const finalReport = asRecord(normalized?.final_report_json) || {};
  const selCtx = asRecord(normalized?.selection_context) || {};
  return String(finalReport.orchestration_mode || selCtx.orchestration_mode || 'legacy');
};

const getRuntimeOrchestrationMode = (result: AgentTraceRunResponse): string => {
  const runtimeConfig = asRecord(result.runtime_config) || {};
  return String(runtimeConfig.agent_orchestration_mode || '');
};

const getTraceReportIntent = (result: AgentTraceRunResponse): string => {
  const contextReport = asRecord(asRecord(result.agent_user_context)?.report);
  const plannerIntent = asRecord(result.planner)?.intent;
  const intentResolution = asRecord(asRecord(result.context_summary)?.intent_resolution);
  return String(
    contextReport?.intent
    || intentResolution?.intent
    || plannerIntent
    || '',
  );
};

const inferTraceRoute = (result: AgentTraceRunResponse, fallbackStockCode = ''): Exclude<TraceRoute, 'auto'> => {
  const intent = getTraceReportIntent(result);
  if (result.planner?.research || result.report_quality?.source === "research" || (intent === "qa" && !result.stock_selection?.enabled && !result.risk_gate && !result.composite_verdict)) return 'research';
  if (intent === 'watchlist_scan') return 'selection';
  if (SINGLE_REPORT_INTENT_VALUES.includes(intent)) return 'single';
  if (result.stock_selection?.enabled) return 'selection';
  return fallbackStockCode.trim() ? 'single' : 'selection';
};

const traceRouteLabel = (route: Exclude<TraceRoute, 'auto'> | null, intent?: string): string => {
  if (route === 'research') return '金融研究';
  if (route === 'selection') return '选股 · 候选池';
  if (route === 'single') return '单股 · ' + (TRACE_INTENT_LABELS[String(intent || '')] || '个股分析');
  return '自动识别';
};

const getIntentResolution = (result: AgentTraceRunResponse): Record<string, unknown> | null => (
  asRecord(asRecord(result.context_summary)?.intent_resolution)
);

const getTargetResolution = (result: AgentTraceRunResponse): Record<string, unknown> | null => (
  asRecord(asRecord(result.context_summary)?.target_resolution)
);

const hasCandidateDimension = (groups: CandidateDimensionGroup[], dimensions: string[]): boolean => (
  groups.some((group) => dimensions.includes(group.dimension) && group.candidates.length > 0)
);


/* ═══════════════════════════════════════════════
   Timeline Step UI Primitives
   ═══════════════════════════════════════════════ */

type StepStatus = 'pending' | 'active' | 'done' | 'error';

const StepIcon: React.FC<{ status: StepStatus }> = ({ status }) => {
  if (status === 'done') return <Check className="h-3.5 w-3.5 text-white" />;
  if (status === 'active') return <Loader2 className="h-3.5 w-3.5 animate-spin text-background" />;
  if (status === 'error') return <AlertTriangle className="h-3.5 w-3.5 text-white" />;
  return <Circle className="h-2.5 w-2.5 text-muted-text" />;
};

const StepNode: React.FC<{ status: StepStatus }> = ({ status }) => (
  <div className={cn(
    'relative z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border-2',
    status === 'done' && 'border-success bg-success',
    status === 'active' && 'border-foreground bg-foreground',
    status === 'error' && 'border-danger bg-danger',
    status === 'pending' && 'border-border bg-card',
  )}>
    <StepIcon status={status} />
  </div>
);

const TimelineStep: React.FC<{
  label: string;
  title: string;
  status: StepStatus;
  narrative?: string;
  isLast?: boolean;
  children?: React.ReactNode;
  defaultOpen?: boolean;
}> = ({ label, title, status, narrative, isLast = false, children, defaultOpen = false }) => {
  const [manualOpen, setManualOpen] = useState<boolean | null>(null);
  const open = manualOpen ?? defaultOpen;
  const hasContent = Boolean(children);

  return (
    <div className="relative flex gap-4">
      {/* Vertical line */}
      <div className="flex flex-col items-center">
        <StepNode status={status} />
        {!isLast && <div className="w-px flex-1 bg-border" />}
      </div>

      {/* Content */}
      <div className={cn('min-w-0 flex-1 pb-8', isLast && 'pb-0')}>
        <div className="flex items-baseline gap-2">
          <span className="text-label font-semibold uppercase tracking-wider text-muted-text">{label}</span>
          <h3 className="text-sm font-medium text-foreground">{title}</h3>
        </div>

        {narrative ? (
          <p className="mt-1.5 break-words text-sm leading-relaxed text-secondary-text">{narrative}</p>
        ) : null}

        {hasContent ? (
          <>
            <button
              type="button"
              onClick={() => setManualOpen(!open)}
              className="mt-2 flex items-center gap-1 text-xs text-muted-text transition-colors hover:text-secondary-text"
            >
              <ChevronDown className={cn('h-3 w-3 transition-transform', !open && '-rotate-90')} />
              {open ? '收起详情' : '展开详情'}
            </button>
            {open ? <div className="mt-3">{children}</div> : null}
          </>
        ) : null}
      </div>
    </div>
  );
};

const TracePriceChart = React.lazy(() => import('../components/agent/TracePriceChart'));

const baseReportComponents = {
  table: ({ children }: React.ComponentProps<'table'>) => (
    <div className="my-4 max-w-full overflow-x-auto rounded-lg border border-border" tabIndex={0} role="region" aria-label="报告表格">
      <table className="w-full border-collapse text-[13px] leading-6">{children}</table>
    </div>
  ),
};

const researchComponents: Components = {
  table: ({ node, children }) => {
    const head = node?.children.find(child => child.type === 'element' && child.tagName === 'thead');
    const row = head?.type === 'element' && head.children.find(child => child.type === 'element' && child.tagName === 'tr');
    const labels = row && row.type === 'element' ? row.children.flatMap(cell =>
      cell.type === 'element' && cell.tagName === 'th' && cell.children[0]?.type === 'text'
        ? [cell.children[0].value] : []) : [];
    if (labels.join('|') !== '公司|关系类型|核对结果|原文') {
      return <baseReportComponents.table>{children}</baseReportComponents.table>;
    }
    return (
      <div className="research-filings my-4">
        <table aria-label="公司公告核对" className="w-full border-collapse text-[13px] leading-6">{children}</table>
      </div>
    );
  },
  a: ({ children, href }: React.ComponentProps<'a'>) => (
    <a href={href} target={href?.match(/^https?:\/\//i) ? '_blank' : undefined} rel="noopener noreferrer">
      {children}
    </a>
  ),
};

function ResearchChecks({ audit, checks }: { audit: Record<string, unknown> | null; checks: string[] }) {
  const steps = toRecordList(audit?.steps).filter(step => typeof step.goal === 'string');
  const stages = toRecordList(audit?.stages);
  const phases = Array.from(new Set(stages.map(item => item.stage).filter((name): name is string => typeof name === 'string')));
  if (!steps.length) {
    return <ol className="list-decimal space-y-2 pl-5 text-sm">{checks.map(check => <li key={check}>{check}</li>)}</ol>;
  }
  return (
    <section aria-label="核查进度" className="text-sm">
      {phases.length > 0 && <p className="mb-3 text-xs leading-6 text-secondary-text">{phases.join(' → ')}</p>}
      <ul className="divide-y divide-border/60 border-y border-border">
        {steps.map((step, index) => (
          <li key={index} className="flex items-baseline gap-4 py-2.5">
            <span className={`shrink-0 text-xs font-medium ${step.covered ? 'text-success' : 'text-warning'}`}>
              {step.covered ? '已有资料' : '证据不足'}
            </span>
            <span className="min-w-0 break-words leading-6">{String(step.goal)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

const markdownProseClass = [
  'mx-auto max-w-[780px] text-[14px] leading-7 text-foreground [overflow-wrap:anywhere]',
  '[&>*:first-child]:mt-0',
  '[&_h1]:mb-3 [&_h1]:mt-8 [&_h1]:text-xl [&_h1]:font-semibold',
  '[&_h2]:mb-2 [&_h2]:mt-7 [&_h2]:text-lg [&_h2]:font-semibold',
  '[&_h3]:mb-2 [&_h3]:mt-6 [&_h3]:text-[15px] [&_h3]:font-semibold',
  '[&_h4]:mb-1.5 [&_h4]:mt-5 [&_h4]:text-sm [&_h4]:font-semibold',
  '[&_p]:my-3 [&_strong]:font-semibold [&_strong]:text-foreground',
  '[&_a]:text-primary-text [&_a]:underline [&_a]:underline-offset-2',
  '[&_ul]:my-3 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:my-3 [&_ol]:list-decimal [&_ol]:pl-5 [&_li]:my-1 [&_li]:marker:text-muted-text',
  '[&_blockquote]:my-4 [&_blockquote]:border-l-2 [&_blockquote]:border-primary/40 [&_blockquote]:pl-4 [&_blockquote]:text-secondary-text',
  '[&_hr]:my-6 [&_hr]:border-border',
  '[&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_code]:py-0.5 [&_code]:font-mono [&_code]:text-[12px]',
  '[&_pre]:my-4 [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-muted [&_pre]:p-3',
  '[&_th]:bg-muted [&_th]:whitespace-nowrap [&_td]:min-w-24 [&_td]:align-top [&_td:first-child]:min-w-20 [&_tr:last-child_td]:border-0',
  '[&_th]:border-b [&_th]:border-border [&_th]:px-3 [&_th]:py-2 [&_th]:text-left [&_th]:text-xs [&_th]:font-medium [&_th]:text-muted-text',
  '[&_td]:border-b [&_td]:border-border/70 [&_td]:px-3 [&_td]:py-2 [&_td]:tabular-nums',
].join(' ');

const SessionConversation: React.FC<{
  runs: AgentTraceThreadRun[];
  activeRunId: string;
  onSelectRun: (run: AgentTraceThreadRun) => void;
  onOpenReport: (run: AgentTraceThreadRun) => void;
  onNewSession: () => void;
}> = ({ runs, activeRunId, onSelectRun, onOpenReport, onNewSession }) => {
  if (runs.length < 2) return null;
  return (
    <section
      aria-label="会话记录"
      className="mt-5 rounded-xl border border-border bg-background/60 p-4"
    >
      <div className="mb-3 flex items-center justify-between gap-3">
        <p className="text-[12px] font-medium text-foreground">会话记录</p>
        <div className="flex items-center gap-2">
          <span className="text-[11px] text-muted-text">共 {runs.length} 轮</span>
          <button
            type="button"
            onClick={onNewSession}
            className="inline-flex items-center gap-1 rounded-md border border-border bg-card px-2 py-1 text-[11px] text-secondary-text transition-colors hover:text-foreground"
          >
            <Plus className="h-3 w-3" />
            开启新对话
          </button>
        </div>
      </div>
      <div className="space-y-4">
        {runs.map((run, index) => {
          const active = run.run_id === activeRunId;
          return (
            <div
              key={run.run_id || `${run.created_at}-${index}`}
              className={cn('space-y-2 rounded-lg p-1.5 transition-colors', active && 'bg-card ring-1 ring-border')}
            >
              <div className="flex justify-end">
                <div className="max-w-[85%] rounded-2xl rounded-br-md bg-primary px-4 py-2 text-sm leading-6 text-primary-foreground">
                  <p className="whitespace-pre-wrap break-words">{run.message || '（未记录问题）'}</p>
                  <p className="mt-1 text-[10px] text-primary-foreground/70">
                    第 {index + 1} 轮 · {formatHistoryTime(run.created_at)}
                  </p>
                </div>
              </div>
              <div className="flex justify-start">
                <div className="max-w-[85%] rounded-2xl rounded-bl-md border border-border bg-card px-4 py-2 text-sm leading-6 text-foreground">
                  <p className="text-xs leading-5 text-secondary-text">
                    {run.status === 'success'
                      ? '本轮分析已完成，报告不在对话中展开。'
                      : '本轮运行失败，可查看完整 Trace 排查。'}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2">
                    <span className={cn('text-[10px]', run.status === 'success' ? 'text-success' : 'text-danger')}>
                      {run.status === 'success' ? '成功' : '失败'}
                    </span>
                    <div className="flex items-center gap-1">
                      {run.status === 'success' ? (
                        <button
                          type="button"
                          onClick={() => onOpenReport(run)}
                          aria-label={`查看第 ${index + 1} 轮报告`}
                          className="rounded-md border border-border bg-background px-2 py-1 text-[11px] text-secondary-text transition-colors hover:text-foreground"
                        >
                          查看报告
                        </button>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => onSelectRun(run)}
                        aria-label={`查看第 ${index + 1} 轮完整 Trace`}
                        className={cn(
                          'rounded-md px-2 py-1 text-[11px] transition-colors',
                          active
                            ? 'bg-primary-soft text-primary-text'
                            : 'text-secondary-text hover:bg-muted hover:text-foreground',
                        )}
                      >
                        {active ? '当前查看' : '查看完整 Trace'}
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
};

/* ═══════════════════════════════════════════════
   Main Page Component
   ═══════════════════════════════════════════════ */

function ResearchChart({ data }: { data: Record<string, unknown> | null }) {
  if (!data || !Array.isArray(data.closes)) return null;
  const rows = data.closes.map(item => ({ date: String(item?.date), close: Number(item?.close) }));
  if (rows.length < 2 || rows.some(item => !Number.isFinite(item.close))) return null;
  const min = Math.min(...rows.map(item => item.close));
  const span = Math.max(...rows.map(item => item.close)) - min;
  const points = rows.map(({ close }, index) =>
    (8 + 584 * index / (rows.length - 1)) + ',' + (span ? 114 - 104 * (close - min) / span : 62));
  return (
    <figure className="mb-5 border-b border-border pb-4 text-sm">
      <figcaption className="flex justify-between font-medium">
        <span>{String(data.code)} · 收盘价</span><span>区间涨跌幅 {String(data.return_pct)}%</span>
      </figcaption>
      <svg viewBox="0 0 600 124" className="mt-2 w-full text-primary" role="img" aria-label="区间收盘价走势">
        <polyline points={points.join(' ')} stroke="currentColor" strokeWidth="2" fill="none" />
        {points.map((point, i) => <circle key={rows[i].date} cx={point.split(',')[0]} cy={point.split(',')[1]} r="4" fill="transparent">
          <title>{rows[i].date} · {rows[i].close}</title>
        </circle>)}
      </svg>
      <div className="flex justify-between text-xs text-muted-text">
        <span>{rows[0].date} · {rows[0].close}</span>
        <span>{rows.at(-1)?.date} · {rows.at(-1)?.close}</span>
      </div>
    </figure>
  );
}

const AgentTracePage: React.FC = () => {
  const navigate = useNavigate();
  const { sessionId: routeSessionId } = useParams<{ sessionId?: string }>();
  const [message, setMessage] = useState(DEFAULT_PROMPT);
  const [stockCode, setStockCode] = useState(DEFAULT_STOCK_CODE);
  const [accounts, setAccounts] = useState<PortfolioAccountItem[]>([]);
  const [selectedAccountId, setSelectedAccountId] = useState<string>('');
  const [reportIntent, setReportIntent] = useState('auto');
  const [analysisRoute, setAnalysisRoute] = useState<TraceRoute>('auto');
  const routeFromHistory = useRef(false);
  const [candidateDiscoveryMode, setCandidateDiscoveryMode] = useState<'thesis_desk_committee'>('thesis_desk_committee');
  const [initialProfile] = useState(loadInvestorProfile);
  const [riskPreference, setRiskPreference] = useState(initialProfile.riskPreference);
  const [tradingHorizon, setTradingHorizon] = useState(initialProfile.tradingHorizon);
  const [maxSinglePositionPct, setMaxSinglePositionPct] = useState(initialProfile.maxSinglePositionPct);
  const [maxTotalEquityExposurePct, setMaxTotalEquityExposurePct] = useState(initialProfile.maxTotalEquityExposurePct);
  const [maxAcceptableDrawdownPct, setMaxAcceptableDrawdownPct] = useState(initialProfile.maxAcceptableDrawdownPct);
  const [defaultStopLossPct, setDefaultStopLossPct] = useState(initialProfile.defaultStopLossPct);
  const [investorNotes, setInvestorNotes] = useState(initialProfile.investorNotes);
  const [profileOpen, setProfileOpen] = useState(false);
  const [activeTab, setActiveTab] = useState<TraceTab>('verdict');
  const [runningQuestion, setRunningQuestion] = useState('');
  const [injectPortfolioContext, setInjectPortfolioContext] = useState(true);
  const [result, setResult] = useState<AgentTraceRunResponse | null>(null);
  const [selectedToolIndex, setSelectedToolIndex] = useState(0);
  const [error, setError] = useState<ParsedApiError | null>(null);
  const [running, setRunning] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [traceStatus, setTraceStatus] = useState<TraceStatus>('idle');
  const [activeStep, setActiveStep] = useState('L1');
  const [statusMessage, setStatusMessage] = useState('等待运行');
  const [historyItems, setHistoryItems] = useState<TraceHistoryItem[]>(loadTraceHistory);
  const historyIndex = useRef(historyItems);
  useEffect(() => { historyIndex.current = historyItems; }, [historyItems]);
  const [threads, setThreads] = useState<AgentTraceThread[]>([]);
  const [threadRuns, setThreadRuns] = useState<AgentTraceThreadRun[]>([]);
  const [activeRunId, setActiveRunId] = useState('');
  const [desktopCollapsed, setDesktopCollapsed] = useState(loadHistoryCollapsed);
  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);
  const [compact, setCompact] = useState(() => window.matchMedia?.('(max-width: 1023px)').matches ?? false);
  const historyCollapsed = compact ? !mobileHistoryOpen : desktopCollapsed;
  const questionRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const query = window.matchMedia?.('(max-width: 1023px)');
    const updateLayout = () => setCompact(query.matches);
    query?.addEventListener('change', updateLayout);
    return () => query?.removeEventListener('change', updateLayout);
  }, []);
  const [showConfig, setShowConfig] = useState(false);
  const [runtimeConfig, setRuntimeConfig] = useState<Record<string, unknown> | null>(null);
  const activeRunSessionIdRef = useRef<string | null>(null);
  const historyRequest = useRef(0);
  const selectedHistoryRoute = useRef('');
  const loadingHistory = traceStatus === 'loading';
  const detailsId = result?.details_run_id;
  const needsDetails = Boolean(detailsId && !loadingHistory && (activeTab === 'chain' || activeTab === 'observability'));
  const [detailsFailure, setDetailsFailure] = useState('');
  const [detailsRetry, setDetailsRetry] = useState(0);
  useEffect(() => {
    if (!detailsId || !needsDetails) return;
    let active = true;
    setDetailsFailure('');
    agentApi.getTraceRun(detailsId, false).then(item => {
      if (!active) return;
      if (item.run_id !== detailsId || item.result.details_run_id) throw new Error('Trace run mismatch');
      setResult(current => current?.details_run_id === detailsId
        ? { ...item.result, runtime_config: current.runtime_config || item.result.runtime_config }
        : current);
    }).catch(() => { if (active) setDetailsFailure(detailsId); });
    return () => { active = false; };
  }, [detailsId, needsDetails, detailsRetry]);
  const runtimeConfigRef = useRef<Record<string, unknown> | null>(null);
  const activeRunMetaRef = useRef<{
    message: string;
    stockCode: string;
    accountId?: number;
    startedAt: string;
    route: TraceRoute;
  }>({ message: DEFAULT_PROMPT, stockCode: DEFAULT_STOCK_CODE, startedAt: '', route: 'auto' });

  const hydrateTraceSessionFromBackend = useCallback((sessionId: string, fallback?: TraceHistoryItem) => {
    const request = ++historyRequest.current;
    setError(null);
    const placeholder = fallback?.result || createEmptyTraceResult();
    setResult({
      ...placeholder,
      session_id: sessionId,
      runtime_config: runtimeConfigRef.current || placeholder.runtime_config,
    });
    setTraceStatus('loading');
    agentApi.getTraceSession(sessionId)
      .then((item) => {
        if (request !== historyRequest.current) return;
        const next: TraceHistoryItem = {
          ...item,
          accountId: item.accountId ?? undefined,
          result: { ...item.result, runtime_config: runtimeConfigRef.current || item.result.runtime_config },
        };
        setResult(next.result);
        setSelectedToolIndex(0);
        setError(null);
        setTraceStatus(next.status === 'success' ? 'done' : 'error');
        setStatusMessage(next.status === 'success' ? '已加载历史报告' : '上次分析未完成');
        setActiveRunId(next.run_id || traceRunIdFromArtifactDir(next.result.artifact_dir));
        setMessage(next.message);
        setStockCode(next.stockCode);
        routeFromHistory.current = true;
        setAnalysisRoute(next.route || inferTraceRoute(next.result, next.stockCode));
        setReportIntent(getTraceReportIntent(next.result) || 'auto');
        setSelectedAccountId(next.accountId ? String(next.accountId) : '');
        setHistoryItems((items) => persistTraceHistory(items, next));
      })
      .catch((err) => {
        if (request !== historyRequest.current) return;
        if (fallback) {
          setResult({ ...fallback.result, runtime_config: runtimeConfigRef.current || fallback.result.runtime_config });
          setTraceStatus(fallback.status === 'success' ? 'done' : 'error');
          setStatusMessage('完整报告读取失败，仅显示本机摘要');
          setMessage(fallback.message);
          setStockCode(fallback.stockCode);
          routeFromHistory.current = true;
          setAnalysisRoute(fallback.route || inferTraceRoute(fallback.result, fallback.stockCode));
          setReportIntent(getTraceReportIntent(fallback.result) || 'auto');
          setSelectedAccountId(fallback.accountId ? String(fallback.accountId) : '');
        } else {
          setError(getParsedApiError(err));
          setTraceStatus('error');
          setStatusMessage('未找到该 Trace 记录');
        }
      });
  }, []);

  const refreshTraceThreads = useCallback(async () => {
    if (typeof agentApi.listTraceThreads !== 'function') return false;
    try {
      const response = await agentApi.listTraceThreads(TRACE_HISTORY_LIMIT);
      setThreads(Array.isArray(response?.threads) ? response.threads : []);
      return Boolean(response?.threads?.length);
    } catch {
      // Thread grouping is an enhancement; keep the local index when it is unavailable.
      return false;
    }
  }, []);

  useEffect(() => {
    let alive = true;
    refreshTraceThreads().then(hasThreads => {
      if (!alive || hasThreads) return;
      return agentApi.listTraceSessions(TRACE_HISTORY_LIMIT)
      .then((response) => {
        if (!alive) return;
        const serverItems = Array.isArray(response?.sessions) ? response.sessions : [];
        setHistoryItems((items) => {
          const merged = mergeTraceHistory(items, serverItems);
          saveTraceHistory(merged);
          return merged;
        });
      })
      .catch(() => {
        // Server history is a recovery path; keep the local index if it is unavailable.
      });
    });
    return () => { alive = false; };
  }, [refreshTraceThreads]);

  useEffect(() => {
    const sessionId = normalizeTraceSessionId(routeSessionId);
    const selected = selectedHistoryRoute.current;
    selectedHistoryRoute.current = '';
    if (selected && selected === sessionId) return;
    historyRequest.current += 1;
    if (!sessionId) {
      if (!activeRunSessionIdRef.current) {
        setResult(null);
        setTraceStatus('idle');
        setError(null);
      }
      return;
    }
    if (activeRunSessionIdRef.current === sessionId) return;
    setActiveTab('verdict');
    const historyItem = historyIndex.current.find((item) => item.id === sessionId || item.result.session_id === sessionId);
    if (!historyItem || shouldLoadFullTraceFromBackend(historyItem)) {
      hydrateTraceSessionFromBackend(sessionId, historyItem);
      return;
    }
    setResult({ ...historyItem.result, runtime_config: runtimeConfigRef.current || historyItem.result.runtime_config });
    setSelectedToolIndex(0);
    setError(null);
    setTraceStatus(historyItem.status === 'success' ? 'done' : 'error');
    setStatusMessage(historyItem.status === 'success' ? '已加载历史' : '已加载失败记录');
    setMessage(historyItem.message);
    setStockCode(historyItem.stockCode);
    routeFromHistory.current = true;
    setAnalysisRoute(historyItem.route || inferTraceRoute(historyItem.result, historyItem.stockCode));
    setReportIntent(getTraceReportIntent(historyItem.result) || 'auto');
    setSelectedAccountId(historyItem.accountId ? String(historyItem.accountId) : '');
  }, [routeSessionId, hydrateTraceSessionFromBackend]);

  const activeSessionId = normalizeTraceSessionId(routeSessionId) || result?.session_id || '';

  useEffect(() => {
    if (!activeSessionId) {
      setThreadRuns([]);
      setActiveRunId('');
      return;
    }
    const thread = threads.find((item) => item.session_id === activeSessionId);
    if (!thread) return;
    setThreadRuns(thread.runs);
    setActiveRunId((current) => (
      current && thread.runs.some((run) => run.run_id === current) ? current : thread.latest_run_id
    ));
  }, [threads, activeSessionId]);

  const displayThreads = useMemo<AgentTraceThread[]>(() => {
    if (threads.length) return threads;
    const grouped = new Map<string, TraceHistoryItem[]>();
    historyItems.forEach((item) => {
      const sessionId = item.result.session_id || item.id;
      if (!sessionId) return;
      const bucket = grouped.get(sessionId) || [];
      bucket.push(item);
      grouped.set(sessionId, bucket);
    });
    return [...grouped.entries()]
      .map(([sessionId, items]) => {
        const ordered = [...items].sort((a, b) => traceHistoryTimestamp(a) - traceHistoryTimestamp(b));
        const latest = ordered[ordered.length - 1];
        return {
          session_id: sessionId,
          title: latest.message,
          round_count: ordered.length,
          latest_status: latest.status,
          latest_run_id: latest.run_id || traceRunIdFromArtifactDir(latest.result.artifact_dir),
          created_at: ordered[0].createdAt,
          last_active: latest.createdAt,
          runs: ordered.map((item) => ({
            run_id: item.run_id || traceRunIdFromArtifactDir(item.result.artifact_dir) || `${sessionId}-${item.createdAt}`,
            session_id: sessionId,
            created_at: item.createdAt,
            message: item.message,
            stock_code: item.stockCode,
            account_id: item.accountId,
            status: item.status,
            artifact_dir: item.result.artifact_dir || '',
          })),
        };
      })
      .sort((a, b) => new Date(b.last_active).getTime() - new Date(a.last_active).getTime());
  }, [threads, historyItems]);

  const resultSessionId = result?.session_id;
  useEffect(() => {
    if (!resultSessionId) return;
    setActiveStep('L1');
  }, [resultSessionId]);

  useEffect(() => {
    let alive = true;
    portfolioApi.getAccounts()
      .then((response) => { if (alive) { setAccounts(response.accounts); if (response.accounts.length === 1) setSelectedAccountId(String(response.accounts[0].id)); } })
      .catch(() => { if (alive) setAccounts([]); });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    let alive = true;
    agentApi.getRuntimeConfig()
      .then((response) => {
        if (alive) {
          const next = asRecord(response.runtime_config);
          runtimeConfigRef.current = next;
          setRuntimeConfig(next);
        }
      })
      .catch(() => {
        if (alive) {
          runtimeConfigRef.current = null;
          setRuntimeConfig(null);
        }
      });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (!runtimeConfig) return;
    setResult((prev) => (prev ? { ...prev, runtime_config: runtimeConfig } : prev));
  }, [runtimeConfig, result?.session_id]);

  const selectedTool = result?.tool_calls[selectedToolIndex] ?? null;

  const handleRouteChange = (route: TraceRoute) => {
    routeFromHistory.current = false;
    setAnalysisRoute(route);
    if (route === 'research') {
      setReportIntent('qa');
      setStockCode('');
    } else if (route === 'selection') {
      setReportIntent('watchlist_scan');
      setStockCode('');
    } else if (route === 'single') {
      setReportIntent((previous) => SINGLE_REPORT_INTENT_VALUES.includes(previous) ? previous : 'entry_analysis');
    } else {
      setReportIntent('auto');
    }
  };

  const reportIntentOptions = analysisRoute === 'selection'
    ? REPORT_INTENT_OPTIONS.filter((option) => option.value === 'watchlist_scan')
    : analysisRoute === 'single'
      ? REPORT_INTENT_OPTIONS.filter((option) => SINGLE_REPORT_INTENT_VALUES.includes(option.value))
      : REPORT_INTENT_OPTIONS;

  const routeHelp = analysisRoute === 'research'
    ? '按问题查证，支持市场、行业、比较与知识问答。'
    : analysisRoute === 'selection'
    ? '按条件筛选候选股，不使用单只股票代码。'
    : analysisRoute === 'single'
      ? '请在问题或配置中填写股票代码。'
      : '根据问题自动选择金融研究、选股或单股分析。';

  const handleNewSession = () => {
    if (running) return;
    historyRequest.current += 1;
    setMobileHistoryOpen(false);
    setMessage('');
    setStockCode('');
    handleRouteChange('auto');
    questionRef.current?.focus();
    activeRunSessionIdRef.current = null;
    setResult(null);
    setSelectedToolIndex(0);
    setError(null);
    setTraceStatus('idle');
    setStatusMessage('等待运行');
    setThreadRuns([]);
    setActiveRunId('');
    setRunningQuestion('');
    navigate('/agent-trace', { replace: false });
  };

  const handleRun = async (options?: {
    resumeFromSessionId?: string;
    sessionIdOverride?: string;
    messageOverride?: string;
    stockCodeOverride?: string;
    accountIdOverride?: number | null;
    routeOverride?: TraceRoute;
    reportIntentOverride?: string;
  }) => {
    const sessionId = options?.sessionIdOverride
      || normalizeTraceSessionId(routeSessionId)
      || result?.session_id
      || createTraceSessionId();
    historyRequest.current += 1;
    setMobileHistoryOpen(false);
    activeRunSessionIdRef.current = sessionId;
    setActiveRunId('');
    const runMessage = options?.messageOverride ?? message;
    const runStockCode = options?.stockCodeOverride ?? stockCode;
    const runRoute = options?.routeOverride ?? analysisRoute;
    const runReportIntent = options?.reportIntentOverride ?? reportIntent;
    const effectiveReportIntent = runRoute === 'research' ? 'qa' : runRoute === 'selection'
      ? 'watchlist_scan'
      : runRoute === 'single'
        ? (SINGLE_REPORT_INTENT_VALUES.includes(runReportIntent) ? runReportIntent : 'entry_analysis')
        : (runReportIntent === 'auto' ? undefined : runReportIntent);
    const selectedAccountNumber = options?.accountIdOverride !== undefined
      ? (options.accountIdOverride ?? undefined)
      : (selectedAccountId ? Number(selectedAccountId) : undefined);
    const stockCodeToSend = runRoute === 'selection'
      ? undefined
      : shouldSendStockCode(runMessage, runStockCode) ? runStockCode.trim() : undefined;
    activeRunMetaRef.current = { message: runMessage, stockCode: runStockCode, accountId: selectedAccountNumber, startedAt: new Date().toISOString(), route: runRoute };
    setRunningQuestion(runMessage);
    const shouldInjectPortfolioContext = injectPortfolioContext || selectedAccountNumber != null;
    navigate(`/agent-trace/${encodeURIComponent(sessionId)}`, { replace: false });
    setRunning(true);
    setActiveTab('chain');
    setTraceStatus('running');
    setStatusMessage('正在准备上下文...');
    setError(null);
    setSelectedToolIndex(0);
    setResult({ ...createEmptyTraceResult(), session_id: sessionId, runtime_config: runtimeConfig });
    try {
      const response = await agentApi.traceStream({
        session_id: sessionId,
        message: runMessage,
        account_id: selectedAccountNumber,
        stock_code: stockCodeToSend,
        inject_portfolio_context: shouldInjectPortfolioContext,
        analysis_mode: 'planning_execute',
        report_intent: effectiveReportIntent,
        risk_preference: riskPreference,
        trading_horizon: tradingHorizon,
        max_single_position_pct: parseOptionalPercent(maxSinglePositionPct),
        max_total_equity_exposure_pct: parseOptionalPercent(maxTotalEquityExposurePct),
        max_acceptable_drawdown_pct: parseOptionalPercent(maxAcceptableDrawdownPct),
        default_stop_loss_pct: parseOptionalPercent(defaultStopLossPct),
        investor_notes: investorNotes.trim() || undefined,
        candidate_discovery_mode: runRoute === 'single' || runRoute === 'research' ? undefined : candidateDiscoveryMode,
        resume_from_session_id: options?.resumeFromSessionId,
      });
      await consumeTraceStream(response);
    } catch (err) {
      setError(getParsedApiError(err));
      setTraceStatus('error');
      setStatusMessage(err instanceof Error ? err.message : 'Trace 运行失败');
    } finally {
      activeRunSessionIdRef.current = null;
      setRunning(false);
    }
  };

  const handleResumeCurrentTrace = async () => {
    const sourceSessionId = result?.session_id || normalizeTraceSessionId(routeSessionId);
    if (!sourceSessionId || running) return;
    await handleRun({
      sessionIdOverride: sourceSessionId,
      resumeFromSessionId: sourceSessionId,
    });
  };

  const applyTraceHistoryItem = (item: TraceHistoryItem, runId?: string) => {
    setResult({ ...item.result, runtime_config: runtimeConfigRef.current || runtimeConfig || item.result.runtime_config });
    setSelectedToolIndex(0);
    setError(null);
    setTraceStatus(item.status === 'success' ? 'done' : 'error');
    setStatusMessage(item.status === 'success' ? '已加载历史' : '已加载失败记录');
    setMessage(item.message);
    setStockCode(item.stockCode);
    routeFromHistory.current = true;
    setAnalysisRoute(item.route || inferTraceRoute(item.result, item.stockCode));
    setSelectedAccountId(item.accountId ? String(item.accountId) : '');
    if (runId) setActiveRunId(runId);
    const investor = (item.result.context_summary?.investor || {}) as Record<string, unknown>;
    const plannerIntent = item.result.planner?.intent;
    setReportIntent(typeof plannerIntent === 'string' ? plannerIntent : (getTraceReportIntent(item.result) || 'auto'));
    setRiskPreference(typeof investor.risk_preference === 'string' ? investor.risk_preference : 'balanced');
    setTradingHorizon(typeof investor.trading_horizon === 'string' ? investor.trading_horizon : 'long_term');
    setMaxSinglePositionPct(formatPercentInput(investor.max_single_position_pct));
    setMaxTotalEquityExposurePct(formatPercentInput(investor.max_total_equity_exposure_pct));
    setMaxAcceptableDrawdownPct(formatPercentInput(investor.max_acceptable_drawdown_pct));
    setDefaultStopLossPct(formatPercentInput(investor.default_stop_loss_pct));
  };

  const handleSelectHistory = (item: TraceHistoryItem) => {
    const sessionId = item.result.session_id || item.id;
    if (sessionId) {
      navigate(`/agent-trace/${encodeURIComponent(sessionId)}`, { replace: false });
    }
    if (shouldLoadFullTraceFromBackend(item) && sessionId) {
      hydrateTraceSessionFromBackend(sessionId, item);
      return;
    }
    applyTraceHistoryItem(item, item.run_id);
  };

  const findLocalHistoryItem = (sessionId: string): TraceHistoryItem | undefined => (
    historyItems.find((item) => (item.result.session_id || item.id) === sessionId)
  );

  const loadThreadRunFromBackend = (thread: AgentTraceThread, run: AgentTraceThreadRun): boolean => {
    if (typeof agentApi.getTraceRun !== 'function') return false;
    const request = ++historyRequest.current;
    setError(null);
    setTraceStatus('loading');
    agentApi.getTraceRun(run.run_id)
      .then((item) => {
        if (request !== historyRequest.current) return;
        applyTraceHistoryItem({ ...item, accountId: item.accountId ?? undefined }, run.run_id);
      })
      .catch(() => {
        if (request !== historyRequest.current) return;
        const localItem = findLocalHistoryItem(thread.session_id);
        if (localItem && localItem.run_id === run.run_id && !shouldLoadFullTraceFromBackend(localItem)) {
          handleSelectHistory(localItem);
        } else if (run.run_id !== thread.latest_run_id) {
          setTraceStatus('error');
          setStatusMessage('该轮报告读取失败，请重新选择该轮。');
          setResult({ ...createEmptyTraceResult(), session_id: thread.session_id });
        } else {
          hydrateTraceSessionFromBackend(thread.session_id, localItem);
        }
      });
    return true;
  };

  const handleSelectThread = (thread: AgentTraceThread) => {
    if (running) return;
    setActiveTab('verdict');
    setMobileHistoryOpen(false);
    historyRequest.current += 1;
    selectedHistoryRoute.current = thread.session_id === routeSessionId ? '' : thread.session_id;
    navigate(`/agent-trace/${encodeURIComponent(thread.session_id)}`, { replace: false });
    setThreadRuns(thread.runs);
    const latestRun = thread.runs[thread.runs.length - 1];
    setActiveRunId(latestRun?.run_id || '');
    if (latestRun?.run_id && latestRun.artifact_dir && loadThreadRunFromBackend(thread, latestRun)) return;
    const localItem = findLocalHistoryItem(thread.session_id);
    if (localItem) {
      handleSelectHistory(localItem);
      return;
    }
    hydrateTraceSessionFromBackend(thread.session_id);
  };

  const handleSelectThreadRun = (thread: AgentTraceThread, run: AgentTraceThreadRun) => {
    if (running) return;
    setActiveTab('verdict');
    setMobileHistoryOpen(false);
    selectedHistoryRoute.current = thread.session_id === routeSessionId ? '' : thread.session_id;
    navigate(`/agent-trace/${encodeURIComponent(thread.session_id)}`, { replace: false });
    setThreadRuns(thread.runs);
    setActiveRunId(run.run_id);
    if (run.run_id && run.artifact_dir && loadThreadRunFromBackend(thread, run)) return;
    hydrateTraceSessionFromBackend(thread.session_id);
  };

  const dropTraceRunFromState = (runId: string, sessionId: string) => {
    setHistoryItems((items) => {
      const next = items.filter((item) => {
        const itemRunId = item.run_id || traceRunIdFromArtifactDir(item.result.artifact_dir);
        if (itemRunId) return itemRunId !== runId;
        return (item.result.session_id || item.id) !== sessionId;
      });
      saveTraceHistory(next);
      return next;
    });
    setThreads((items) => items.flatMap((thread) => {
      if (thread.session_id !== sessionId) return [thread];
      const remaining = thread.runs.filter((run) => run.run_id !== runId);
      if (!remaining.length) return [];
      const latest = remaining[remaining.length - 1];
      return [{
        ...thread,
        runs: remaining,
        round_count: remaining.length,
        latest_run_id: latest.run_id,
        latest_status: latest.status,
        last_active: latest.created_at,
        title: latest.message,
      }];
    }));
    setThreadRuns((runs) => runs.filter((run) => run.run_id !== runId));
  };

  const leaveDeletedRun = (sessionId: string) => {
    setResult(null);
    setTraceStatus('idle');
    setStatusMessage('报告已删除');
    setActiveRunId('');
    historyRequest.current += 1;
    if (normalizeTraceSessionId(routeSessionId) === sessionId) {
      selectedHistoryRoute.current = '';
      navigate('/agent-trace', { replace: false });
    }
  };

  const handleDeleteRun = async (runId: string, sessionId: string) => {
    if (running || deleting) return;
    if (!runId) {
      setError(createParsedApiError({
        title: '删除失败',
        message: '这条记录缺少可删除的服务端标识，请刷新页面后重试。',
        category: 'unknown',
      }));
      return;
    }
    if (!window.confirm('永久删除这条报告？服务器上的 Trace 文件会被删除，无法恢复。')) return;
    setDeleting(true);
    setError(null);
    try {
      if (typeof agentApi.deleteTraceRun === 'function') {
        await agentApi.deleteTraceRun(runId);
      }
      const wasActive = activeRunId === runId;
      dropTraceRunFromState(runId, sessionId);
      if (wasActive) leaveDeletedRun(sessionId);
      void refreshTraceThreads();
    } catch (err) {
      const parsed = getParsedApiError(err);
      if (parsed.status === 404) {
        // Already deleted on the server: still drop the stale local index entry.
        const wasActive = activeRunId === runId;
        dropTraceRunFromState(runId, sessionId);
        if (wasActive) leaveDeletedRun(sessionId);
        void refreshTraceThreads();
        return;
      }
      setError(parsed);
    } finally {
      setDeleting(false);
    }
  };

  const handleDeleteAllTraces = async () => {
    if (running || deleting) return;
    const runIds = Array.from(new Set(
      displayThreads.flatMap((thread) => thread.runs.map((run) => run.run_id)).filter(Boolean),
    ));
    if (!runIds.length) {
      saveTraceHistory([]);
      setHistoryItems([]);
      setThreads([]);
      setThreadRuns([]);
      return;
    }
    if (!window.confirm(`永久删除全部 ${runIds.length} 条报告？服务器上的 Trace 文件会被删除，无法恢复。`)) return;
    setDeleting(true);
    setError(null);
    const failed: string[] = [];
    for (const runId of runIds) {
      try {
        if (typeof agentApi.deleteTraceRun === 'function') {
          await agentApi.deleteTraceRun(runId);
        }
      } catch (err) {
        // 404 means the artifact is already gone; only real failures should block the local reset.
        if (getParsedApiError(err).status !== 404) failed.push(runId);
      }
    }
    if (failed.length) {
      setError(createParsedApiError({
        title: '部分记录删除失败',
        message: `有 ${failed.length} 条记录未能删除，可能已被删除或不属于当前账号，请刷新后重试。`,
        category: 'http_error',
      }));
      await refreshTraceThreads();
      setHistoryItems(loadTraceHistory());
    } else {
      saveTraceHistory([]);
      setHistoryItems([]);
      setThreads([]);
      setThreadRuns([]);
      setResult(null);
      setTraceStatus('idle');
      setStatusMessage('报告已删除');
      setActiveRunId('');
      historyRequest.current += 1;
      if (routeSessionId) {
        selectedHistoryRoute.current = '';
        navigate('/agent-trace', { replace: false });
      }
      void refreshTraceThreads();
    }
    setDeleting(false);
  };

  const handleResumeThread = async (thread: AgentTraceThread) => {
    if (running) return;
    const latestRun = thread.runs[thread.runs.length - 1];
    if (!latestRun) return;
    await handleRun({
      sessionIdOverride: thread.session_id,
      resumeFromSessionId: latestRun.artifact_dir ? thread.session_id : undefined,
      messageOverride: latestRun.message,
      routeOverride: 'auto',
      reportIntentOverride: 'auto',
      stockCodeOverride: latestRun.stock_code,
      accountIdOverride: latestRun.account_id ?? null,
    });
  };

  const consumeTraceStream = async (response: Response) => {
    const reader = response.body?.getReader();
    if (!reader) throw new Error('No response body');
    const decoder = new TextDecoder();
    let buffer = '';
    const processLine = (line: string) => {
      if (!line.startsWith('data: ')) return;
      const payload = line.slice(6).trim();
      if (!payload) return;
      const event = JSON.parse(payload) as TraceStreamEvent;
      applyTraceEvent(event);
    };
    while (true) {
      const { value, done } = await reader.read();
      if (value) {
        buffer += decoder.decode(value, { stream: !done });
        let idx = buffer.indexOf('\n');
        while (idx >= 0) {
          processLine(buffer.slice(0, idx).trimEnd());
          buffer = buffer.slice(idx + 1);
          idx = buffer.indexOf('\n');
        }
      }
      if (done) break;
    }
    if (buffer.trim()) processLine(buffer.trim());
  };

  const applyTraceEvent = (event: TraceStreamEvent) => {
    const type = event.type || 'unknown';
    if (type === 'research_phase') {
      setStatusMessage(String(event.message || '正在研究'));
      setResult(prev => prev && ({ ...prev, events: [...prev.events, eventToTraceEvent(event)] }));
      return;
    }
    if (type === 'context_ready') {
      setStatusMessage(asRecord(event.context_summary)?.research_plan ? '研究问题已收到' : '账户与持仓上下文已就绪');
      setResult((prev) => ({ ...(prev || createEmptyTraceResult()), session_id: String(event.session_id || prev?.session_id || ''), context_summary: asRecord(event.context_summary), dimension_evidence: asRecord(event.dimension_evidence) || prev?.dimension_evidence || null, agent_user_context: asRecord(event.agent_user_context), runtime_config: asRecord(event.runtime_config) || prev?.runtime_config || runtimeConfig }));
      return;
    }
    if (type === 'planner_ready') {
      setStatusMessage('执行计划已生成');
      setResult((prev) => ({
        ...(prev || createEmptyTraceResult()),
        session_id: String(event.session_id || prev?.session_id || ''),
        planner: asRecord(event.planner),
        context_summary: asRecord(event.context_summary) || prev?.context_summary || null,
        dimension_evidence: asRecord(event.dimension_evidence) || prev?.dimension_evidence || null,
        runtime_config: asRecord(event.runtime_config) || prev?.runtime_config || runtimeConfig,
      }));
      return;
    }
    if (type === 'tool_start') {
      setStatusMessage(`正在调用 ${event.display_name || event.tool || '工具'}...`);
      setResult((prev) => ({ ...(prev || createEmptyTraceResult()), events: [...(prev?.events || []), eventToTraceEvent(event)] }));
      return;
    }
    if (type === 'tool_done') {
      setStatusMessage(`${event.display_name || event.tool || '工具'} 完成`);
      setResult((prev) => {
        const cur = prev || createEmptyTraceResult();
        return { ...cur, events: [...cur.events, eventToTraceEvent(event)], tool_calls: [...cur.tool_calls, eventToToolCall(event)] };
      });
      return;
    }
    if (type === 'thinking' || type === 'generating') {
      setStatusMessage(event.message || (type === 'generating' ? '生成最终输出...' : '分析中...'));
      setResult((prev) => ({ ...(prev || createEmptyTraceResult()), events: [...(prev?.events || []), eventToTraceEvent(event)] }));
      return;
    }
    if (type === 'heartbeat') {
      setStatusMessage('分析仍在运行，等待工具或模型返回...');
      return;
    }
    if (type.startsWith('debate_')) {
      setStatusMessage(event.message || 'Debate 阶段更新');
      setResult((prev) => ({ ...(prev || createEmptyTraceResult()), events: [...(prev?.events || []), eventToTraceEvent(event)] }));
      return;
    }
    if (type.startsWith('selection_')) {
      setStatusMessage(type === 'selection_expert_graph_done' ? '多专家图谱已生成' : (event.message || '选股阶段更新'));
      setResult((prev) => {
        const cur = prev || createEmptyTraceResult();
        return {
          ...cur,
          events: [...cur.events, eventToTraceEvent(event)],
          stock_selection: mergeSelectionProgress(asRecord(cur.stock_selection), event) || cur.stock_selection,
        };
      });
      return;
    }
    if (type === 'done') {
      setTraceStatus(event.success ? 'done' : 'error');
      if (event.success || asRecord(event.report_quality)?.source === 'research') setActiveTab('verdict');
      const review = asRecord(event.report_quality)?.review_status;
      setStatusMessage(asRecord(event.report_quality)?.status === 'incomplete' ? '部分问题尚未核实' : !event.success ? String(event.error || '失败') : review === 'failed'
        ? '已生成初稿，评审未完成' : review === 'partial' ? '报告已生成，部分研究内容缺失' : '分析完成');
      setError(event.success ? null : getParsedApiError(String(event.error || '失败')));
      const completedRunId = traceRunIdFromArtifactDir(
        typeof event.artifact_dir === 'string' ? event.artifact_dir : '',
      );
      if (completedRunId) setActiveRunId(completedRunId);
      setResult((prev) => {
        const cur = prev || createEmptyTraceResult();
        const next = {
          ...cur, success: Boolean(event.success),
          session_id: String(event.session_id || cur.session_id || ''),
          content: String(event.content || ''), error: typeof event.error === 'string' ? event.error : null,
          total_steps: typeof event.total_steps === 'number' ? event.total_steps : 0,
          total_tokens: typeof event.total_tokens === 'number' ? event.total_tokens : 0,
          provider: String(event.provider || ''), model: String(event.model || ''),
          mode: String(event.mode || 'planning_execute'),
          tool_calls: Array.isArray(event.tool_calls) ? event.tool_calls as AgentTraceToolCall[] : cur.tool_calls,
          planner: asRecord(event.planner) || cur.planner,
          agent_user_context: asRecord(event.agent_user_context) || cur.agent_user_context,
          context_summary: asRecord(event.context_summary) || cur.context_summary,
          dimension_evidence: asRecord(event.dimension_evidence) || cur.dimension_evidence || null,
          report_quality: asRecord(event.report_quality) || cur.report_quality || null,
          debate: asRecord(event.debate) || cur.debate,
          stock_selection: mergeStockSelectionResult(asRecord(cur.stock_selection), asRecord(event.stock_selection)) || cur.stock_selection,
          composite_verdict: asRecord(event.composite_verdict) || cur.composite_verdict,
          risk_gate: asRecord(event.risk_gate) || cur.risk_gate,
          llm_telemetry: asRecord(event.llm_telemetry) || cur.llm_telemetry || null,
          judge_sanity: asRecord(event.judge_sanity) || cur.judge_sanity || null,
          artifact_dir: typeof event.artifact_dir === 'string' ? event.artifact_dir : cur.artifact_dir,
          runtime_config: asRecord(event.runtime_config) || cur.runtime_config || runtimeConfig,
        };
        setHistoryItems((items) => persistTraceHistory(items, {
          id: next.session_id || `${Date.now()}`, run_id: completedRunId || undefined,
          createdAt: activeRunMetaRef.current.startedAt || new Date().toISOString(),
          message: activeRunMetaRef.current.message,
          stockCode: shouldSendStockCode(activeRunMetaRef.current.message, activeRunMetaRef.current.stockCode)
            ? activeRunMetaRef.current.stockCode.trim()
            : '',
          accountId: activeRunMetaRef.current.accountId,
          route: activeRunMetaRef.current.route === 'auto' ? inferTraceRoute(next, activeRunMetaRef.current.stockCode) : activeRunMetaRef.current.route,
          status: next.success ? 'success' : 'error', result: next,
        }));
        return next;
      });
      void refreshTraceThreads();
      return;
    }
    if (type === 'error') {
      setTraceStatus('error');
      setStatusMessage(event.message || 'Trace 运行失败');
      setResult((prev) => {
        const cur = prev || createEmptyTraceResult();
        const next = { ...cur, success: false, error: event.message || 'Trace 运行失败', events: [...cur.events, eventToTraceEvent(event)] };
        setHistoryItems((items) => persistTraceHistory(items, {
          id: next.session_id || `${Date.now()}`, createdAt: activeRunMetaRef.current.startedAt || new Date().toISOString(),
          message: activeRunMetaRef.current.message,
          stockCode: shouldSendStockCode(activeRunMetaRef.current.message, activeRunMetaRef.current.stockCode)
            ? activeRunMetaRef.current.stockCode.trim()
            : '',
          accountId: activeRunMetaRef.current.accountId,
          route: activeRunMetaRef.current.route === 'auto' ? inferTraceRoute(next, activeRunMetaRef.current.stockCode) : activeRunMetaRef.current.route,
          status: 'error',
          result: next,
        }));
        return next;
      });
      void refreshTraceThreads();
    }
  };

  /* ─── Derived data for timeline ─── */
  const planner = useMemo(() => asRecord(result?.planner), [result?.planner]);
  const debate = useMemo(() => asRecord(result?.debate), [result?.debate]);
  const debateFailed = debate?.enabled === true && debate?.success === false;
  const compositeVerdict = useMemo(() => asRecord(result?.composite_verdict), [result?.composite_verdict]);
  const compositeFailed = compositeVerdict?.status === 'failed';
  const riskPayload = useMemo(() => asRecord(result?.risk_gate), [result?.risk_gate]);
  const riskFailed = riskPayload?.status === 'failed';
  const llmTelemetry = useMemo(() => asRecord(result?.llm_telemetry), [result?.llm_telemetry]);
  const judgeSanity = useMemo(() => asRecord(result?.judge_sanity), [result?.judge_sanity]);
  const stockSelection = useMemo(() => normalizeStockSelectionPayload(asRecord(result?.stock_selection)), [result?.stock_selection]);
  const failedToolCount = useMemo(() => result?.tool_calls.filter((t) => !t.success).length ?? 0, [result]);
  const hasDiscoveryCandidates = useMemo(
    () => Boolean(result && extractDiscoveryCandidates(result, stockSelection).length),
    [result, stockSelection],
  );
  const resolvedRoute = result ? inferTraceRoute(result, String(result.planner?.primary_symbol || '')) : null;
  const isResearch = resolvedRoute === 'research';
  const resolvedIntent = result ? getTraceReportIntent(result) : '';

  const getLayerStatus = (hasData: boolean): StepStatus => {
    if (hasData) return 'done';
    if (traceStatus === 'running') return 'active';
    if (traceStatus === 'error') return 'error';
    return 'pending';
  };

  const reportQuality = result ? asRecord(result.report_quality) : null;
  const researchAudit = isResearch ? asRecord(reportQuality?.evidence_audit) : null;
  const partialResearch = isResearch && reportQuality?.status === 'incomplete' && traceStatus === 'done';
  const reportComponents = isResearch ? researchComponents : baseReportComponents;
  const reviewStatus = reportQuality?.review_status;
  const reviewMissing = toStringList(reportQuality?.review_missing);
  const chartRun = traceRunIdFromArtifactDir(result?.artifact_dir);
  const report = splitReportContent(result?.content || '');
  const summaryEnd = report.main.indexOf('\n## 一、核心推荐结论');
  const selectionBrief = result?.success && stockSelection && summaryEnd > 0
    && report.main.startsWith('# 选股分析报告\n') && !['fallback', 'target_mismatch'].includes(String(reportQuality?.status))
    ? report.main.slice(0, summaryEnd) : '';
  const selectionReason = selectionBrief && report.main.match(/^\| 核心原因 \| (.+) \|$/m)?.[1];
  const entryStatus = asRecord(stockSelection?.final_report_json)?.entry_status;
  const waiting = entryStatus === 'pending_entry' || entryStatus === 'watch_only'
    || /\*\*(本轮暂不开仓。|等待入场 ·|暂时观望 ·)/.test(selectionBrief);
  const selectionDetails = selectionBrief && waiting ? report.main.indexOf('\n## 二、') : -1;
  const chartIndex = chartRun && result?.success && riskPayload?.trade_plan_result && !stockSelection
    ? report.main.search(/\n## (?:[一二三四五六七八九十]+、)?(?:初步分析|公司与投资逻辑|多维证据|双方分歧与裁决|确定性价格计划|分析计划摘要|取证证据摘要|关键证据|初步判断|入场决策表格)/) : -1;
  const finalReportContent = result ? (
    <div className="space-y-3">
      {result.error ? (
        <div className="rounded-lg bg-danger/10 p-3 text-sm text-danger">{result.error}</div>
      ) : null}
      {reviewStatus === 'partial' && (
        <div role="status" className="border-l-2 border-warning bg-warning/10 px-3 py-2 text-xs text-warning">
          独立评审已返回，以下内容未能验证或未展示：{reviewMissing.join('、')}。
        </div>
      )}
      {reportQuality?.status === 'repaired' ? (
        <div className="border-l-2 border-warning bg-warning/10 px-3 py-2 text-xs text-warning">
          主报告首次输出不完整，系统已自动修复并通过完整度校验。
        </div>
      ) : null}
      {reportQuality?.status === 'fallback' ? (
        <div className="border-l-2 border-danger bg-danger/10 px-3 py-2 text-xs text-danger">
          主报告自动修复仍未通过，当前展示确定性降级报告；价格计划评审会继续执行。
        </div>
      ) : null}
      {reportQuality?.status === 'legacy_incomplete' ? (
        <div className="border-l-2 border-danger bg-danger/10 px-3 py-2 text-xs text-danger">
          该历史主报告生成于完整度门禁上线前；失败 Debate 已只读隔离，请重跑分析以生成完整报告。
        </div>
      ) : null}
      {asRecord(reportQuality?.read_time_consistency)?.status === 'inconsistent' ? (
        <div className="border-l-2 border-danger bg-danger/10 px-3 py-2 text-xs text-danger">
          历史报告与工具证据不一致：基本面或消息面存在可用/部分可用工具结果，但报告曾写成完全缺失；请重跑分析。该诊断仅在读取时生成，不改写历史 artifact。
        </div>
      ) : null}
      {result.content ? (
        <>
          <div className="rounded-xl border border-border bg-card px-4 py-5 sm:px-6">
            <div className={markdownProseClass}>
              {chartIndex > 0 && <>
                <Markdown components={reportComponents} remarkPlugins={[[remarkGfm, { singleTilde: false }]]}>{report.main.slice(0, chartIndex)}</Markdown>
                <React.Suspense fallback={null}>
                  <TracePriceChart key={chartRun} runId={chartRun} />
                </React.Suspense>
              </>}
              <Markdown components={reportComponents} remarkPlugins={[[remarkGfm, { singleTilde: false }]]}>
                {selectionDetails > 0 ? report.main.slice(0, selectionDetails) : report.main.slice(Math.max(0, chartIndex))}
              </Markdown>
              {selectionDetails > 0 && (
                <details className="mt-4 border-t border-border pt-3">
                  <summary className="cursor-pointer text-sm font-medium">展开逐股条件、风险与复查依据</summary>
                  <Markdown components={reportComponents} remarkPlugins={[[remarkGfm, { singleTilde: false }]]}>
                    {report.main.slice(selectionDetails)}
                  </Markdown>
                </details>
              )}
            </div>
          </div>
          {splitReportContent(result.content).appendix ? (
            <Collapsible title="附录：候选池来源、逐股维度证据与风控条件" defaultOpen={false}>
              <div className={markdownProseClass}>
                <Markdown components={reportComponents} remarkPlugins={[[remarkGfm, { singleTilde: false }]]}>{splitReportContent(result.content).appendix}</Markdown>
              </div>
            </Collapsible>
          ) : null}
        </>
      ) : (
        <p className="rounded-lg border border-dashed border-border px-4 py-10 text-center text-sm text-muted-text">
          Trace 尚未生成最终报告。
        </p>
      )}
    </div>
  ) : null;

  // L7（托管跟踪）尚未接入，不再占位；S4 / L8 / L9 / 报告各自成为独立视图。
  const traceSteps: Array<{
    key: string;
    label: string;
    title: string;
    status: StepStatus;
    narrative: string;
    content?: React.ReactNode;
  }> = result ? [
    {
      key: 'L1',
      label: 'L1',
      title: resolvedRoute === 'single' ? '个股数据' : '数据与候选池',
      status: getLayerStatus(Boolean(result.tool_calls.length || stockSelection || hasDiscoveryCandidates)),
      narrative: buildL1Narrative(result, stockSelection),
      content: <L1Detail result={result} stockSelection={stockSelection} traceStatus={traceStatus} />,
    },
    {
      key: 'L2',
      label: 'L2',
      title: '证据取证',
      status: getLayerStatus(result.tool_calls.length > 0),
      narrative: '已完成 ' + result.tool_calls.length + ' 次工具调用' + (failedToolCount ? '，其中 ' + failedToolCount + ' 次失败' : '') + '。',
      content: <L2Detail toolCalls={result.tool_calls} selectedIndex={selectedToolIndex} onSelect={setSelectedToolIndex} selectedTool={selectedTool} />,
    },
    {
      key: 'L3',
      label: 'L3',
      title: '信号层',
      status: getLayerStatus(Boolean(debate || result.content)),
      narrative: '将证据压缩为方向、置信度和冲突点，形成结构化信号。',
      content: <L3Detail result={result} debate={debate} />,
    },
    {
      key: 'L4',
      label: 'L4',
      title: resolvedRoute === 'single' ? '单股裁决' : '组合裁决',
      status: debateFailed ? 'error' : getLayerStatus(Boolean(debate?.judge_decision || planner)),
      narrative: buildL4Narrative(debate, running),
      content: <L4Detail debate={debate} planner={planner} />,
    },
    {
      key: 'L5',
      label: 'L5',
      title: '风控闸门',
      status: riskFailed ? 'error' : getLayerStatus(Boolean(riskPayload)),
      narrative: buildL5Narrative(riskPayload, running),
      content: <L5Detail riskPayload={riskPayload} />,
    },
  ] : [];

  const navSteps: TraceNavStep[] = traceSteps.map((step) => ({
    key: step.key,
    label: step.label,
    title: step.title,
    status: step.status,
    meta: step.key === 'L2' ? String(result?.tool_calls.length || 0) + ' tools' : undefined,
  }));

  const completedStepCount = traceSteps.filter((step) => step.status === 'done').length;
  const compositeScore = toFiniteNumber(asRecord(compositeVerdict?.composite_verdict)?.score);
  const scoreStatus: StepStatus = compositeFailed ? 'error' : getLayerStatus(Boolean(compositeVerdict));
  const scoreNarrative = compositeFailed
    ? '确定性评分失败：' + String(compositeVerdict?.error || '目标或数据不一致')
    : compositeVerdict
      ? '策略 4 与缠论证据已按冻结口径完成影子评分。'
      : '等待确定性评分结果。';
  const sessionQuestion = result
    ? (historyItems.find((item) => (item.result.session_id || item.id) === result.session_id)?.message || runningQuestion)
    : '';
  const profileSummary = [
    RISK_OPTIONS.find((option) => option.value === riskPreference)?.label || riskPreference,
    HORIZON_OPTIONS.find((option) => option.value === tradingHorizon)?.label || tradingHorizon,
    maxSinglePositionPct ? '单票 ' + maxSinglePositionPct + '%' : '',
  ].filter(Boolean).join(' · ');

  const tabItems: TabItem<TraceTab>[] = isResearch ? [
    { value: 'verdict', label: '回答' },
    { value: 'chain', label: '研究过程' },
    { value: 'observability', label: '可观测' },
  ] : [
    { value: 'verdict', label: '结论' },
    { value: 'chain', label: '链路', meta: !detailsId && traceSteps.length ? `${completedStepCount}/${traceSteps.length}` : undefined },
    { value: 'score', label: '评分', meta: compositeScore != null ? compositeScore.toFixed(1) : undefined },
    { value: 'report', label: '报告' },
    { value: 'observability', label: '可观测' },
  ];

  const updateInvestorProfile = (patch: Partial<InvestorProfile>) => {
    const next: InvestorProfile = {
      riskPreference,
      tradingHorizon,
      maxSinglePositionPct,
      maxTotalEquityExposurePct,
      maxAcceptableDrawdownPct,
      defaultStopLossPct,
      investorNotes,
      ...patch,
    };
    setRiskPreference(next.riskPreference);
    setTradingHorizon(next.tradingHorizon);
    setMaxSinglePositionPct(next.maxSinglePositionPct);
    setMaxTotalEquityExposurePct(next.maxTotalEquityExposurePct);
    setMaxAcceptableDrawdownPct(next.maxAcceptableDrawdownPct);
    setDefaultStopLossPct(next.defaultStopLossPct);
    setInvestorNotes(next.investorNotes);
    saveInvestorProfile(next);
  };

  const toggleHistory = () => {
    if (compact) {
      setMobileHistoryOpen(!mobileHistoryOpen);
    } else {
      setDesktopCollapsed(!desktopCollapsed);
      saveHistoryCollapsed(!desktopCollapsed);
    }
  };

  const openSeedPoolQuality = () => {
    const rawSeedDate = result ? extractSeedPoolDisplay(result, stockSelection)?.seedDate : undefined;
    const seedDate = normalizeSeedDateForUrl(rawSeedDate);
    navigate(seedDate ? `/seed-pool-quality?seed_date=${encodeURIComponent(seedDate)}` : '/seed-pool-quality');
  };

  const panelClass = (tab: TraceTab) => cn('min-w-0', activeTab === tab ? 'block' : 'hidden');
  const toolbarChipClass = (active: boolean) => cn(
    'inline-flex h-8 items-center gap-1.5 rounded-md px-2.5 text-xs transition-colors',
    active ? 'bg-muted text-foreground' : 'text-secondary-text hover:bg-muted hover:text-foreground',
  );

  /* ─── Render ─── */
  return (
    <div className="flex min-h-screen flex-col lg:flex-row">
      {/* Session list */}
      <aside
        className={cn(
          'flex shrink-0 flex-col border-b border-border bg-[hsl(40_24%_96%)] lg:sticky lg:top-0 lg:h-screen lg:border-b-0 lg:border-r lg:transition-[width] lg:duration-200',
          historyCollapsed ? 'lg:w-[56px]' : 'lg:w-[264px]',
        )}
      >
        <div
          className={cn(
            'flex items-center gap-2 py-2 lg:pt-5',
            historyCollapsed ? 'justify-between px-4 lg:flex-col lg:justify-center lg:gap-2 lg:px-0' : 'justify-between px-4',
          )}
        >
          {compact ? (
            <button type="button" onClick={toggleHistory} aria-expanded={!historyCollapsed} className="flex h-9 flex-1 items-center gap-2 text-sm font-medium">
              <History className="h-4 w-4 text-muted-text" />历史记录
              <span className="text-xs tabular-nums text-muted-text">{displayThreads.length}</span>
              <ChevronDown className={cn('h-4 w-4', !historyCollapsed && 'rotate-180')} />
            </button>
          ) : (
            <span className={cn('flex items-center gap-1.5 text-[13px] font-medium text-foreground', historyCollapsed && 'lg:hidden')}>
              <History className="h-3.5 w-3.5 text-muted-text" />
              <span>历史</span>
            </span>
          )}
          <span className="flex items-center gap-1.5">
            {displayThreads.length > 0 && !historyCollapsed ? (
              <button
                type="button"
                disabled={running || deleting}
                onClick={() => void handleDeleteAllTraces()}
                title="永久删除服务器上的全部分析报告"
                className={cn(
                  'inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-muted-text transition-colors hover:text-danger disabled:cursor-not-allowed disabled:opacity-50',
                  historyCollapsed && 'lg:hidden',
                )}
              >
                {deleting ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />} 清空记录
              </button>
            ) : null}
            {compact && historyCollapsed ? (
              <button type="button" disabled={running} onClick={handleNewSession} className="inline-flex h-9 items-center gap-1 text-[13px] font-medium text-primary-text disabled:opacity-50">
                <Plus className="h-4 w-4" />新建会话
              </button>
            ) : historyCollapsed ? (
              <button
                type="button"
                onClick={handleNewSession}
                disabled={running}
                aria-label="开启新对话"
                className="hidden h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-text transition-colors hover:bg-card hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50 lg:inline-flex"
              >
                <Plus className="h-4 w-4" />
              </button>
            ) : null}
            <button
              type="button"
              onClick={toggleHistory}
              aria-expanded={!historyCollapsed}
              aria-label={historyCollapsed ? '展开历史列表' : '收起历史列表'}
              className="hidden h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-text transition-colors hover:bg-card hover:text-foreground focus:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 lg:inline-flex"
            >
              {historyCollapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
            </button>
          </span>
          {historyCollapsed ? (
            <span className="hidden text-[11px] tabular-nums text-muted-text lg:block">{displayThreads.length}</span>
          ) : null}
        </div>
        {!historyCollapsed ? <div className="px-3 pb-3">
          <Button variant="secondary" size="sm" className="w-full" onClick={handleNewSession} disabled={running}>
            <Plus className="h-3.5 w-3.5" />
            新建会话
          </Button>
        </div> : null}
        {!historyCollapsed ? (
        <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 pb-3 max-lg:max-h-72">
          {displayThreads.length ? displayThreads.map((thread) => {
            const isActiveThread = Boolean(activeSessionId) && thread.session_id === activeSessionId;
            const runs = isActiveThread && threadRuns.length ? threadRuns : thread.runs;
            const latestRun = runs[runs.length - 1];
            // Guard against history entries that only kept the raw question.
            const threadCode = latestRun?.stock_code || extractStockCodeFromMessage(thread.title) || '';
            return (
              <div
                key={thread.session_id}
                className={cn(
                  'group rounded-lg transition-colors',
                  isActiveThread ? 'bg-card ring-1 ring-border' : 'hover:bg-card/70',
                )}
              >
                <div className="flex items-start gap-1">
                  <button
                    type="button"
                    onClick={() => handleSelectThread(thread)}
                    aria-current={isActiveThread ? 'true' : undefined}
                    className="flex min-w-0 flex-1 flex-col gap-1 rounded-lg px-2.5 py-2 text-left"
                  >
                    <span className="flex min-w-0 items-center gap-1.5 text-[11px]">
                      <span className={cn('h-1.5 w-1.5 shrink-0 rounded-full', thread.latest_status === 'success' ? 'bg-success' : 'bg-danger')} />
                      <span className="truncate font-mono font-medium text-foreground">
                        {threadCode || '候选池'}
                      </span>
                      <span className="shrink-0 text-muted-text">{threadCode ? '单股' : '选股'}</span>
                      {thread.round_count > 1 ? (
                        <span className="shrink-0 text-muted-text">· {thread.round_count} 轮</span>
                      ) : null}
                    </span>
                    <span className="line-clamp-2 break-words text-xs leading-5 text-secondary-text">{thread.title}</span>
                    <span className="text-[10px] text-muted-text">{formatHistoryTime(thread.last_active)}</span>
                  </button>
                  <button
                    type="button"
                    disabled={running}
                    onClick={() => void handleResumeThread(thread)}
                    title="继续运行此会话"
                    className="mt-1.5 inline-flex h-7 shrink-0 items-center gap-1 rounded-md px-1.5 text-[11px] text-muted-text transition-colors hover:bg-card hover:text-primary-text disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <RotateCcw className="h-3 w-3" />
                    继续
                  </button>
                  <button
                    type="button"
                    disabled={running || deleting}
                    onClick={() => void handleDeleteRun(latestRun?.run_id || thread.latest_run_id, thread.session_id)}
                    title="永久删除最新一轮报告"
                    aria-label="删除最新一轮报告"
                    className="mt-1.5 mr-1 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted-text opacity-0 transition-all hover:bg-card hover:text-danger focus-visible:opacity-100 group-hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
                {isActiveThread && runs.length > 1 ? (
                  <div className="mb-1.5 ml-3 space-y-0.5 border-l border-border pl-2 pr-2">
                    {runs.map((run, index) => (
                      <div
                        key={run.run_id}
                        className={cn(
                          'group/run flex w-full min-w-0 items-center gap-1 rounded text-[10px] transition-colors',
                          activeRunId === run.run_id
                            ? 'bg-primary-soft font-medium text-primary-text'
                            : 'text-muted-text hover:bg-card/70 hover:text-foreground',
                        )}
                      >
                        <button
                          type="button"
                          onClick={() => handleSelectThreadRun(thread, run)}
                          aria-current={activeRunId === run.run_id ? 'true' : undefined}
                          className="flex min-w-0 flex-1 items-center gap-1.5 px-1.5 py-1 text-left"
                        >
                          <span className="shrink-0">第 {index + 1} 轮</span>
                          <span className={cn('shrink-0', run.status === 'success' ? 'text-success' : 'text-danger')}>
                            {run.status === 'success' ? '成功' : '失败'}
                          </span>
                          <span className="ml-auto shrink-0 tabular-nums">{formatHistoryTime(run.created_at)}</span>
                        </button>
                        <button
                          type="button"
                          disabled={running || deleting}
                          onClick={() => void handleDeleteRun(run.run_id, thread.session_id)}
                          title="永久删除这一轮报告"
                          aria-label={`删除第 ${index + 1} 轮报告`}
                          className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-muted-text opacity-0 transition-all hover:text-danger focus-visible:opacity-100 group-hover/run:opacity-100 disabled:cursor-not-allowed"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
            );
          }) : (
            <p className="px-2 py-8 text-center text-xs leading-5 text-muted-text">还没有分析记录。<br />运行一次后会出现在这里。</p>
          )}
        </div>
        ) : null}
        <p className={cn('border-t border-border px-4 py-2 text-[11px] text-muted-text', historyCollapsed && 'hidden')}>
          最近 {displayThreads.length} 个会话
        </p>
      </aside>

      {/* Main */}
      <div className="min-w-0 flex-1">
        <div className="mx-auto w-full max-w-[1180px] px-5 py-6 lg:px-8 lg:py-7">
          <PageHeader
            title={result ? '研究详情' : '股票研究'}
            description={result ? undefined : '筛选候选股或分析一只股票，查看结论、证据和风险。'}
            actions={!compact && (
              <Button variant="ghost" size="sm" onClick={openSeedPoolQuality}>
                <ChartCandlestick className="h-4 w-4" />
                种子池质量
              </Button>
            )}
          />

          {/* Composer */}
          <section className="mt-4 rounded-xl border border-input bg-card shadow-[var(--shadow-soft-card-strong)] transition-shadow focus-within:border-primary/60 focus-within:ring-2 focus-within:ring-primary/10">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 pt-3">
              <Tabs
                variant="segmented"
                ariaLabel="分析路由"
                items={TRACE_ROUTE_OPTIONS.map((option) => ({ value: option.value, label: option.label }))}
                value={analysisRoute}
                onChange={handleRouteChange}
              />
              <span className="text-xs leading-5 text-muted-text">{routeHelp}</span>
            </div>
            <textarea
              ref={questionRef}
              value={message}
              onChange={(e) => {
                // An earlier round's inferred mode is not a manual choice for the next question.
                if (routeFromHistory.current) {
                  handleRouteChange('auto');
                  setStockCode('');
                }
                setMessage(e.target.value);
              }}
              rows={result ? 2 : 3}
              aria-label="分析问题"
              className="block w-full resize-y border-0 bg-transparent px-4 py-4 text-base leading-7 text-foreground outline-none placeholder:text-muted-text focus-visible:outline-none sm:text-[15px]"
              placeholder="输入你的问题..."
            />
            <div className="flex flex-wrap items-center gap-1 border-t border-border/70 px-2 py-2">
              <button
                type="button"
                aria-expanded={showConfig}
                onClick={() => setShowConfig(!showConfig)}
                className={toolbarChipClass(showConfig)}
              >
                <SlidersHorizontal className="h-3.5 w-3.5" />
                {showConfig ? '收起配置' : '展开配置'}
              </button>
              <button type="button" onClick={() => setProfileOpen(true)} className={toolbarChipClass(false)}>
                <UserRound className="h-3.5 w-3.5" />
                投资画像
                <span className="hidden text-muted-text sm:inline">{profileSummary}</span>
              </button>
              <div className="ml-auto">
                <Button onClick={() => void handleRun()} disabled={loadingHistory || !message.trim()} isLoading={running} loadingText="运行中" size="sm">
                  <Play className="h-3.5 w-3.5" />
                  运行
                </Button>
              </div>
            </div>

            {showConfig ? (
              <div className="grid gap-3 border-t border-border/70 bg-background/60 px-4 py-4 sm:grid-cols-2 lg:grid-cols-4">
                {analysisRoute !== 'selection' ? (
                  <Field label="股票代码" htmlFor="trace-stock-code" hint="可选，填写后才会随请求发送">
                    <input id="trace-stock-code" value={stockCode} onChange={(e) => setStockCode(e.target.value)} className={FIELD_INPUT_CLASS} placeholder="如 600519" />
                  </Field>
                ) : null}
                <Field label="账户" htmlFor="trace-account">
                  <select id="trace-account" value={selectedAccountId} onChange={(e) => setSelectedAccountId(e.target.value)} className={FIELD_SELECT_CLASS}>
                    <option value="">全部</option>
                    {accounts.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                  </select>
                </Field>
                <Field label="报告意图" htmlFor="trace-report-intent">
                  <select
                    id="trace-report-intent"
                    value={reportIntent}
                    onChange={(e) => { routeFromHistory.current = false; setReportIntent(e.target.value); }}
                    className={FIELD_SELECT_CLASS}
                    disabled={analysisRoute === 'selection' || analysisRoute === 'research'}
                  >
                    {reportIntentOptions.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                </Field>
                {analysisRoute !== 'single' && analysisRoute !== 'research' ? (
                  <Field label="候选发现" hint={CANDIDATE_DISCOVERY_OPTIONS.find((o) => o.value === candidateDiscoveryMode)?.desc}>
                    <select
                      aria-label="候选发现模式"
                      value={candidateDiscoveryMode}
                      onChange={(e) => {
                        const next = e.target.value === 'thesis_desk_committee' ? 'thesis_desk_committee' : 'thesis_desk_committee';
                        setCandidateDiscoveryMode(next);
                        if (typeof window !== 'undefined') {
                          window.localStorage.setItem(CANDIDATE_DISCOVERY_STORAGE_KEY, next);
                        }
                      }}
                      className={FIELD_SELECT_CLASS}
                    >
                      {CANDIDATE_DISCOVERY_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </select>
                  </Field>
                ) : null}
                <label className="flex items-center gap-2 text-xs text-secondary-text sm:col-span-2 lg:col-span-4">
                  <input
                    type="checkbox"
                    checked={injectPortfolioContext}
                    onChange={(e) => setInjectPortfolioContext(e.target.checked)}
                    className="h-4 w-4 rounded border-border accent-[hsl(var(--primary))]"
                  />
                  注入持仓上下文（选择具体账户时始终注入）
                </label>
              </div>
            ) : null}
          </section>

          {stockCode.trim() && !shouldSendStockCode(message, stockCode) ? (
            <p className="mt-2 text-xs text-warning">配置股票 {stockCode} 与问题中的股票不一致，本次以问题中的股票为准。</p>
          ) : null}

          {error ? <div className="mt-4"><ApiErrorAlert error={error} /></div> : null}

          {loadingHistory ? (
            <div role="status" className="mt-6 flex items-center gap-2 rounded-xl border border-border bg-card p-5 text-sm text-secondary-text">
              <Loader2 className="h-4 w-4 animate-spin text-primary" /> 正在读取研究记录…
            </div>
          ) : result ? (
            <section className="mt-7">
              {/* Session header */}
              <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-secondary-text">
                    {traceStatus === 'running' ? <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" /> : null}
                    {partialResearch ? <AlertTriangle aria-hidden className="h-3.5 w-3.5 text-warning" />
                      : traceStatus === 'done' ? <Check className="h-3.5 w-3.5 text-success" /> : null}
                    {traceStatus === 'error' ? <AlertTriangle className="h-3.5 w-3.5 text-danger" /> : null}
                    {partialResearch ? (
                      <span role="status" className="font-medium text-warning">部分问题尚未核实</span>
                    ) : <span>{statusMessage}</span>}
                    {resolvedRoute ? (
                      <span className="rounded-full border border-border bg-muted px-2 py-0.5 text-[11px] text-secondary-text">
                        {traceRouteLabel(resolvedRoute, resolvedIntent)}
                      </span>
                    ) : null}
                  </div>
                  {threadRuns.length <= 1 && sessionQuestion && sessionQuestion !== message ? (
                    <p className="mt-2 line-clamp-2 break-words text-base font-medium leading-7 text-foreground">{sessionQuestion}</p>
                  ) : null}
                  {analysisRoute !== 'auto' && resolvedRoute && analysisRoute !== resolvedRoute ? (
                    <p className="mt-1 text-[11px] text-warning">
                      你选择的是「{analysisRoute === 'selection' ? '选股' : analysisRoute === 'research' ? '金融研究' : '单股询问'}」，后端实际识别为「{traceRouteLabel(resolvedRoute, resolvedIntent)}」，以实际 Trace 为准。
                    </p>
                  ) : null}
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  {result.content ? (
                    <Button variant="secondary" size="sm" onClick={() => downloadMarkdownReport(result)} aria-label="导出 MD">
                      <Download className="h-3.5 w-3.5" />
                      导出 MD
                    </Button>
                  ) : null}
                  {result.session_id && traceStatus !== 'running' ? (
                    <Button
                      type="button"
                      onClick={() => void handleResumeCurrentTrace()}
                      disabled={asRecord(result.report_quality)?.status === 'target_mismatch'}
                      isLoading={running}
                      loadingText="继续中"
                      size="sm"
                      variant="secondary"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      继续分析
                    </Button>
                  ) : null}
                </div>
              </div>

              {threadRuns.length > 1 ? (
                <SessionConversation
                  runs={threadRuns}
                  activeRunId={activeRunId}
                  onSelectRun={(run) => {
                    const thread = threads.find((item) => item.session_id === activeSessionId);
                    if (thread) handleSelectThreadRun(thread, run);
                  }}
                  onOpenReport={(run) => {
                    const thread = threads.find((item) => item.session_id === activeSessionId);
                    if (!thread) return;
                    handleSelectThreadRun(thread, run);
                    setActiveTab('report');
                  }}
                  onNewSession={handleNewSession}
                />
              ) : null}

              <Tabs className="mt-4 gap-3 overflow-x-auto whitespace-nowrap sm:gap-5" ariaLabel="Trace 视图" items={tabItems} value={isResearch && (activeTab === "report" || activeTab === "score") ? "verdict" : activeTab} onChange={setActiveTab} />

              <div className="pt-5">
                {isResearch && activeTab !== 'chain' && activeTab !== 'observability' && (
                  <div role="tabpanel" aria-label="回答">
                    <ResearchChart data={asRecord(reportQuality?.chart)} />
                    {result.content ? finalReportContent : <p>{statusMessage}</p>}
                  </div>
                )}
                {!isResearch && <div role="tabpanel" aria-label="结论" className={panelClass('verdict')}>
                  {selectionBrief ? (
                    <section className="border-y border-border py-5">
                      <div className={markdownProseClass}>
                        <Markdown components={reportComponents} remarkPlugins={[remarkGfm]}>{selectionBrief}</Markdown>
                      </div>
                      {selectionReason && <p className="mt-3 text-sm leading-7 text-secondary-text">{selectionReason}</p>}
                      <button type="button" className="mt-4 text-sm font-medium text-primary-text hover:underline"
                        onClick={() => setActiveTab('report')}>阅读完整报告 →</button>
                    </section>
                  ) : <TraceVerdictPanel
                    result={result}
                    traceStatus={traceStatus}
                    debate={debate}
                    compositeVerdict={compositeVerdict}
                    riskPayload={riskPayload}
                    l1Narrative={detailsId && stockSelection ? '打开链路查看候选来源及逐股证据。' : buildL1Narrative(result, stockSelection)}
                    riskNarrative={buildL5Narrative(riskPayload, running)}
                    failedToolCount={failedToolCount}
                    routeLabel={resolvedRoute ? traceRouteLabel(resolvedRoute, resolvedIntent) : undefined}
                    onOpenTab={(tab, step) => {
                      if (step) setActiveStep(step);
                      setActiveTab(tab);
                    }}
                  />}
                </div>}

                {needsDetails && <div role="status" className="py-4 text-sm text-secondary-text">
                  {detailsFailure === detailsId ? <>读取详细记录失败。
                    <button type="button" className="text-primary" onClick={() => setDetailsRetry(n => n + 1)}>重试</button>
                  </> : '正在读取本轮详细记录…'}
                </div>}
                {isResearch && activeTab === 'chain' && !detailsId && (
                  <div role="tabpanel" aria-label="研究过程" className="space-y-4">
                    <ResearchChecks audit={researchAudit} checks={toStringList(result.planner?.checks)} />
                    {result.tool_calls.length > 0
                      ? <L2Detail toolCalls={result.tool_calls} selectedIndex={selectedToolIndex} onSelect={setSelectedToolIndex} selectedTool={selectedTool} />
                      : <p className="text-sm text-secondary-text">{running ? statusMessage : '本轮没有调用外部数据工具。'}</p>}
                    {toStringList(reportQuality?.final_issues).length > 0 && (
                      <Collapsible title="查看复核记录" defaultOpen={false}>
                        {toStringList(reportQuality?.final_issues).map((issue, index) => (
                          <p key={index} className="mb-2 break-words text-sm leading-6 text-secondary-text">{issue}</p>
                        ))}
                      </Collapsible>
                    )}
                  </div>
                )}
                {!isResearch && !detailsId && <div role="tabpanel" aria-label="链路" className={panelClass('chain')}>
                  <div className="grid gap-4 lg:grid-cols-[220px_minmax(0,1fr)]">
                    <TraceStepNav steps={navSteps} activeKey={activeStep} onSelect={setActiveStep} />
                    <section className="min-w-0 rounded-xl border border-border bg-card p-5">
                      {traceSteps.map((step) => (
                        <div key={step.key} className={cn(activeStep === step.key ? 'block' : 'hidden')}>
                          <TimelineStep
                            label={step.label}
                            title={step.title + ' 详情'}
                            status={step.status}
                            narrative={step.narrative}
                            defaultOpen={true}
                            isLast={true}
                          >
                            {step.content}
                          </TimelineStep>
                        </div>
                      ))}
                    </section>
                  </div>
                </div>}

                {!isResearch && (!detailsId || activeTab === 'score') && <div role="tabpanel" aria-label="评分" className={panelClass('score')}>
                  <div className="rounded-xl border border-border bg-card p-5">
                    <TimelineStep label="S4" title="确定性评分" status={scoreStatus} narrative={scoreNarrative} defaultOpen={true} isLast={true}>
                      <CompositeScoreDetail compositeVerdict={compositeVerdict} />
                    </TimelineStep>
                  </div>
                </div>}

                {!isResearch && (!detailsId || activeTab === 'report') && <div role="tabpanel" aria-label="报告" className={panelClass('report')}>
                  {finalReportContent}
                </div>}

                {!detailsId && <div role="tabpanel" aria-label="可观测" className={cn(panelClass('observability'), 'space-y-4')}>
                  <div className="rounded-xl border border-border bg-card p-5">
                    <h3 className="text-[15px] font-semibold text-foreground">可观测性</h3>
                    <p className="mt-1 text-[13px] leading-6 text-secondary-text">{buildObservabilityNarrative(llmTelemetry, judgeSanity)}</p>
                    <div className="mt-4">
                      <ObservabilityDetail llmTelemetry={llmTelemetry} judgeSanity={judgeSanity} />
                    </div>
                  </div>
                  <div className="rounded-xl border border-border bg-card px-5 py-3">
                    <KeyValueList
                      items={[
                        { label: '会话编号', value: <span className="break-all font-mono text-xs">{activeSessionId || '—'}</span> },
                        { label: '模型', value: <span className="font-normal">{(result.provider || '--') + ' / ' + (result.model || '--')}</span> },
                        { label: '模式', value: <span className="font-normal">{result.mode || '--'}</span> },
                        { label: '步骤 / Token', value: formatCount(result.total_steps) + ' / ' + formatCount(result.total_tokens) },
                        { label: '工具调用', value: result.tool_calls.length + ' 次 · 失败 ' + failedToolCount, tone: failedToolCount ? 'danger' : 'default' },
                        { label: '报告质量', value: <span className="font-normal">{reviewStatus === 'failed' ? '独立评审未完成'
                          : reviewStatus === 'partial' ? '部分内容缺失' : reviewStatus === 'complete' ? '评审内容齐全'
                            : String(reportQuality?.status || '--')}</span> },
                        {
                          label: 'Trace 落盘',
                          value: <span className="break-all font-mono text-[11px] font-normal text-secondary-text">{result.artifact_dir || '等待 Trace 完成后落盘'}</span>,
                        },
                      ]}
                    />
                  </div>
                </div>}
              </div>
            </section>
          ) : (
            <section className="mt-8">
              <h2 className="flex items-center gap-3 text-sm font-semibold">研究示例<span className="text-xs font-normal text-muted-text">点击填入，可修改后运行</span></h2>
              <div className="mt-3 grid gap-3 sm:grid-cols-3">
                {EXAMPLE_PROMPTS.map(({ icon: Icon, ...example }) => (
                  <button
                    key={example.text}
                    type="button"
                    onClick={() => { handleRouteChange(example.route); setStockCode(''); setMessage(example.text); questionRef.current?.focus(); }}
                    className="group flex flex-col gap-2 rounded-xl border border-border bg-card p-4 text-left transition-colors hover:border-primary/50 hover:bg-primary-soft/40"
                  >
                    <span className="flex w-full items-center gap-2 text-sm font-medium"><Icon className="h-4 w-4 text-primary-text" />{example.title}<ArrowUpRight className="ml-auto h-4 w-4 text-muted-text group-hover:text-primary-text" /></span>
                    <span className="text-[13px] leading-5 text-secondary-text">{example.text}</span>
                  </button>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>

      <Drawer isOpen={profileOpen} onClose={() => setProfileOpen(false)} title="投资画像" width="max-w-md">
        <div className="space-y-5">
          <p className="text-[13px] leading-6 text-secondary-text">
            画像会随每次分析发送给 Agent，用来约束仓位、止损和持有周期。修改后自动保存在当前浏览器。
          </p>
          <div className="grid grid-cols-2 gap-3">
            <Field label="风险偏好" htmlFor="trace-profile-risk">
              <select id="trace-profile-risk" value={riskPreference} onChange={(e) => updateInvestorProfile({ riskPreference: e.target.value })} className={FIELD_SELECT_CLASS}>
                {RISK_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </Field>
            <Field label="持有周期" htmlFor="trace-profile-horizon">
              <select id="trace-profile-horizon" value={tradingHorizon} onChange={(e) => updateInvestorProfile({ tradingHorizon: e.target.value })} className={FIELD_SELECT_CLASS}>
                {HORIZON_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </Field>
            <Field label="单票上限 %" htmlFor="trace-profile-single">
              <input id="trace-profile-single" inputMode="decimal" value={maxSinglePositionPct} onChange={(e) => updateInvestorProfile({ maxSinglePositionPct: e.target.value })} className={FIELD_INPUT_CLASS} placeholder="20" />
            </Field>
            <Field label="总权益上限 %" htmlFor="trace-profile-exposure">
              <input id="trace-profile-exposure" inputMode="decimal" value={maxTotalEquityExposurePct} onChange={(e) => updateInvestorProfile({ maxTotalEquityExposurePct: e.target.value })} className={FIELD_INPUT_CLASS} placeholder="80" />
            </Field>
            <Field label="最大回撤 %" htmlFor="trace-profile-drawdown">
              <input id="trace-profile-drawdown" inputMode="decimal" value={maxAcceptableDrawdownPct} onChange={(e) => updateInvestorProfile({ maxAcceptableDrawdownPct: e.target.value })} className={FIELD_INPUT_CLASS} placeholder="15" />
            </Field>
            <Field label="默认止损 %" htmlFor="trace-profile-stop">
              <input id="trace-profile-stop" inputMode="decimal" value={defaultStopLossPct} onChange={(e) => updateInvestorProfile({ defaultStopLossPct: e.target.value })} className={FIELD_INPUT_CLASS} placeholder="8" />
            </Field>
          </div>
          <Field label="画像备注" htmlFor="trace-profile-notes">
            <textarea
              id="trace-profile-notes"
              value={investorNotes}
              onChange={(e) => updateInvestorProfile({ investorNotes: e.target.value })}
              rows={3}
              className="input-surface w-full resize-y rounded-lg border bg-card px-3 py-2 text-[13px] leading-6 text-foreground placeholder:text-muted-text focus:outline-none"
              placeholder="例如：偏长期持有，关注回撤控制"
            />
          </Field>
          <div className="flex items-center justify-between border-t border-border pt-4">
            <Button variant="ghost" size="sm" onClick={() => updateInvestorProfile(DEFAULT_INVESTOR_PROFILE)}>恢复默认</Button>
            <Button size="sm" onClick={() => setProfileOpen(false)}>完成</Button>
          </div>
        </div>
      </Drawer>
    </div>
  );
};


/* ═══════════════════════════════════════════════
   Layer Detail Components
   ═══════════════════════════════════════════════ */

const L1Detail: React.FC<{
  result: AgentTraceRunResponse;
  stockSelection: Record<string, unknown> | null;
  traceStatus: TraceStatus;
}> = ({ result, stockSelection, traceStatus }) => {
  const dimensionEvidence = asRecord(result.dimension_evidence) || {};
  const selCtx = asRecord(stockSelection?.selection_context) || {};
  const stages = asRecord(selCtx.stages) || {};
  const finalReport = asRecord(stockSelection?.final_report_json) || {};
  const screeningSummary = asRecord(asRecord(finalReport.candidate_screening)?.summary) || asRecord(asRecord(stages.candidate_screening)?.summary) || {};
  const deepTargets = toStringList(screeningSummary.deep_dive_targets);
  const candidates = extractDiscoveryCandidates(result, stockSelection);
  const orchestrationMode = getSelectionOrchestrationMode(stockSelection);
  const runtimeOrchestrationMode = getRuntimeOrchestrationMode(result);
  const reportIntent = getTraceReportIntent(result);
  const isWatchlistScan = reportIntent === 'watchlist_scan' || Boolean(stockSelection);
  const intentResolution = getIntentResolution(result);
  const targetResolution = getTargetResolution(result);
  const targetResolutionStatus = String(targetResolution?.status || '');
  const targetResolutionFailed = ['failed', 'ambiguous', 'unresolved'].includes(targetResolutionStatus);
  const classifierConfigured = intentResolution?.classifier_configured === true;
  const classifierSuccess = intentResolution?.classifier_success === true;
  const classifierError = typeof intentResolution?.classifier_error === 'string' ? intentResolution.classifier_error : '';
  const classifierModel = typeof intentResolution?.classifier_model === 'string' ? intentResolution.classifier_model : '';
  const displayOrchestrationMode = runtimeOrchestrationMode || orchestrationMode;
  const latestSelectionStage = getLatestSelectionStage(result);
  const dimensionGroups = extractExpertGroupedCandidates(result);
  const hasSentimentCandidates = hasCandidateDimension(dimensionGroups, ['sentiment', 'message']);
  const fallbackCandidates = candidates.filter((candidate) => (
    candidate.source === 'fallback_seed_pool' || candidate.recallSources.includes('fallback_seed_pool')
  ));
  const discoverySteps = extractDiscoverySteps(result);
  const candidateExpertPackets = extractCandidateExpertPackets(result);
  const isWaitingForCandidateExperts = (
    isWatchlistScan
    && displayOrchestrationMode === 'expert_graph'
    && !candidateExpertPackets.length
    && traceStatus === 'running'
  );
  const candidateThemes = extractCandidateExpertThemes(result);
  const candidateCapacity = extractCandidateCapacity(result);
  const candidateQuality = extractCandidateQuality(result);
  const candidateHardExclusion = extractCandidateHardExclusion(result);
  const candidateDecisionRows = toTraceCandidateDecisionRows(candidates, stockSelection);
  const deskStatus = extractDeskCommitteeStatus(stockSelection);
  const seedPool = extractSeedPoolDisplay(result, stockSelection);
  const thesisDeskPackets = extractThesisDeskPackets(stockSelection);
  const fundamentalPacket = candidateExpertPackets.find((packet) => packet.expert === 'fundamental_expert');
  const fundamentalCandidates = candidates.filter((candidate) => (
    candidate.candidateExperts.includes('fundamental_expert')
    || candidate.candidateDimensions.includes('fundamental')
    || candidate.source.startsWith('fundamental:')
  ));
  const fundamentalSource = fundamentalPacket?.sourceChain.find(Boolean) || {};
  const fundamentalSnapshotDiag = (fundamentalPacket?.diagnostics || []).find((item) => String(item.source || '').startsWith('fundamental_candidate')) || {};
  const eventWatches = extractEventImpactWatches(result);

  return (
    <div className="space-y-4">
      {!stockSelection && Object.keys(dimensionEvidence).length ? <SingleStockDimensionEvidence dimensionEvidence={dimensionEvidence} /> : null}
      {targetResolution && !['not_applicable', 'not_requested'].includes(targetResolutionStatus) ? (
        <div className={cn(
          'border-l-2 px-3 py-2 text-xs',
          targetResolutionFailed
            ? 'border-danger bg-danger/10 text-danger'
            : 'border-success bg-success/10 text-success',
        )}>
          目标解析：{targetResolutionFailed ? '失败' : String(targetResolution.symbol || '-')} · {String(targetResolution.source || '-')}
          {targetResolution.error ? ` · ${String(targetResolution.error)}` : ''}
        </div>
      ) : null}
      <div className="rounded-lg border border-border bg-surface-2 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <BrainCircuit className="h-4 w-4 text-muted-text" />
          <span className="text-sm font-semibold text-foreground">多专家选股状态</span>
          <span className={cn(
            'rounded-full px-2 py-0.5 text-xxs font-semibold uppercase tracking-wide',
            displayOrchestrationMode === 'expert_graph' ? 'bg-foreground text-background' : 'bg-surface-2 text-muted-text',
          )}>
            {displayOrchestrationMode}
          </span>
          {stockSelection && runtimeOrchestrationMode && runtimeOrchestrationMode !== orchestrationMode ? (
            <span className="text-label text-warning">本次选股结果仍为 {orchestrationMode}，后端配置为 {runtimeOrchestrationMode}</span>
          ) : null}
        </div>
        {candidateExpertPackets.length ? (
          <div className="mt-3 space-y-3">
            <div className="rounded-lg border border-border bg-card p-3 shadow-sm shadow-black/5">
              <div className="mb-3 flex flex-wrap items-baseline gap-2">
                <span className="text-xs font-semibold text-foreground">1. L1 候选发现专家</span>
                <span className="text-label text-muted-text">这些专家只负责 discover 候选池，不负责后续验证、买入裁决或组合风控。</span>
                {candidateCapacity ? (
                  <div className="ml-auto flex flex-wrap gap-1.5 text-xxs text-muted-text">
                    {candidateCapacity.maxCandidatesToDeepDive != null ? (
                      <span className="rounded-full bg-surface-2 px-2 py-0.5">深挖上限 {candidateCapacity.maxCandidatesToDeepDive}</span>
                    ) : null}
                    {candidateCapacity.minPerExpert != null ? (
                      <span className="rounded-full bg-surface-2 px-2 py-0.5">专家保底 {candidateCapacity.minPerExpert}</span>
                    ) : null}
                    {candidateCapacity.maxPerExpert != null ? (
                      <span className="rounded-full bg-surface-2 px-2 py-0.5">单专家最多 {candidateCapacity.maxPerExpert}</span>
                    ) : null}
                  </div>
                ) : null}
              </div>
              <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
                {candidateExpertPackets.map((packet) => (
                  <div key={packet.expert} className={cn('rounded-lg border p-3', dimensionTone(packet.dimension))}>
                    <div className="mb-2 flex items-center gap-2">
                      <span className="text-xs font-semibold">{packet.label}</span>
                      <span className="ml-auto rounded-full bg-card/75 px-2 py-0.5 text-xxs font-medium">{packet.status}</span>
                    </div>
                    <p className="text-label leading-relaxed opacity-85">{packet.goal || '候选发现'}</p>
                    <div className="mt-2 flex flex-wrap gap-1.5 text-xxs">
                      <span className="rounded-md bg-card/75 px-2 py-0.5">候选 {packet.count}</span>
                      {packet.themeCount ? <span className="rounded-md bg-card/75 px-2 py-0.5">主题 {packet.themeCount}</span> : null}
                      <span className="rounded-md bg-card/75 px-2 py-0.5">{packet.required ? '必须出候选' : '可选'}</span>
                      <span className="rounded-md bg-card/75 px-2 py-0.5">{packet.directStockCandidate ? '可直接推个股' : '默认只观察主题'}</span>
                    </div>
                    {packet.warnings.length || packet.errors.length ? (
                      <p className="mt-2 line-clamp-2 text-xxs leading-relaxed opacity-80">
                        {[...packet.errors, ...packet.warnings].slice(0, 2).join('；')}
                      </p>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
            {candidates.length ? (
              <div className="rounded-lg border border-border bg-card p-3 shadow-sm shadow-black/5">
                <div className="mb-3 flex flex-wrap items-baseline gap-2">
                  <span className="text-xs font-semibold text-foreground">2. 合并后的候选池</span>
                  <span className="text-label text-muted-text">{candidates.length} 只；候选进入后续阶段才会做技术/资金/消息/基本面验证和 Judge 裁决。</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {candidates.slice(0, 12).map((candidate) => (
                    <span key={`expert-summary-candidate-${candidate.code}`} className="rounded-full border border-border bg-surface-2 px-2.5 py-1 text-label text-secondary-text">
                      <span className="font-mono font-semibold text-foreground">{candidate.code}</span>
                      {candidate.name ? ` ${candidate.name}` : ''}
                    </span>
                  ))}
                </div>
              </div>
            ) : null}
            {fundamentalPacket ? (
              <div className="rounded-lg border border-border/60 bg-surface-2 p-3 text-foreground">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold">P2 基本面发现闭环</span>
                  <span className="rounded-full bg-card/80 px-2 py-0.5 text-xxs font-medium">{fundamentalPacket.status}</span>
                  <span className="rounded-full bg-card/80 px-2 py-0.5 text-xxs">候选 {fundamentalCandidates.length}</span>
                  {fundamentalPacket.asOf ? <span className="rounded-full bg-card/80 px-2 py-0.5 text-xxs">报告期 {fundamentalPacket.asOf}</span> : null}
                  {fundamentalSnapshotDiag.row_count != null ? (
                    <span className="rounded-full bg-card/80 px-2 py-0.5 text-xxs">快照 {String(fundamentalSnapshotDiag.row_count)} 行</span>
                  ) : null}
                </div>
                <p className="text-label leading-relaxed">
                  基本面专家读取本地预计算表，不在本轮 Trace 里实时全市场拉财报；如果这里为 0 只，优先检查快照表是否为空或筛选阈值是否未命中。
                </p>
                <div className="mt-2 grid gap-2 text-xxs md:grid-cols-2">
                  <div className="rounded-md bg-card/70 px-2 py-1.5">
                    <span className="text-secondary-text">数据源：</span>
                    <span className="break-all">{[fundamentalSource.table, fundamentalSource.db_path].filter(Boolean).join(' · ') || '-'}</span>
                  </div>
                  <div className="rounded-md bg-card/70 px-2 py-1.5">
                    <span className="text-secondary-text">诊断：</span>
                    <span>{[...fundamentalPacket.errors, ...fundamentalPacket.warnings].slice(0, 2).join('；') || '基本面专家已参与本轮候选发现。'}</span>
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        ) : isWatchlistScan ? (
          <p className="mt-2 text-xs text-muted-text">
            {displayOrchestrationMode === 'expert_graph' && isWaitingForCandidateExperts
              ? `多专家候选发现正在运行，当前尚未返回 discover 专家包。${latestSelectionStage ? `最新阶段：${latestSelectionStage.label}；` : ''}`
              : displayOrchestrationMode === 'expert_graph'
                ? `本轮没有返回 L1 候选发现专家包。${latestSelectionStage ? `最后阶段：${latestSelectionStage.label}；` : ''}请检查 discover_watchlist_candidates 是否完成。`
                : '当前为 legacy 选股链路，尚未输出 L1 候选发现专家包。设置 AGENT_ORCHESTRATION_MODE=expert_graph 并重启后端后会显示。'}
          </p>
        ) : (
          <div className="mt-2 rounded-lg border border-warning/25 bg-warning/10 px-3 py-2 text-xs leading-relaxed text-warning">
            <p>本次请求未进入选股链路，当前识别意图为 {reportIntent || '未知'}，所以不会生成 expert_state。</p>
            {classifierConfigured ? (
              <p className="mt-1">
                MiMo 意图分类{classifierSuccess ? '已成功' : '未成功'}
                {classifierModel ? `，模型 ${classifierModel}` : ''}
                {classifierError ? `：${classifierError}` : '。'}
              </p>
            ) : (
              <p className="mt-1">MiMo 意图分类器未配置；可显式选择“选股候选池”运行。</p>
            )}
          </div>
        )}
      </div>

      {(seedPool || thesisDeskPackets.length) ? (
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <p className="text-label font-medium uppercase tracking-wider text-muted-text">P4 四席位可观察性</p>
            {seedPool ? (
              <span className="rounded-full bg-surface-2 px-2 py-0.5 text-xxs text-secondary-text">
                Seed {seedPool.seedCount}{seedPool.totalLimit != null && seedPool.totalLimit >= seedPool.seedCount ? ` / ${seedPool.totalLimit}` : ''}
              </span>
            ) : null}
            {seedPool?.seedDate ? (
              <span className="rounded-full bg-surface-2 px-2 py-0.5 text-xxs text-secondary-text">种子日 {seedPool.seedDate}</span>
            ) : null}
            {thesisDeskPackets.length ? (
              <span className="rounded-full bg-surface-2 px-2 py-0.5 text-xxs text-secondary-text">席位 {thesisDeskPackets.length}</span>
            ) : null}
          </div>

          {seedPool ? (
            <div className="space-y-3">
              <div className="grid gap-2 md:grid-cols-3">
                <div className="rounded-md bg-surface-2 p-3">
                  <p className="text-xxs uppercase tracking-wider text-muted-text">种子数量</p>
                  <p className="mt-1 text-xl font-semibold text-foreground">{seedPool.seedCount}</p>
                </div>
                <div className="rounded-md bg-surface-2 p-3">
                  <p className="text-xxs uppercase tracking-wider text-muted-text">来源分布</p>
                  <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-secondary-text">
                    {Object.entries(seedPool.sourceCounts).map(([key, count]) => `${displaySourceName(key)} ${count}`).join('；') || '-'}
                  </p>
                </div>
                <div className="rounded-md bg-surface-2 p-3">
                  <p className="text-xxs uppercase tracking-wider text-muted-text">信号维度</p>
                  <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-secondary-text">
                    {Object.entries(seedPool.dimensionCounts).map(([key, count]) => `${displayQualityKey(key)} ${count}`).join('；') || '-'}
                  </p>
                </div>
              </div>
              {seedPool.preview.length ? (
                <div>
                  <p className="mb-2 text-xxs uppercase tracking-wider text-muted-text">
                    Seed Preview ({seedPool.preview.length}{seedPool.seedCount > seedPool.preview.length ? ` / ${seedPool.seedCount}` : ''})
                  </p>
                  <div className="grid max-h-[360px] gap-2 overflow-y-auto pr-1 sm:grid-cols-2 xl:grid-cols-4">
                    {seedPool.preview.map((seed) => (
                      <div key={`seed-${seed.code}-${seed.source}`} className="min-h-[92px] rounded-md border border-border/70 bg-surface-2 px-3 py-2">
                        <div className="flex items-baseline gap-2">
                          <span className="font-mono text-xs font-semibold text-foreground">{seed.code}</span>
                          {seed.name ? <span className="truncate text-xs text-foreground">{seed.name}</span> : null}
                        </div>
                        <div className="mt-1 flex flex-wrap gap-1">
                          <span className="rounded bg-card px-1.5 py-0.5 text-xxs text-secondary-text">{displaySourceName(seed.source)}</span>
                          {seed.sourceDiagnostics ? <span className="rounded bg-card px-1.5 py-0.5 text-xxs text-secondary-text">来源诊断</span> : null}
                        </div>
                        <p className="mt-1 line-clamp-2 text-xxs leading-relaxed text-muted-text">
                          {seed.triggerSignals.slice(0, 2).join('；') || seed.hint || seed.freshness || '-'}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          ) : null}

          {thesisDeskPackets.length ? (
            <div className={cn('grid gap-3', seedPool ? 'mt-4' : '', 'lg:grid-cols-3')}>
              {thesisDeskPackets.map((packet) => (
                <div key={`thesis-desk-${packet.expert}`} className="rounded-lg border border-border/70 bg-surface-2 p-3">
                  <div className="mb-2 flex items-center gap-2">
                    <span className="text-xs font-semibold text-foreground">{packet.label}</span>
                    <span className="ml-auto rounded-full bg-card px-2 py-0.5 text-xxs text-secondary-text">{packet.status}</span>
                  </div>
                  <div className="mb-2 flex flex-wrap gap-1.5 text-xxs text-muted-text">
                    <span className="rounded-md bg-card px-2 py-0.5">看 {packet.seedCount}</span>
                    <span className="rounded-md bg-card px-2 py-0.5">输出 {packet.acceptedCount}</span>
                    <span className="rounded-md bg-card px-2 py-0.5">剔除 {packet.rejectedCount}</span>
                    <span className="rounded-md bg-card px-2 py-0.5">工具 {packet.toolCallCount}</span>
                    {packet.elapsedMs != null ? <span className="rounded-md bg-card px-2 py-0.5">{packet.elapsedMs}ms</span> : null}
                  </div>
                  {packet.candidates.length ? (
                    <div className="space-y-2">
                      {packet.candidates.slice(0, 5).map((candidate) => (
                        <div key={`${packet.expert}-${candidate.code}`} className="rounded-md bg-card/85 px-2.5 py-2">
                          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                            <span className="font-mono text-xs font-semibold text-foreground">{candidate.code}</span>
                            {candidate.name ? <span className="text-xs text-foreground">{candidate.name}</span> : null}
                            {candidate.stance ? <span className="rounded bg-surface-2 px-1.5 py-0.5 text-xxs text-secondary-text">{stanceLabel(candidate.stance)}</span> : null}
                            {candidate.setupType ? <span className="rounded bg-surface-2 px-1.5 py-0.5 text-xxs text-secondary-text">{setupTypeLabel(candidate.setupType)}</span> : null}
                          </div>
                          {candidate.reason ? <p className="mt-1 line-clamp-2 text-xxs leading-relaxed text-secondary-text">{displayReasonText(candidate.reason)}</p> : null}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="rounded-md bg-card/80 px-2.5 py-2 text-xxs leading-relaxed text-muted-text">
                      <p>本席位未输出候选。</p>
                      {packet.reason ? <p className="mt-1 text-secondary-text">{packet.reason}</p> : null}
                    </div>
                  )}
                  {packet.errors.length || packet.diagnostics.length ? (
                    <p className="mt-2 line-clamp-2 text-xxs leading-relaxed text-muted-text">
                      {[...packet.errors, ...packet.diagnostics].slice(0, 2).join('；')}
                    </p>
                  ) : null}
                  {packet.perSeedPackets.length ? (
                    <div className="mt-3 max-h-44 space-y-1.5 overflow-y-auto pr-1">
                      {packet.perSeedPackets.slice(0, 20).map((seed, idx) => (
                        <div key={`${packet.expert}-seed-${seed.code || idx}`} className="rounded-md bg-card/70 px-2 py-1.5">
                          <div className="flex flex-wrap items-center gap-1.5 text-xxs">
                            <span className="font-mono font-semibold text-foreground">{seed.code || `seed-${idx + 1}`}</span>
                            {seed.name ? <span className="text-secondary-text">{seed.name}</span> : null}
                            <span className="rounded bg-surface-2 px-1.5 py-0.5 text-muted-text">{seed.status}</span>
                            <span className="rounded bg-surface-2 px-1.5 py-0.5 text-muted-text">出 {seed.candidateCount}</span>
                            <span className="rounded bg-surface-2 px-1.5 py-0.5 text-muted-text">剔 {seed.rejectedCount}</span>
                            <span className="rounded bg-surface-2 px-1.5 py-0.5 text-muted-text">工具 {seed.toolCallCount}</span>
                            {seed.elapsedMs != null ? <span className="rounded bg-surface-2 px-1.5 py-0.5 text-muted-text">{seed.elapsedMs}ms</span> : null}
                          </div>
                          {seed.errors.length || seed.diagnostics.length ? (
                            <p className="mt-1 line-clamp-1 text-xxs leading-relaxed text-muted-text">
                              {seed.reason || [...seed.errors, ...seed.diagnostics].slice(0, 1).join('；')}
                            </p>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {candidateQuality ? (
        <div className="rounded-lg border border-border bg-card p-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <p className="text-label font-medium uppercase tracking-wider text-muted-text">候选池质量与门禁</p>
            {candidateQuality.hardStrategyTrunkMissing ? (
              <span className="rounded-full bg-danger/10 px-2 py-0.5 text-xxs font-medium text-danger">硬策略主干缺失</span>
            ) : (
              <span className="rounded-full bg-success/10 px-2 py-0.5 text-xxs font-medium text-success">硬策略主干可用</span>
            )}
            {candidateQuality.hardExclusionCount ? (
              <span className="rounded-full bg-warning/10 px-2 py-0.5 text-xxs font-medium text-warning">硬排除 {candidateQuality.hardExclusionCount}</span>
            ) : null}
          </div>
          <div className="grid gap-2 md:grid-cols-4">
            <div className="rounded-lg bg-surface-2 p-3">
              <p className="text-xxs uppercase tracking-wider text-muted-text">候选数量</p>
              <p className="mt-1 text-lg font-semibold text-foreground">{candidateQuality.candidateCount}</p>
            </div>
            <div className="rounded-lg bg-surface-2 p-3">
              <p className="text-xxs uppercase tracking-wider text-muted-text">多源共振</p>
              <p className="mt-1 text-lg font-semibold text-foreground">{candidateQuality.multiSourceCount}</p>
            </div>
            <div className="rounded-lg bg-surface-2 p-3">
              <p className="text-xxs uppercase tracking-wider text-muted-text">兜底观察</p>
              <p className="mt-1 text-lg font-semibold text-foreground">{candidateQuality.fallbackCount}</p>
            </div>
            <div className="rounded-lg bg-surface-2 p-3">
              <p className="text-xxs uppercase tracking-wider text-muted-text">生命周期</p>
              <p className="mt-1 text-xs leading-relaxed text-secondary-text">
                {Object.entries(candidateQuality.lifecycleCounts).map(([key, count]) => `${displayLifecycleStatus(key)} ${count}`).join('；') || '-'}
              </p>
            </div>
          </div>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <div>
              <p className="mb-1.5 text-xxs uppercase tracking-wider text-muted-text">维度分布</p>
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(candidateQuality.dimensionCounts).map(([key, count]) => (
                  <span key={key} className="rounded-full bg-surface-2 px-2 py-0.5 text-xxs text-secondary-text">{displayQualityKey(key)} {count}</span>
                ))}
              </div>
            </div>
            <div>
              <p className="mb-1.5 text-xxs uppercase tracking-wider text-muted-text">来源分布</p>
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(candidateQuality.sourceCounts).map(([key, count]) => (
                  <span key={key} className="rounded-full bg-surface-2 px-2 py-0.5 text-xxs text-secondary-text">{displayQualityKey(key)} {count}</span>
                ))}
              </div>
            </div>
          </div>
          {candidateHardExclusion?.excludedCount ? (
            <div className="mt-3 rounded-lg border border-warning/25 bg-warning/10 px-3 py-2 text-warning">
              <p className="text-label font-semibold">硬排除明细</p>
              <p className="mt-1 text-xxs leading-relaxed">
                {Object.entries(candidateHardExclusion.reasonCounts).map(([key, count]) => `${displayExclusionReason(key)} ${count}`).join('；')}
              </p>
              {candidateHardExclusion.examples.length ? (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {candidateHardExclusion.examples.slice(0, 6).map((item) => (
                    <span key={`${item.code}-${item.reason}`} className="rounded-md bg-card/80 px-2 py-0.5 text-xxs">
                      {item.code}{item.name ? ` ${item.name}` : ''} · {displayExclusionReason(item.reason)}
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {candidateThemes.length ? (
        <div className="rounded-lg border border-border bg-card p-4">
          <p className="mb-2 text-label font-medium uppercase tracking-wider text-muted-text">主题观察 ({candidateThemes.length})</p>
          <div className="grid gap-2 md:grid-cols-2">
            {candidateThemes.slice(0, 6).map((theme) => (
              <div key={`${theme.theme}-${theme.eventTitle}`} className="rounded-lg border border-purple/25 bg-purple/10 px-3 py-2 text-purple">
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold">{theme.theme}</span>
                  <span className="rounded-full bg-card/75 px-2 py-0.5 text-xxs">{displayEventMaturity(theme.status)}</span>
                  {theme.confidence != null ? <span className="text-xxs opacity-80">置信 {formatConfidence(theme.confidence)}</span> : null}
                </div>
                {theme.eventTitle ? <p className="text-label leading-relaxed">{theme.eventTitle}</p> : null}
                {theme.reason ? <p className="mt-1 line-clamp-2 text-xxs leading-relaxed opacity-80">{theme.reason}</p> : null}
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {discoverySteps.length ? (
        <div>
          <p className="mb-2 text-label font-medium uppercase tracking-wider text-muted-text">候选来源审计</p>
          <div className="flex flex-wrap gap-1.5">
            {discoverySteps.map((step, i) => {
              const source = String(step.source || '-');
              const status = String(step.status || '-');
              const count = typeof step.count === 'number' ? step.count : undefined;
              return (
                <span key={`${source}-${i}`} className="rounded-full border border-border bg-card px-2.5 py-1 text-label text-secondary-text">
                  {displaySourceName(source)} · {status}{count != null ? ` · ${count}` : ''}
                </span>
              );
            })}
          </div>
        </div>
      ) : null}

      {eventWatches.length ? (
        <div>
          <p className="mb-3 text-label font-medium uppercase tracking-wider text-muted-text">消息/事件观察 ({eventWatches.length})</p>
          <div className="grid gap-3 lg:grid-cols-2">
            {eventWatches.map((event) => {
              const confirmedCount = event.validationMatches.filter((match) => match.status === 'confirmed').length;
              return (
                <div key={event.eventId || event.title} className={cn('rounded-lg border p-3', dimensionTone(event.maturity === 'confirmed' ? 'sentiment' : 'message'))}>
                  <div className="mb-2 flex flex-wrap items-center gap-2">
                    <span className="rounded-full bg-card/80 px-2 py-0.5 text-xxs font-semibold">{displayEventMaturity(event.maturity)}</span>
                    {event.eventType ? <span className="rounded-full bg-card/60 px-2 py-0.5 text-xxs">{event.eventType}</span> : null}
                    {event.validationWindowDays ? <span className="text-xxs text-muted-text">{event.validationWindowDays} 日验证窗口</span> : null}
                    {confirmedCount ? <span className="ml-auto rounded-full bg-success/10 px-2 py-0.5 text-xxs text-success">验证 {confirmedCount}</span> : null}
                  </div>
                  <div className="space-y-1.5">
                    <p className="text-xs font-semibold leading-relaxed text-foreground">{event.title}</p>
                    {event.snippet ? <p className="line-clamp-2 text-label leading-relaxed text-secondary-text">{event.snippet}</p> : null}
                    {event.watchThemes.length ? (
                      <div className="flex flex-wrap gap-1">
                        {event.watchThemes.slice(0, 6).map((theme) => (
                          <span key={theme} className="rounded-md bg-card/75 px-2 py-0.5 text-xxs text-secondary-text">{theme}</span>
                        ))}
                      </div>
                    ) : null}
                    {event.impactVariables.length ? (
                      <p className="text-xxs leading-relaxed text-muted-text">影响变量：{event.impactVariables.slice(0, 5).join('、')}</p>
                    ) : null}
                    {event.validationMatches.length ? (
                      <div className="mt-2 space-y-1 rounded-md bg-card/70 p-2">
                        {event.validationMatches.slice(0, 4).map((match) => (
                          <div key={`${event.eventId}-${match.theme}`} className="text-xxs leading-relaxed text-secondary-text">
                            <span className="font-semibold">{match.theme || '主题'}</span>
                            <span className="mx-1">·</span>
                            <span>{match.status === 'confirmed' ? `已验证 ${match.resultCount} 条` : '观察中，未形成个股候选'}</span>
                            {match.titles.length ? <span> · {match.titles.join('；')}</span> : null}
                          </div>
                        ))}
                      </div>
                    ) : null}
                    {(event.source || event.publishedDate) ? (
                      <p className="text-xxs text-muted-text">{[event.source, event.publishedDate].filter(Boolean).join(' · ')}</p>
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {deskStatus ? (
        <div className={cn(
          'rounded-lg border p-3 text-xs',
          deskStatus.degraded || deskStatus.error ? 'border-amber-500/50 bg-amber-500/10' : 'border-emerald-500/40 bg-emerald-500/10',
        )}>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-foreground">
              {deskStatus.mode === 'thesis_desk_committee' ? '打法席位委员会' : 'LLM 专家委员会'}
            </span>
            <span className={cn(
              'rounded-full px-2 py-0.5 text-xxs',
              deskStatus.degraded || deskStatus.error ? 'bg-amber-500/20 text-amber-200' : 'bg-emerald-500/20 text-emerald-200',
            )}>
              {deskStatus.error ? '运行异常' : deskStatus.degraded ? '降级运行' : deskStatus.status ? `状态 ${deskStatus.status}` : '运行中'}
            </span>
            {deskStatus.deskDiagnostics.map((d) => (
              <span key={d.desk} className="rounded-md bg-card/70 px-2 py-0.5 text-xxs text-secondary-text">
                {deskLabel(d.desk)}: {d.status}{d.picks ? ` ${d.picks}只` : ''}
              </span>
            ))}
          </div>
          {deskStatus.error ? (
            <p className="mt-1.5 text-xxs leading-relaxed text-amber-300">席位运行异常：{deskStatus.error}</p>
          ) : deskStatus.degraded && deskStatus.fallbackUsed ? (
            <p className="mt-1.5 text-xxs leading-relaxed text-amber-300">席位收敛降级，候选池回退到召回结果，请核对 trace candidate_discovery。</p>
          ) : deskStatus.degraded ? (
            <p className="mt-1.5 text-xxs leading-relaxed text-amber-300">席位收敛降级，已保留可用席位候选；请查看 trace candidate_discovery 的 partial_errors。</p>
          ) : null}
        </div>
      ) : null}

      {candidates.length ? (
        <CandidateDecisionTable
          title="候选入池榜"
          description="优先展示初筛和深挖结论；seed pool 召回分只作为来源内诊断，不做跨来源评分比较。"
          items={candidateDecisionRows}
          scoreColumnLabel="评估口径"
          emptyTitle="本轮没有候选"
          emptyDescription="候选发现阶段没有返回可展示股票。"
        />
      ) : null}

      {dimensionGroups.length ? (
        <Collapsible title="专家维度与原始候选分组" defaultOpen={false} icon={<BrainCircuit className="h-4 w-4" />}>
          <div className="grid gap-3 lg:grid-cols-2">
            {dimensionGroups.map((group) => (
              <div key={group.dimension} className={cn('rounded-lg border p-3', dimensionTone(group.dimension))}>
                <div className="mb-2 flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold">{group.label}</span>
                  <span className="rounded-full bg-card/70 px-2 py-0.5 text-xxs">{group.candidates.length} 只</span>
                </div>
                <div className="space-y-2">
                  {group.candidates.slice(0, 6).map(({ candidate, details }) => (
                    <div key={`${group.dimension}-${candidate.code}`} className="rounded-md bg-card/75 px-2.5 py-2">
                      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                        <span className="font-mono text-xs font-semibold text-foreground">{candidate.code}</span>
                        {candidate.name ? <span className="text-xs font-medium text-foreground">{candidate.name}</span> : null}
                      </div>
                      {details.length ? (
                        <p className="mt-1 text-label leading-relaxed text-secondary-text">{details.slice(0, 2).join('；')}</p>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            ))}
            {!hasSentimentCandidates ? (
              <div className={cn('rounded-lg border p-3', dimensionTone('sentiment'))}>
                <div className="mb-2 flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold">情绪/热点候选</span>
                  <span className="rounded-full bg-card/70 px-2 py-0.5 text-xxs">0 只</span>
                </div>
                <div className="rounded-md bg-card/75 px-2.5 py-2">
                  <p className="text-label leading-relaxed text-secondary-text">
                    本次候选召回没有命中消息/情绪来源；当前只会在强势板块、用户输入或后续情绪工具接入后生成这类候选。
                  </p>
                </div>
              </div>
            ) : null}
          </div>
        </Collapsible>
      ) : null}

      {fallbackCandidates.length ? (
        <div>
          <p className="mb-3 text-label font-medium uppercase tracking-wider text-warning">兜底观察池 ({fallbackCandidates.length})</p>
          <div className="rounded-lg border border-warning/25 bg-warning/10 p-3">
            <p className="mb-2 text-label leading-relaxed text-warning">
              这些股票来自固定种子池，只用于真实候选召回失败时维持后续取证链路；它们不是策略、资金或消息面筛选结果，不能作为推荐依据。
            </p>
            <div className="grid gap-2 sm:grid-cols-2">
              {fallbackCandidates.slice(0, 8).map((candidate) => (
                <div key={`fallback-${candidate.code}`} className="rounded-md bg-card/80 px-2.5 py-2">
                  <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                    <span className="font-mono text-xs font-semibold text-foreground">{candidate.code}</span>
                    {candidate.name ? <span className="text-xs font-medium text-foreground">{candidate.name}</span> : null}
                  </div>
                  <p className="mt-1 text-label leading-relaxed text-secondary-text">{candidate.reason || '固定兜底观察样本'}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : null}

      {deepTargets.length ? (
        <div>
          <p className="mb-1.5 text-label font-medium uppercase tracking-wider text-muted-text">深挖标的</p>
          <div className="flex flex-wrap gap-1.5">
            {deepTargets.map((code) => (
              <span key={code} className="rounded-md bg-success/10 px-2 py-0.5 font-mono text-xs text-success">{code}</span>
            ))}
          </div>
        </div>
      ) : null}
      {/* Stage status */}
      {Object.keys(stages).length ? (
        <div>
          <p className="mb-1.5 text-label font-medium uppercase tracking-wider text-muted-text">流水线阶段</p>
          <div className="flex flex-wrap gap-2">
            {Object.entries(stages).map(([key, val]) => {
              const s = asRecord(val) || {};
              const status = String(s.status || '-');
              return (
                <span key={key} className="flex items-center gap-1.5 rounded-full border border-border px-2.5 py-1 text-label">
                  <span className={cn('h-1.5 w-1.5 rounded-full', status === 'ok' ? 'bg-success' : status === 'partial' ? 'bg-warning/100' : 'bg-muted-text')} />
                  <span className="text-secondary-text">{displayStageName(key)}</span>
                </span>
              );
            })}
          </div>
        </div>
      ) : null}
      {/* Data tools used */}
      {result.tool_calls.filter((t) => t.tool.startsWith('get_') || t.tool.includes('quote')).length ? (
        <div>
          <p className="mb-1.5 text-label font-medium uppercase tracking-wider text-muted-text">数据工具</p>
          <div className="flex flex-wrap gap-1.5">
            {result.tool_calls.filter((t) => t.tool.startsWith('get_') || t.tool.includes('quote')).map((t, i) => (
              <span key={`${t.tool}-${i}`} className={cn('rounded-md px-2 py-0.5 text-label', t.success ? 'bg-surface-2 text-secondary-text' : 'bg-danger/10 text-danger')}>
                {displayToolName(t.tool)}
              </span>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
};

const SingleStockDimensionEvidence: React.FC<{ dimensionEvidence: Record<string, unknown> }> = ({ dimensionEvidence }) => {
  const labels: Record<string, string> = {
    technical: '技术面',
    capital: '资金面',
    intel: '消息面',
    fundamental: '基本面',
  };
  const entries = ['technical', 'capital', 'intel', 'fundamental'].map((key) => ({
    key,
    label: labels[key],
    detail: asRecord(dimensionEvidence[key]) || {},
    quality: asRecord(asRecord(dimensionEvidence[key])?.tool_evidence)
      || asRecord(asRecord(dimensionEvidence[key])?.quality)
      || asRecord(dimensionEvidence[key])
      || {},
  }));
  const qualityLabel: Record<string, string> = {
    ok: '可用',
    partial: '部分可用',
    unavailable: '缺失',
  };
  return (
    <div className="rounded-lg border border-border bg-surface-2 p-4">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <p className="text-label font-medium uppercase tracking-wider text-muted-text">单股四维证据覆盖</p>
          <p className="mt-1 text-xs text-secondary-text">工具结果按维度汇总，避免前置技术工具挤掉后置消息面和基本面。</p>
        </div>
        <span className="text-xxs text-muted-text">证据事实，不等同于买入结论</span>
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        {entries.map((entry) => {
          const quality = String(entry.quality.quality || 'unavailable');
          const availableTools = toStringList(entry.quality.available_tools);
          const partialTools = toStringList(entry.quality.partial_tools);
          const failedTools = toStringList(entry.quality.failed_tools);
          const missing = toStringList(entry.quality.missing_evidence);
          const tone = quality === 'ok' ? 'border-success/40 bg-success/5' : quality === 'partial' ? 'border-warning/40 bg-warning/5' : 'border-danger/30 bg-danger/5';
          return (
            <div key={entry.key} className={cn('rounded-md border px-3 py-2.5', tone)}>
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-foreground">{entry.label}</span>
                <span className="text-xxs font-medium text-secondary-text">{qualityLabel[quality] || quality}</span>
              </div>
              <p className="mt-1 text-xxs leading-relaxed text-secondary-text">
                已取证：{[...availableTools, ...partialTools].join('、') || '无'}
              </p>
              {failedTools.length ? <p className="mt-1 text-xxs leading-relaxed text-danger">失败：{failedTools.join('、')}</p> : null}
              {missing.length ? <p className="mt-1 text-xxs leading-relaxed text-warning">缺口：{missing.join('、')}</p> : null}
            </div>
          );
        })}
      </div>
    </div>
  );
};

const L2Detail: React.FC<{
  toolCalls: AgentTraceToolCall[];
  selectedIndex: number;
  onSelect: (i: number) => void;
  selectedTool: AgentTraceToolCall | null;
}> = ({ toolCalls, selectedIndex, onSelect, selectedTool }) => {
  const preview = selectedTool?.result_preview
    ? localizeMarketRegimeEnums(truncateText(String(selectedTool.result_preview), TOOL_PREVIEW_RENDER_CHARS))
    : '';
  return (
    <div className="space-y-3">
      {/* Tool list */}
      <div className="max-h-[300px] overflow-y-auto rounded-lg border border-border">
        {toolCalls.length ? toolCalls.map((call, i) => (
          <button
            key={`${call.step}-${call.tool}-${i}`}
            type="button"
            onClick={() => onSelect(i)}
            className={cn(
              'flex w-full items-center gap-3 border-b border-border px-3 py-2 text-left text-xs transition-colors last:border-0 hover:bg-surface-2',
              selectedIndex === i && 'bg-surface-2',
            )}
          >
            <span className={cn('h-1.5 w-1.5 shrink-0 rounded-full', call.success ? 'bg-success' : 'bg-danger')} />
            <span className="min-w-0 flex-1 truncate font-medium text-foreground">{displayToolName(String(call.tool || '-'))}</span>
            <span className="shrink-0 font-mono text-muted-text">{formatDuration(call.duration)}</span>
          </button>
        )) : (
          <p className="p-3 text-xs text-muted-text">暂无工具调用</p>
        )}
      </div>
      {/* Selected tool detail */}
      {selectedTool ? (
        <div className="rounded-lg border border-border p-4">
          <div className="mb-3 flex flex-wrap items-center gap-3 text-xs">
            <Wrench className="h-3.5 w-3.5 shrink-0 text-muted-text" />
            <span className="min-w-0 break-all font-medium text-foreground">{displayToolName(String(selectedTool.tool || '-'))}</span>
            <span className={cn('rounded-full px-2 py-0.5 text-xxs font-medium', selectedTool.success ? 'bg-success/10 text-success' : 'bg-danger/10 text-danger')}>
              {selectedTool.success ? '成功' : '失败'}
            </span>
            <span className="ml-auto whitespace-nowrap font-mono text-muted-text">步骤 {String(selectedTool.step ?? '-')} · {formatDuration(selectedTool.duration)}</span>
          </div>
          <JsonViewer data={(selectedTool.arguments || {}) as Record<string, unknown>} maxHeight="160px" />
          {preview ? (
            <pre className="mt-3 max-h-[180px] overflow-auto rounded-lg bg-surface-2 p-3 font-mono text-label leading-5 text-secondary-text whitespace-pre-wrap">
              {preview}
            </pre>
          ) : null}
        </div>
      ) : null}
    </div>
  );
};

const SIGNAL_VERDICT_LABELS: Record<string, string> = {
  supports_primary: '支持主观点',
  supporting: '支持主观点',
  supports_opposing: '支持反方',
  opposing: '支持反方',
  neutral: '中性',
  mixed: '多空混合',
  insufficient: '证据不足',
  insufficient_data: '证据不足',
  '-': '未评估',
};

const MISSING_LABELS: Record<string, string> = {
  capital_evidence_unavailable: '资金证据不可用',
  fundamental_evidence_unavailable: '基本面证据不可用',
  search_stock_news_failed_or_unavailable: '新闻检索失败或不可用',
  intel_coverage_incomplete: '情报覆盖不完整',
};

const signalVerdictStyle = (verdict: string): string => {
  if (verdict === 'supports_primary' || verdict === 'supporting') return 'border-success/20 bg-success/10 text-success';
  if (verdict === 'supports_opposing' || verdict === 'opposing') return 'border-danger/20 bg-danger/10 text-danger';
  if (verdict === 'mixed' || verdict === 'neutral') return 'border-warning/20 bg-warning/10 text-warning';
  return 'border-border/60 bg-surface-2 text-muted-text';
};

const L3Detail: React.FC<{ result: AgentTraceRunResponse; debate: Record<string, unknown> | null }> = ({ result, debate }) => {
  const judge = asRecord(debate?.judge_decision);
  const dims = toRecordList(judge?.dimension_assessments);
  const primary = asRecord(debate?.primary_thesis);
  const opposing = asRecord(debate?.opposing_thesis);
  const conflicts = toStringList(judge?.unresolved_conflicts || debate?.unresolved_conflicts);
  const failedTools = result.tool_calls.filter((tool) => !tool.success).length;
  const covered = dims.filter((item) => {
    const verdict = String(item.plan_verdict || item.verdict || '-');
    return verdict !== 'insufficient' && verdict !== 'insufficient_data' && verdict !== '-';
  }).length;
  const missingCount = dims.length - covered;
  const finalAction = String(judge?.final_action || '-');

  if (debate?.enabled === true && debate?.success === false) {
    return (
      <div className="rounded-lg border border-danger/25 bg-danger/5 p-3 text-xs text-danger">
        信号层未形成：Debate 失败。{String(debate.error || '结构化输出不完整')}
      </div>
    );
  }

  if (!dims.length) {
    return (
      <div className="rounded-lg border border-dashed border-border bg-surface-2/20 p-4">
        <p className="text-sm font-medium text-foreground">本轮没有形成结构化信号</p>
        <p className="mt-1.5 text-xs leading-5 text-secondary-text">
          {String(debate?.skipped_reason || debate?.error || 'Debate 未返回维度评估；可以先检查 L2 的工具取证是否完整。')}
        </p>
        <div className="mt-3 flex flex-wrap gap-1.5 text-[10px] text-muted-text">
          <span className="rounded border border-border/60 px-1.5 py-0.5">工具 {result.tool_calls.length} 次</span>
          <span className="rounded border border-border/60 px-1.5 py-0.5">失败 {failedTools} 次</span>
          <span className="rounded border border-border/60 px-1.5 py-0.5">动作 {traceActionLabel(finalAction)}</span>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <section className="rounded-lg border border-cyan/20 bg-cyan/5 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="text-[10px] uppercase tracking-[0.1em] text-muted-text">信号结论</span>
            <span className="rounded border border-cyan/25 bg-cyan/10 px-1.5 py-0.5 text-[10px] text-cyan">{traceActionLabel(finalAction)}</span>
          </div>
          <div className="flex items-center gap-2 text-[10px] text-muted-text">
            <span>维度覆盖 <b className="font-mono text-foreground">{covered}/{dims.length}</b></span>
            <span>缺失 <b className={cn('font-mono', missingCount ? 'text-warning' : 'text-success')}>{missingCount}</b></span>
          </div>
        </div>
        <p className="mt-2 text-sm leading-6 text-secondary-text">
          {String(judge?.decision_summary || primary?.summary || '信号层尚未给出明确结论。')}
        </p>
        {conflicts.length ? (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {conflicts.slice(0, 3).map((conflict) => (
              <span key={conflict} className="rounded border border-warning/20 bg-warning/5 px-1.5 py-0.5 text-[10px] text-warning">{conflict}</span>
            ))}
          </div>
        ) : null}
      </section>

      <div className="grid gap-2 lg:grid-cols-2">
        {dims.map((item, index) => {
          const dimension = String(item.dimension || '-');
          const rawVerdict = String(item.plan_verdict || item.verdict || '-');
          const verdictLabel = SIGNAL_VERDICT_LABELS[rawVerdict] || rawVerdict.replace(/_/g, ' ');
          const summary = String(item.summary || '暂无摘要');
          const evidenceRefs = toStringList(item.evidence_refs);
          const missing = toStringList(item.missing);
          const weight = String(item.weight || '');
          return (
            <div key={dimension + '-' + index} className="rounded-lg border border-border/60 bg-surface-2/20 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium text-foreground">{DIMENSION_LABELS[dimension] || dimension}</span>
                <span className={cn('rounded border px-1.5 py-0.5 text-[10px]', signalVerdictStyle(rawVerdict))}>{verdictLabel}</span>
              </div>
              <p className="mt-1.5 text-[11px] leading-5 text-secondary-text">{summary}</p>
              <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[9px] text-muted-text">
                {weight && weight !== '-' ? <span className="rounded border border-border/60 px-1.5 py-0.5">权重 {weight}</span> : null}
                {evidenceRefs.length ? (
                  <details className="rounded border border-border/60 px-1.5 py-0.5">
                    <summary className="cursor-pointer">证据引用 {evidenceRefs.length} 条</summary>
                    <div className="mt-1 space-y-0.5 font-mono text-[9px] text-secondary-text">
                      {evidenceRefs.slice(0, 8).map((ref) => <div key={ref}>{ref}</div>)}
                    </div>
                  </details>
                ) : null}
                {missing.map((itemKey) => (
                  <span key={itemKey} className="rounded border border-warning/20 bg-warning/5 px-1.5 py-0.5 text-warning">
                    缺失：{MISSING_LABELS[itemKey] || itemKey}
                  </span>
                ))}
              </div>
            </div>
          );
        })}
      </div>

      {opposing?.summary ? (
        <section className="rounded-lg border border-warning/20 bg-warning/5 p-3">
          <div className="text-[10px] uppercase tracking-[0.1em] text-warning">反方关注</div>
          <p className="mt-1.5 text-[11px] leading-5 text-secondary-text">{String(opposing.summary)}</p>
        </section>
      ) : null}

      <p className="text-[10px] leading-5 text-muted-text">
        信号层只回答“证据支持什么方向、哪些维度不足”，最终执行权限在 L4 裁决和 L5 风控。
      </p>
    </div>
  );
};

const L4Detail: React.FC<{ debate: Record<string, unknown> | null; planner: Record<string, unknown> | null }> = ({ debate, planner }) => {
  const primary = asRecord(debate?.primary_thesis) || {};
  const opposing = asRecord(debate?.opposing_thesis) || {};
  const judge = asRecord(debate?.judge_decision) || {};
  const reasonPoints = toStringList(judge.reason_points);

  if (debate?.enabled === true && debate?.success === false) {
    return (
      <div className="border-l-2 border-danger bg-danger/10 px-3 py-2 text-xs text-danger">
        Debate 未形成有效裁决，结果未写入最终报告：{String(debate.error || '结构化输出不完整')}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Planner intent */}
      {planner ? (
        <div className="rounded-lg bg-surface-2 p-3">
          <p className="text-label font-medium uppercase tracking-wider text-muted-text">规划器</p>
          <p className="mt-1 text-xs text-foreground">
            意图: {String(planner.intent || '-')} · 目标: {String(planner.primary_symbol || '-')} · {planner.has_position ? '持仓命中' : '未命中持仓'}
          </p>
        </div>
      ) : null}

      {/* Debate thesis comparison */}
      {(primary.summary || opposing.summary) ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="rounded-lg border border-border p-4">
            <p className="mb-2 text-label font-semibold uppercase tracking-wider text-muted-text">主观点</p>
            <p className="text-xs leading-relaxed text-foreground">{String(primary.summary || '-')}</p>
            {toStringList(primary.evidence).length ? (
              <ul className="mt-2 space-y-0.5 text-label text-muted-text">
                {toStringList(primary.evidence).slice(0, 4).map((e, i) => <li key={i}>· {e}</li>)}
              </ul>
            ) : null}
          </div>
          <div className="rounded-lg border border-border p-4">
            <p className="mb-2 text-label font-semibold uppercase tracking-wider text-muted-text">反方</p>
            <p className="text-xs leading-relaxed text-foreground">{String(opposing.summary || '-')}</p>
            {toStringList(opposing.evidence).length ? (
              <ul className="mt-2 space-y-0.5 text-label text-muted-text">
                {toStringList(opposing.evidence).slice(0, 4).map((e, i) => <li key={i}>· {e}</li>)}
              </ul>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Judge */}
      {judge.final_action ? (
        <div className="rounded-lg border border-cyan/20 bg-cyan/5 p-4 text-foreground">
          <div className="flex items-center gap-2">
            <BrainCircuit className="h-4 w-4 text-cyan" />
            <span className="text-label font-semibold uppercase tracking-wider text-muted-text">Judge 裁决</span>
            <span className="ml-auto rounded-full border border-cyan/25 bg-cyan/10 px-2.5 py-0.5 text-xs font-medium text-cyan">{String(judge.final_action)}</span>
          </div>
          <p className="mt-2 text-sm leading-relaxed text-secondary-text">{String(judge.decision_summary || judge.reason || '-')}</p>
          {reasonPoints.length ? (
            <ul className="mt-3 space-y-1 text-xs text-muted-text">
              {reasonPoints.map((p, i) => <li key={i}>· {p}</li>)}
            </ul>
          ) : null}
        </div>
      ) : null}
    </div>
  );
};

const CompositeScoreDetail: React.FC<{ compositeVerdict: Record<string, unknown> | null }> = ({ compositeVerdict }) => {
  if (!compositeVerdict) {
    return <p className="text-xs text-muted-text">单股确定性评分尚未生成。</p>;
  }
  if (compositeVerdict.status === 'failed') {
    return (
      <div className="rounded-md bg-danger/10 px-3 py-2 text-xs text-danger">
        确定性评分失败：{String(compositeVerdict.error || 'unknown error')}
      </div>
    );
  }

  const verdict = asRecord(compositeVerdict.composite_verdict) || {};
  const snapshot = asRecord(compositeVerdict.snapshot) || {};
  const metadata = asRecord(snapshot.metadata) || {};
  const components = asRecord(verdict.components) || {};
  const s4 = asRecord(components.s4) || {};
  const chan = asRecord(components.chan) || {};
  const s4Snapshot = asRecord(snapshot.s4) || {};
  const chanSnapshot = asRecord(snapshot.chan) || {};
  const missing = toStringList(verdict.missing_features || s4.missing_features || s4Snapshot.missing_features);
  const score = toFiniteNumber(verdict.score);
  const scaleMax = toFiniteNumber(verdict.scale_max) || 20;
  const dailyBars = toFiniteNumber(metadata.daily_bar_count);
  const dailyRequired = toFiniteNumber(metadata.daily_lookback_bars);
  const weeklyBars = toFiniteNumber(metadata.weekly_bar_count);
  const weeklyRequired = toFiniteNumber(metadata.weekly_min_bars_required);
  const s4Score = toFiniteNumber(s4.score);
  const provisionalScore = toFiniteNumber(verdict.provisional_score);
  const s4ProvisionalScore = toFiniteNumber(s4.provisional_score);
  const chanScore = toFiniteNumber(chan.score);
  const formalizationReasonCodes = toStringList(verdict.formalization_reason_codes);
  const qualityWarningCodes = toStringList(verdict.quality_warning_codes);
  const regionPass = typeof s4Snapshot.region_pass === 'boolean' ? s4Snapshot.region_pass : null;
  const resonanceCount = toFiniteNumber(s4Snapshot.resonance_count);
  const volumeRatio = toFiniteNumber(s4Snapshot.volume_ratio_5d);
  const volatilityPct = toFiniteNumber(s4Snapshot.volatility_pct);
  const gain10dPct = toFiniteNumber(s4Snapshot.gain_10d_pct);
  const goldenCross = typeof s4Snapshot.golden_cross_today === 'boolean' ? s4Snapshot.golden_cross_today : null;
  const allOk = typeof s4Snapshot.all_ok === 'boolean' ? s4Snapshot.all_ok : null;
  const weeklyProvisional = s4Snapshot.weekly_provisional === true;
  const triggeredChanSignals = toRecordList(chanSnapshot.signals).filter((signal) => signal.triggered === true);
  const strategyMetrics = [
    {
      label: '区域条件',
      value: regionPass == null ? '-' : regionPass ? '通过' : '未通过',
      state: regionPass == null ? 'missing' : regionPass ? 'pass' : 'fail',
      reason: regionPass == null
        ? '数据缺失：无法判断强势区域'
        : regionPass
          ? '通过：满足强势区域条件'
          : '未通过：未满足强势区域条件',
    },
    {
      label: '多周期共振',
      value: resonanceCount == null ? '-' : `${Math.round(resonanceCount)} / 4`,
      state: resonanceCount == null ? 'missing' : resonanceCount >= 3 ? 'pass' : 'fail',
      reason: resonanceCount == null
        ? '数据缺失：无法统计共振项'
        : resonanceCount >= 3
          ? `通过：需要至少 3 项，当前 ${Math.round(resonanceCount)} 项`
          : `未通过：需要至少 3 项，当前 ${Math.round(resonanceCount)} 项`,
    },
    {
      label: '量比',
      value: volumeRatio == null ? '-' : volumeRatio.toFixed(2),
      state: volumeRatio == null ? 'missing' : volumeRatio >= 1.2 ? 'pass' : 'fail',
      reason: volumeRatio == null
        ? '数据缺失：无法计算 5 日量比'
        : volumeRatio >= 1.2
          ? `通过：要求至少 1.20，当前 ${volumeRatio.toFixed(2)}`
          : `未通过：要求至少 1.20，当前 ${volumeRatio.toFixed(2)}`,
    },
    {
      label: '波动率',
      value: volatilityPct == null ? '-' : `${volatilityPct.toFixed(2)}%`,
      state: volatilityPct == null ? 'missing' : volatilityPct <= 6 ? 'pass' : 'fail',
      reason: volatilityPct == null
        ? '数据缺失：无法计算波动率'
        : volatilityPct <= 6
          ? `通过：要求不高于 6.00%，当前 ${volatilityPct.toFixed(2)}%`
          : `未通过：要求不高于 6.00%，当前 ${volatilityPct.toFixed(2)}%`,
    },
    {
      label: '近 10 日涨幅',
      value: gain10dPct == null ? '-' : `${gain10dPct.toFixed(2)}%`,
      state: gain10dPct == null ? 'missing' : gain10dPct <= 9 ? 'pass' : 'fail',
      reason: gain10dPct == null
        ? '数据缺失：无法计算近 10 日涨幅'
        : gain10dPct <= 9
          ? `通过：要求不高于 9.00%，当前 ${gain10dPct.toFixed(2)}%`
          : `未通过：要求不高于 9.00%，当前 ${gain10dPct.toFixed(2)}%`,
    },
    {
      label: '金叉 / all_ok',
      value: `${goldenCross == null ? '-' : goldenCross ? '是' : '否'} / ${allOk == null ? '-' : allOk ? '是' : '否'}`,
      state: goldenCross == null || allOk == null ? 'missing' : goldenCross && allOk ? 'pass' : 'fail',
      reason: goldenCross == null || allOk == null
        ? '数据缺失：金叉或 all_ok 状态不完整'
        : goldenCross && allOk
          ? '通过：今日金叉且 all_ok=是'
          : !goldenCross
            ? `未通过：今日未金叉，all_ok=${allOk ? '是' : '否'}`
            : '未通过：已金叉但 all_ok=否',
    },
  ];
  const chanLabels: Record<string, string> = {
    first_buy: '一买',
    second_buy: '二买',
    third_buy: '三买',
    first_sell: '一卖',
    second_sell: '二卖',
    third_sell: '三卖',
    bottom_exhaustion: '底部钝化',
    weekly_confirmation: '周线确认',
    top_divergence: '顶部背驰',
    top_exhaustion: '顶部钝化',
  };
  const chanPoints: Record<string, number> = {
    first_buy: 5,
    second_buy: 4,
    third_buy: 2,
    bottom_exhaustion: 2,
    weekly_confirmation: 1,
    top_divergence: -3,
    top_exhaustion: -2,
  };
  const chanExitOnlySignals = new Set([
    'top_fractal',
    'volume_stall',
    'line_convergence',
    'overbought',
    'chan_top_divergence_confirmed',
    'first_sell',
    'second_sell',
    'third_sell',
  ]);
  const chanReasons = triggeredChanSignals.map((signal) => {
    const name = String(signal.name || 'unknown');
    const label = chanLabels[name] || name;
    const metrics = asRecord(signal.metrics) || {};
    if (metrics.provisional === true) {
      return { label, state: 'missing', reason: `暂不计分：${label}尚未收盘` };
    }
    const points = chanPoints[name];
    if (typeof points === 'number') {
      return {
        label,
        state: points > 0 ? 'pass' : 'fail',
        reason: points > 0
          ? `已计分：${label} +${points} 分`
          : `已扣分：${label} ${points} 分，组件最低为 0 分`,
      };
    }
    if (chanExitOnlySignals.has(name)) {
      return { label, state: 'fail', reason: `未计入买入分：${label}仅作为退出风险提示` };
    }
    return { label, state: 'missing', reason: `证据已记录：${label}不属于当前买入加分项` };
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-label font-semibold uppercase tracking-wider text-muted-text">确定性综合评分</p>
          <p className="mt-1 text-xs text-secondary-text">
            {String(verdict.symbol || snapshot.symbol || '-')} · as of {String(verdict.as_of || snapshot.as_of || '-')}
          </p>
        </div>
        <div className="text-right">
          <p className="text-2xl font-semibold text-foreground">
            {score == null ? (provisionalScore == null ? '-' : provisionalScore) : score}<span className="text-sm font-normal text-muted-text"> / {scaleMax}</span>
          </p>
          <p className="text-xs text-muted-text">
            {score == null && provisionalScore != null ? '临时评分，暂不可正式评估' : compositeStatusLabel(verdict.verdict_status)}
          </p>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-lg bg-surface-2 p-3">
          <p className="text-xxs uppercase tracking-wider text-muted-text">策略 4</p>
          <p className="mt-1 text-lg font-semibold text-foreground">{s4Score == null ? (s4ProvisionalScore == null ? '-' : s4ProvisionalScore) : s4Score}<span className="text-xs font-normal text-muted-text"> / 10</span></p>
          <p className="text-xs text-secondary-text">{s4Score == null && s4ProvisionalScore != null ? '临时评分' : compositeStatusLabel(s4.status)}</p>
        </div>
        <div className="rounded-lg bg-surface-2 p-3">
          <p className="text-xxs uppercase tracking-wider text-muted-text">缠论证据</p>
          <p className="mt-1 text-lg font-semibold text-foreground">{chanScore == null ? '-' : chanScore}<span className="text-xs font-normal text-muted-text"> / 10</span></p>
          <p className="text-xs text-secondary-text">{compositeStatusLabel(chan.status)}</p>
        </div>
        <div className="rounded-lg bg-surface-2 p-3">
          <p className="text-xxs uppercase tracking-wider text-muted-text">规则版本</p>
          <p className="mt-1 font-mono text-sm font-semibold text-foreground">{String(verdict.strategy4_rule_version || compositeVerdict.schema_version || '-')}</p>
          <p className="text-xs text-secondary-text">影子模式</p>
        </div>
      </div>

      <div className="grid gap-2 text-xs text-secondary-text sm:grid-cols-2">
        <div className="rounded-md border border-border px-3 py-2">
          日线历史：{dailyBars == null ? '-' : Math.round(dailyBars)} / {dailyRequired == null ? '-' : Math.round(dailyRequired)} 根
        </div>
        <div className="rounded-md border border-border px-3 py-2">
          周线历史：{weeklyBars == null ? '-' : Math.round(weeklyBars)} / {weeklyRequired == null ? '-' : Math.round(weeklyRequired)} 根
        </div>
      </div>

      <div className="border-y border-border">
        <div className="grid sm:grid-cols-2">
          {strategyMetrics.map((metric) => (
            <div key={metric.label} className="border-b border-border px-3 py-3 sm:[&:nth-last-child(-n+2)]:border-b-0">
              <p className="text-xxs text-muted-text">{metric.label}</p>
              <p className="mt-0.5 text-sm font-medium text-foreground">{metric.value}</p>
              <p className={cn(
                'mt-1 text-xxs leading-relaxed',
                metric.state === 'pass' ? 'text-success' : metric.state === 'fail' ? 'text-danger' : 'text-warning',
              )}>
                {metric.reason}
              </p>
            </div>
          ))}
        </div>
      </div>

      <div>
        <p className="mb-2 text-xxs font-medium uppercase tracking-wider text-muted-text">缠论计分说明</p>
        <div className="space-y-1.5">
          {chanReasons.length ? chanReasons.map((item, index) => (
            <div key={`${item.label}-${index}`} className="flex items-start gap-2 border-b border-border py-2 last:border-b-0">
              <span className={cn(
                'mt-1 h-1.5 w-1.5 shrink-0 rounded-full',
                item.state === 'pass' ? 'bg-success' : item.state === 'fail' ? 'bg-danger' : 'bg-warning',
              )} />
              <div className="min-w-0">
                <p className="text-xs font-medium text-foreground">{item.label}</p>
                <p className="text-xxs leading-relaxed text-secondary-text">{item.reason}</p>
              </div>
            </div>
          )) : (
            <p className="text-xs text-muted-text">未触发可计分的缠论买点，当前买入分为 0。</p>
          )}
        </div>
      </div>

      {weeklyProvisional ? (
        <div className="border-l-2 border-warning bg-warning/10 px-3 py-2 text-xs text-warning">
          本周周线尚未收盘，Strategy 4 当前只显示临时分；日线指标和已确认的缠论信号仍然有效。
        </div>
      ) : null}

      {formalizationReasonCodes.length ? (
        <div className="rounded-md bg-warning/10 px-3 py-2 text-xs text-warning">
          <p className="font-medium">正式评分暂未形成</p>
          <ul className="mt-1 space-y-1">
            {formalizationReasonCodes.map((code) => (
              <li key={code}>
                {code === 'S4_WEEKLY_BAR_UNCONFIRMED'
                  ? 'Strategy 4 依赖的本周周线尚未确认，收盘后可转为正式分。'
                  : code === 'S4_FEATURES_INCOMPLETE'
                    ? 'Strategy 4 必需指标不完整。'
                    : code === 'S4_NOT_IMPLEMENTED'
                      ? 'Strategy 4 指标尚未实现。'
                      : code === 'CHAN_EVIDENCE_INSUFFICIENT'
                        ? '缠论结构证据不足，当前不能计分。'
                        : code}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {qualityWarningCodes.some((code) => code.startsWith('BACKTEST_')) ? (
        <p className="text-xs text-muted-text">回测状态仅用于评分后的历史校准，不决定当前分数能否计算。</p>
      ) : null}

      {missing.length ? (
        <div className="rounded-md bg-warning/10 px-3 py-2 text-xs text-warning">
          缺失或未满足：{missing.join('、')}
        </div>
      ) : null}
    </div>
  );
};

const TRACE_RULE_LABELS: Record<string, string> = {
  a_share_price_limit: '涨跌停限制',
  critical_data_quality: '关键数据质量',
  composite_verdict_ceiling: '综合评分仓位上限',
};

const L5Detail: React.FC<{ riskPayload: Record<string, unknown> | null }> = ({ riskPayload }) => {
  if (!riskPayload) {
    return (
      <div className="rounded-lg border border-dashed border-border bg-surface-2/20 p-4 text-xs text-muted-text">
        风控闸门尚未执行。它会检查涨跌停限制、关键数据质量和综合评分仓位上限，决定“能不能做、能做到什么程度”。
      </div>
    );
  }
  if (riskPayload.status === 'failed') {
    return (
      <div className="rounded-lg border border-danger/25 bg-danger/5 p-3 text-xs text-danger">
        风控结果已拒绝使用：{String(riskPayload.error || '目标或数据不一致')}
      </div>
    );
  }

  const gate = asRecord(riskPayload.risk_gate) || {};
  const checks = toRecordList(gate.checks);
  const blockedReasons = toStringList(gate.blocked_reasons);
  const warnings = toStringList(gate.warnings);
  const status = String(gate.status || 'unknown');
  const original = String(gate.original_action || '-');
  const allowed = String(gate.allowed_action || '-');
  const passedCount = checks.filter((check) => check.passed === true).length;
  const requiredManualReview = gate.required_manual_review === true;
  const dataQualityCheck = checks.find((check) => String(check.rule_id) === 'critical_data_quality');
  const failedTools = toStringList(asRecord(dataQualityCheck?.details)?.failed_tools);
  const statusLabel = status === 'passed' ? '通过' : status === 'downgraded' ? '降级' : status === 'blocked' ? '阻断' : status;
  const statusStyle = status === 'passed'
    ? 'border-success/25 bg-success/5'
    : status === 'blocked'
      ? 'border-danger/25 bg-danger/5'
      : 'border-warning/25 bg-warning/5';
  const statusTextStyle = status === 'passed' ? 'text-success' : status === 'blocked' ? 'text-danger' : 'text-warning';
  const meaning = status === 'passed'
    ? '风控通过，允许按「' + traceActionLabel(allowed) + '」执行；仓位与止损仍需遵守计划。'
    : status === 'blocked'
      ? '风控阻断了本轮动作，当前不能执行；需要补证据、降低风险或人工复核。'
      : '风控将「' + traceActionLabel(original) + '」降级为「' + traceActionLabel(allowed) + '」；本轮不允许开新仓，只能观察或等待数据补充。';

  return (
    <div className="space-y-3">
      <section className={cn('rounded-lg border p-3', statusStyle)}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="text-[10px] uppercase tracking-[0.1em] text-muted-text">风控结论</span>
            <span className={cn('rounded border border-current/20 px-1.5 py-0.5 text-[10px] font-medium', statusTextStyle)}>{statusLabel}</span>
          </div>
          <span className="text-[10px] text-muted-text">检查 {passedCount}/{checks.length} 项通过</span>
        </div>
        <div className="mt-2 grid gap-2 sm:grid-cols-3">
          <div className="rounded border border-border/50 bg-card/50 px-2 py-1.5">
            <div className="text-[9px] text-muted-text">原动作</div>
            <div className="mt-0.5 text-xs font-medium text-foreground">{traceActionLabel(original)}</div>
          </div>
          <div className="rounded border border-border/50 bg-card/50 px-2 py-1.5">
            <div className="text-[9px] text-muted-text">允许动作</div>
            <div className={cn('mt-0.5 text-xs font-medium', statusTextStyle)}>{traceActionLabel(allowed)}</div>
          </div>
          <div className="rounded border border-border/50 bg-card/50 px-2 py-1.5">
            <div className="text-[9px] text-muted-text">人工复核</div>
            <div className="mt-0.5 text-xs font-medium text-foreground">{requiredManualReview ? '需要' : '不需要'}</div>
          </div>
        </div>
        <p className="mt-2 text-xs leading-5 text-secondary-text">{meaning}</p>
      </section>

      <section>
        <div className="mb-1.5 flex items-center justify-between">
          <h4 className="text-[10px] uppercase tracking-[0.08em] text-muted-text">检查明细</h4>
          <span className="text-[10px] text-muted-text">{checks.length} 条</span>
        </div>
        <div className="space-y-1.5">
          {checks.length ? checks.map((check, index) => {
            const passed = check.passed === true;
            const ruleId = String(check.rule_id || '-');
            const severity = String(check.severity || '');
            return (
              <div key={ruleId + '-' + index} className="rounded-lg border border-border/60 bg-surface-2/20 p-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={cn('inline-flex h-4 w-4 items-center justify-center rounded-full border text-[9px]', passed ? 'border-success/30 bg-success/10 text-success' : 'border-warning/30 bg-warning/10 text-warning')}>
                    {passed ? '✓' : '!'}
                  </span>
                  <span className="text-xs font-medium text-foreground">{TRACE_RULE_LABELS[ruleId] || ruleId}</span>
                  <span className="ml-auto rounded border border-border/60 px-1.5 py-0.5 text-[9px] text-muted-text">{passed ? '通过' : '需关注'}{severity ? ' · ' + severity : ''}</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-5 text-secondary-text">{String(check.message || '-')}</p>
                {check.suggested_action ? (
                  <p className="mt-1 text-[10px] text-muted-text">建议动作：{traceActionLabel(check.suggested_action)}</p>
                ) : null}
              </div>
            );
          }) : <p className="text-xs text-muted-text">本轮没有生成检查项。</p>}
        </div>
      </section>

      {failedTools.length ? (
        <section className="rounded-lg border border-warning/20 bg-warning/5 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-[10px] uppercase tracking-[0.08em] text-warning">受影响的工具</h4>
            <span className="text-[10px] text-warning">{failedTools.length} 个</span>
          </div>
          <div className="mt-1.5 flex flex-wrap gap-1">
            {failedTools.map((tool) => (
              <span key={tool} className="rounded border border-warning/20 bg-card/50 px-1.5 py-0.5 font-mono text-[9px] text-warning">{tool}</span>
            ))}
          </div>
          <p className="mt-1.5 text-[10px] leading-4 text-muted-text">这些工具失败会降低证据完整度，风控因此只允许观察/等待。</p>
        </section>
      ) : null}

      {blockedReasons.length ? (
        <section className="rounded-lg border border-danger/25 bg-danger/5 p-3">
          <h4 className="text-[10px] uppercase tracking-[0.08em] text-danger">阻断原因</h4>
          <ul className="mt-1.5 space-y-0.5 text-[11px] text-danger">
            {blockedReasons.map((reason, index) => <li key={reason + index}>· {reason}</li>)}
          </ul>
        </section>
      ) : null}

      {warnings.length ? (
        <section className="rounded-lg border border-border/60 bg-surface-2/20 p-3">
          <h4 className="text-[10px] uppercase tracking-[0.08em] text-muted-text">提示</h4>
          <ul className="mt-1.5 space-y-0.5 text-[11px] text-secondary-text">
            {warnings.map((warning, index) => <li key={warning + index}>· {warning}</li>)}
          </ul>
        </section>
      ) : null}

      <p className="text-[10px] leading-5 text-muted-text">
        风控只决定“能不能做、能做到什么程度”，不重新选股；真正的买卖动作仍以 L4 裁决和你的账户约束为准。
      </p>
    </div>
  );
};

const ObservabilityDetail: React.FC<{
  llmTelemetry: Record<string, unknown> | null;
  judgeSanity: Record<string, unknown> | null;
}> = ({ llmTelemetry, judgeSanity }) => {
  const stages = toRecordList(llmTelemetry?.by_stage);
  const sanityChecks = toRecordList(judgeSanity?.sanity_checks);
  const requiredChanges = toRecordList(judgeSanity?.required_plan_changes);
  const totalCalls = toFiniteNumber(llmTelemetry?.total_calls) || 0;
  const finalAction = String(judgeSanity?.final_action || '-');
  const primaryPlanVerdict = String(judgeSanity?.primary_plan_verdict || '-');

  if (!llmTelemetry && !judgeSanity) {
    return <p className="text-xs text-muted-text">本次 Trace 尚未返回 LLM telemetry 或 Judge sanity 汇总。</p>;
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-4">
        <div className="rounded-lg bg-surface-2 p-3">
          <p className="text-xxs uppercase tracking-wider text-muted-text">LLM 调用</p>
          <p className="mt-1 text-lg font-semibold text-foreground">{formatCount(llmTelemetry?.total_calls)}</p>
        </div>
        <div className="rounded-lg bg-surface-2 p-3">
          <p className="text-xxs uppercase tracking-wider text-muted-text">Token 用量</p>
          <p className="mt-1 text-lg font-semibold text-foreground">{formatCount(llmTelemetry?.total_tokens)}</p>
        </div>
        <div className="rounded-lg bg-surface-2 p-3">
          <p className="text-xxs uppercase tracking-wider text-muted-text">延迟</p>
          <p className="mt-1 text-lg font-semibold text-foreground">{formatLatencyMs(llmTelemetry?.total_latency_ms)}</p>
        </div>
        <div className="rounded-lg bg-surface-2 p-3">
          <p className="text-xxs uppercase tracking-wider text-muted-text">估算成本</p>
          <p className="mt-1 text-lg font-semibold text-foreground">{formatCost(llmTelemetry?.estimated_cost)}</p>
        </div>
      </div>

      {stages.length ? (
        <div className="rounded-lg border border-border p-4">
          <p className="mb-3 text-label font-semibold uppercase tracking-wider text-muted-text">按阶段统计</p>
          <div className="space-y-2">
            {stages.map((stage, index) => (
              <div key={`${String(stage.stage || 'stage')}-${index}`} className="grid gap-2 rounded-md bg-surface-2 px-3 py-2 text-xs sm:grid-cols-[1fr_auto_auto_auto] sm:items-center">
                <span className="min-w-0 truncate font-medium text-foreground">{displayStageName(String(stage.stage || 'unknown'))}</span>
                <span className="text-secondary-text">调用 {formatCount(stage.calls)}</span>
                <span className="text-secondary-text">Token {formatCount(stage.total_tokens)}</span>
                <span className={cn('text-secondary-text', toFiniteNumber(stage.failed_calls) ? 'text-danger' : '')}>
                  失败 {formatCount(stage.failed_calls)}
                </span>
              </div>
            ))}
          </div>
        </div>
      ) : totalCalls ? null : (
        <div className="rounded-lg border border-border p-4 text-xs text-muted-text">本次运行没有记录到 LLM 调用。</div>
      )}

      {judgeSanity ? (
        <div className="rounded-lg border border-border p-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <p className="text-label font-semibold uppercase tracking-wider text-muted-text">裁决合理性</p>
            <span className="rounded-full bg-surface-2 px-2.5 py-0.5 text-xxs text-secondary-text">动作 {traceActionLabel(finalAction)}</span>
            <span className={cn(
              'rounded-full px-2.5 py-0.5 text-xxs font-medium',
              primaryPlanVerdict === 'accepted' && 'bg-success/10 text-success',
              primaryPlanVerdict === 'downgraded' && 'bg-warning/10 text-warning',
              primaryPlanVerdict === 'rejected' && 'bg-danger/10 text-danger',
              !['accepted', 'downgraded', 'rejected'].includes(primaryPlanVerdict) && 'bg-surface-2 text-secondary-text',
            )}>
              {primaryPlanVerdict}
            </span>
          </div>
          <p className="text-xs leading-relaxed text-foreground">
            {String(judgeSanity.decision_summary || judgeSanity.reason || 'Judge sanity 未返回摘要。')}
          </p>
          {sanityChecks.length ? (
            <div className="mt-3 space-y-2">
              {sanityChecks.map((check, index) => (
                <div key={`${String(check.rule_id || 'rule')}-${index}`} className="rounded-md bg-surface-2 px-3 py-2 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xxs font-semibold text-foreground">{String(check.rule_id || '-')}</span>
                    {check.action ? <span className="rounded-full bg-card px-2 py-0.5 text-xxs text-secondary-text">{String(check.action)}</span> : null}
                    {(check.from_action || check.to_action) ? (
                      <span className="text-xxs text-muted-text">{String(check.from_action || '-')} → {String(check.to_action || '-')}</span>
                    ) : null}
                  </div>
                  {check.reason ? <p className="mt-1 text-secondary-text">{String(check.reason)}</p> : null}
                </div>
              ))}
            </div>
          ) : null}
          {requiredChanges.length ? (
            <Collapsible title={`要求修正 (${requiredChanges.length})`} defaultOpen={false} className="mt-3">
              <JsonViewer data={{ required_plan_changes: requiredChanges }} maxHeight="220px" />
            </Collapsible>
          ) : null}
        </div>
      ) : null}
    </div>
  );
};

/* ═══════════════════════════════════════════════
   Narrative Builders
   ═══════════════════════════════════════════════ */

function buildL1Narrative(result: AgentTraceRunResponse, stockSelection: Record<string, unknown> | null): string {
  const candidates = extractDiscoveryCandidates(result, stockSelection);
  const dataTools = result.tool_calls.filter((t) => t.tool.startsWith('get_') || t.tool.includes('quote'));
  const candidateExpertPackets = extractCandidateExpertPackets(result);
  const orchestrationMode = getRuntimeOrchestrationMode(result) || getSelectionOrchestrationMode(stockSelection);
  const reportIntent = getTraceReportIntent(result);

  if (candidates.length) {
    const sourceLabels = Array.from(new Set(candidates.flatMap((item) => (
      item.recallSources.length ? item.recallSources : item.source ? [item.source] : []
    )).map(displaySourceName))).slice(0, 3);
    const expertText = candidateExpertPackets.length
      ? `L1 已输出 ${candidateExpertPackets.length} 个候选发现专家包；`
      : orchestrationMode === 'expert_graph'
        ? 'L1 多专家候选发现已开启；'
        : '';
    return `${expertText}第一阶段已生成 ${candidates.length} 只候选股票，来源包括${sourceLabels.length ? sourceLabels.join('、') : '多路召回'}；候选会汇总成决策榜，并按策略、技术、资金、消息/情绪和基本面拆解证据。`;
  }
  if (orchestrationMode === 'expert_graph' && reportIntent && reportIntent !== 'watchlist_scan') {
    return `后端多专家模式已开启，但本次识别为 ${reportIntent}，未进入选股候选池链路。`;
  }
  if (dataTools.length) {
    return `调用了 ${dataTools.length} 个数据工具获取行情和基础数据。`;
  }
  return '等待数据层工具调用...';
}

function buildL4Narrative(debate: Record<string, unknown> | null, running: boolean): string {
  if (debate?.enabled === true && debate?.success === false) {
    return `辩论失败，未形成有效裁决：${String(debate.error || '结构化输出不完整')}`;
  }
  const judge = asRecord(debate?.judge_decision);
  if (judge?.final_action) {
    return `裁决：${traceActionLabel(judge.final_action)}。${String(judge.decision_summary || '')}`;
  }
  return running ? '等待决策层生成裁决。' : '本轮未生成独立裁决，请核对报告和风控结果。';
}

function buildL5Narrative(riskPayload: Record<string, unknown> | null, running: boolean): string {
  if (!riskPayload) return running ? '等待风控闸门校验。' : '本轮暂无风控校验记录。';
  if (riskPayload.status === 'failed') {
    return `风控闸门失败：${String(riskPayload.error || '目标或数据不一致')}`;
  }
  const gate = asRecord(riskPayload.risk_gate) || {};
  const status = String(gate.status || '-');
  const original = traceActionLabel(gate.original_action);
  const allowed = traceActionLabel(gate.allowed_action);
  if (status === 'passed') return `风控通过，允许执行「${allowed}」。`;
  if (status === 'blocked') return `风控阻断：原动作「${original}」被改为「${allowed}」。`;
  if (status === 'downgraded') return `动作已降级：「${original}」调整为「${allowed}」。`;
  return `风控状态：${status}`;
}

function buildObservabilityNarrative(
  llmTelemetry: Record<string, unknown> | null,
  judgeSanity: Record<string, unknown> | null,
): string {
  const totalCalls = toFiniteNumber(llmTelemetry?.total_calls) || 0;
  const totalTokens = toFiniteNumber(llmTelemetry?.total_tokens) || 0;
  const failedCalls = toFiniteNumber(llmTelemetry?.failed_calls) || 0;
  const checkCount = toFiniteNumber(judgeSanity?.check_count) || 0;
  const requiredChangeCount = toFiniteNumber(judgeSanity?.required_change_count) || 0;
  if (totalCalls || judgeSanity) {
    const llmText = totalCalls
      ? `LLM ${formatCount(totalCalls)} 次，Token ${formatCount(totalTokens)}${failedCalls ? `，失败 ${formatCount(failedCalls)} 次` : ''}`
      : '未记录 LLM 调用';
    const sanityText = judgeSanity
      ? `Judge sanity ${formatCount(checkCount)} 条校验，要求修正 ${formatCount(requiredChangeCount)} 项`
      : '未返回 Judge sanity';
    return `${llmText}；${sanityText}。`;
  }
  return '等待 Trace 汇总 LLM 调用、成本、延迟和 Judge sanity 修正。';
}

export default AgentTracePage;
