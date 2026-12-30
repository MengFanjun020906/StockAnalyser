import { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, ChevronDown, RefreshCw } from 'lucide-react';
import { newsSignalsApi, type NewsSignalCard } from '../api/newsSignals';
import { getParsedApiError, type ParsedApiError } from '../api/error';
import { ApiErrorAlert } from '../components/common';
import { cn } from '../utils/cn';
import { getTodayInShanghai } from '../utils/format';

const sections = [['', '全部'], ['company', '公司'], ['industry', '产业'], ['macro', '宏观']];
const sources: Record<string, string> = {
  cls_telegraph: '财联社电报', macro_finance: '宏观财经', xueqiu: '雪球', news_theme_daily: '主题日报',
};
const reactions = [['useful', '有用'], ['wrong', '有误'], ['noisy', '无关']];
const pageSize = 80;

function timeLabel(value?: string) {
  if (!value) return '—';
  const date = new Date(/(?:Z|[+-]\d\d:?\d\d)$/i.test(value) ? value : value + '+08:00');
  if (!Number.isFinite(date.getTime())) return '—';
  return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: 'Asia/Shanghai' });
}

function titleOf(item: NewsSignalCard) {
  const summary = item.summaryShort?.trim() || '';
  return summary.match(/^【([^】]+)】/)?.[1] || summary.split(/(?<=。)/)[0] || '查看快讯';
}

function sourceLink(value?: string) {
  try {
    const link = new URL(value || '');
    if (['https:', 'http:'].includes(link.protocol)) return link.href;
  } catch { /* Some archived items only contain the publisher name. */ }
}

function story(item: NewsSignalCard, headline: string) {
  const raw = [...(item.rawEpisodes || [])].sort((a, b) =>
    (b.publishedAt || '').localeCompare(a.publishedAt || ''))[0];
  const text = (raw?.content || raw?.normalizedContent || raw?.summary || item.summaryShort || '').trim();
  const bracket = text.match(/^【([^】]+)】/);
  const body = (bracket?.[1] === headline ? text.slice(bracket[0].length) :
    text === headline || (text.startsWith(headline) && headline.endsWith('。')) ? text.slice(headline.length) : text).trim();
  // Use the selected source text, never the generated headline, to verify a match.
  const publisherList = raw?.source === 'cls_telegraph';
  const original = raw?.source === 'news_theme_daily' ? raw.summary || '' :
    [publisherList && raw?.title, raw?.content || raw?.summary].filter(Boolean).join(' ');
  const direct = new Map<string, string>();
  const matched = new Map<string, string>();
  function identify(name: string, symbol: string, fromSource: boolean) {
    const code = symbol.trim().match(/^(?:SH|SZ|BJ|HK)?(\d{5,6})(?:\.(?:SH|SZ|BJ|HK))?$/i)?.[1];
    if (!code || name.length < 2 || /^\d+$/.test(name) || direct.has(code)) return;
    const alias = name.replace(/-(?:U|W|UW|WD|B)$/i, '');
    const named = original.includes(name) || (alias.length >= 3 && original.includes(alias));
    const coded = new RegExp(`(?:代码[：: ]*|[（(]|SH|SZ|BJ|HK)${code}(?![0-9])|\\b${code}\\.(?:SH|SZ|BJ|HK)\\b`, 'i').test(original);
    if (fromSource && (named || coded)) direct.set(code, name);
    else if (named && !matched.has(code)) matched.set(code, name);
  }
  for (const entry of raw?.stocks || []) {
    if (!entry || typeof entry !== 'object') continue;
    const stock = entry as Record<string, unknown>;
    identify(String(stock.name || '').trim(), String(stock.code || stock.symbol || stock.tsCode || ''), publisherList);
  }
  for (const impact of item.companyImpacts || []) {
    if (impact?.mappingStatus === 'mapped') identify(String(impact.name || '').trim(), String(impact.symbol || ''), false);
  }
  const themes = [...new Set(item.primaryIndustries || [])].filter(theme =>
    typeof theme === 'string' && theme.length >= 2 && theme !== '实时快讯' && original.includes(theme)
    && ![...direct.values(), ...matched.values()].includes(theme)).slice(0, 2);
  return { body, direct, matched, themes, stamp: raw?.publishedAt, link: sourceLink(raw?.url), publisher: sources[raw?.source || ''] || '消息来源' };
}

type StoryRef = { cardId: string; headline: string };
function StoryDetail(root: StoryRef) {
  const [history, setHistory] = useState<StoryRef[]>([]);
  const current = history[history.length - 1] || root;
  const top = useRef<HTMLDivElement>(null);
  function navigate(next: StoryRef[]) {
    setHistory(next);
    top.current?.scrollIntoView?.({ block: 'start' });
  }
  return <div ref={top} className="scroll-mt-16">
    {history.length > 0 && <>
      <button type="button" className="mb-2 text-sm text-primary-text" onClick={() => navigate(history.slice(0, -1))}>← 返回上一条</button>
      <h3 className="mb-3 font-semibold">{current.headline}</h3>
    </>}
    <StoryBody key={current.cardId} {...current} onOpen={next => {
      const index = history.findIndex(h => h.cardId === next.cardId);
      navigate(next.cardId === root.cardId ? [] : index >= 0 ? history.slice(0, index + 1) : [...history, next]);
    }} />
  </div>;
}

function StoryBody({ cardId, headline, onOpen }: StoryRef & { onOpen: (story: StoryRef) => void }) {
  const [item, setItem] = useState<NewsSignalCard>();
  const [error, setError] = useState<ParsedApiError>();
  const [retry, setRetry] = useState(0);
  const [feedback, setFeedback] = useState('');
  useEffect(() => {
    let active = true;
    newsSignalsApi.get(cardId).then(result => {
      if (active) setItem(result);
    }).catch(err => {
      if (active) setError(getParsedApiError(err));
    });
    return () => { active = false; };
  }, [cardId, retry]);

  async function respond(kind: string) {
    setFeedback('saving');
    try {
      await newsSignalsApi.feedback(cardId, kind);
      setFeedback(kind);
    } catch {
      setFeedback('failed');
    }
  }

  if (error) return <ApiErrorAlert error={error} actionLabel="重试" onAction={() => {
    setError(undefined);
    setRetry(value => value + 1);
  }} />;
  if (!item) return <p role="status" className="pb-5 text-sm text-muted-text">正在读取正文…</p>;
  const { body, direct, matched, themes, stamp, link, publisher } = story(item, headline);
  const step = item.reportedStep;
  const path = step?.hypothesis;
  const interrupted = step && ['澄清或尚未确认', '变更或中止'].includes(step.label);
  const related = item.storyContext;
  const other = related?.filter(node => !node.relatedTopic && node.shared.length === 1) || [];
  const thread = [...(related || []).filter(node => node.relatedTopic || node.shared.length > 1),
    { cardId, headline, publishedAt: stamp || '', shared: [], stage: step?.label, relatedTopic: step?.topic }]
    .sort((a, b) => a.publishedAt.localeCompare(b.publishedAt));
  const recorded = reactions.find(([key]) => feedback === key || Number(item.feedbackCounts?.[key]) > 0);
  return (
    <div className="pb-5 sm:pr-10">
      {item.sourceMismatch && <p className="mb-2 text-sm text-muted-text">未找到与标题一致的原文，仅展示摘要。</p>}
      {body && <p className="whitespace-pre-line break-words text-[15px] leading-[1.95] text-secondary-text">{body}</p>}
      {(direct.size || matched.size || themes.length) ? (
        <section aria-label="关联依据" className="mt-4 space-y-2 border-l-2 border-primary/40 pl-3 text-[13px] leading-6">
          {([
            [direct, '高', '原文点名或列出代码，来源也标注了该股'],
            [matched, '中', '按原文中的公司名匹配，缺少可核对的随文标注'],
          ] as const).map(([stocks, level, reason]) => stocks.size > 0 && (
            <div key={level}>
              <div className="flex flex-wrap items-baseline gap-x-4">
                <span className="font-medium text-primary-text">关联置信度 · {level}</span>
                {[...stocks].map(([code, name]) => <span key={code} className="inline-block font-medium">{name} <span className="font-mono text-xs text-muted-text">{code}</span></span>)}
              </div>
              <p className="text-secondary-text">{reason}</p>
            </div>
          ))}
          {themes.length > 0 && <p className="text-secondary-text">涉及主题 · {themes.join('、')}</p>}
          <p className="text-xs leading-5 text-muted-text">{direct.size || matched.size
            ? '仅衡量公司与消息的关联，不代表消息属实或股价会上涨。'
            : '个股关联待确认，原文不足以判断哪家公司受益。'}</p>
        </section>
      ) : <p className="mt-3 text-[13px] text-muted-text">暂无可核对的个股关联</p>}
      {thread.length > 1 && (
        <section className="mt-5 border-t border-border pt-4" aria-label="消息脉络">
          <h3 className="text-sm font-semibold">消息脉络 <span className="ml-2 text-xs font-normal text-muted-text">前后各 14 天 · 同类报道可能涉及不同事件</span></h3>
          <ol className="ml-1.5 mt-3 border-l border-border">
            {thread.map(node => <li key={node.cardId} className="relative pb-3 pl-4 last:pb-0">
              <span aria-hidden className={cn('absolute -left-1 top-1.5 h-2 w-2 rounded-full', node.cardId === cardId ? 'bg-primary' : 'bg-muted-text')} />
              <div className="flex flex-wrap gap-x-3 text-xs leading-5 text-muted-text">
                <time>{node.publishedAt.slice(5, 10)} {timeLabel(node.publishedAt)}</time>
                {node.cardId === cardId ? <span className="text-primary-text">当前消息</span> :
                  <span>{node.relatedTopic ? node.shared[0] : '共同提及 · ' + node.shared.join('、')}</span>}
                {node.stage && <span className="text-secondary-text">{node.relatedTopic && node.relatedTopic + ' · '}{node.stage}</span>}
              </div>
              {node.cardId === cardId ? <p className="text-sm font-medium">{node.headline}</p> :
                <button type="button" className="text-left text-sm leading-6 text-secondary-text hover:text-primary-text hover:underline"
                  onClick={() => onOpen(node)}>{node.headline}</button>}
            </li>)}
          </ol>
        </section>
      )}
      {other.length > 0 && <details className="mt-4 text-sm text-secondary-text">
        <summary className="cursor-pointer">同公司其他报道（{other.length}）</summary>
        {other.map(node => <button type="button" key={node.cardId} onClick={() => onOpen(node)}
          className="mt-2 block text-left leading-6 hover:text-primary-text hover:underline">
          <span className="mr-2 text-xs text-muted-text">{node.publishedAt.slice(5, 10)} · {node.shared[0]}</span>{node.headline}
        </button>)}
      </details>}
      {related === null && <p className="mt-3 text-xs text-muted-text">关联报道暂时无法读取</p>}
      {step && (path || interrupted) && <details className="mt-4 border-t border-border pt-3 text-sm">
        <summary className="cursor-pointer text-secondary-text">{interrupted ? '原有判断需复核' : '可能的传导路径'} <span className="ml-1 text-xs text-muted-text">{step.topic} · {step.label}</span></summary>
        {!interrupted && <>
          <p className="mt-2 text-xs text-muted-text">以下为推演，各环节需分别验证</p>
          <p className="mt-1 font-medium leading-6">{path}</p>
        </>}
        <p className="mt-2 leading-6 text-secondary-text"><span className="mr-2 font-medium text-primary-text">待核实</span>{step.question}</p>
      </details>}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-xs text-muted-text">
        {link ? <a href={link} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-primary-text hover:underline">
          {publisher} <ArrowUpRight size={14} aria-hidden />
        </a> : <span>{publisher === '消息来源' ? '未提供来源链接' : publisher}</span>}
        <div className="flex items-center gap-3">
          {feedback === 'failed' && <span role="alert">未提交，请重试</span>}
          {recorded ? <span role="status">已反馈 · {recorded[1]}</span> : reactions.map(([key, label]) => (
            <button type="button" key={key} disabled={feedback === 'saving'} onClick={() => void respond(key)}
              className="py-1.5 hover:text-foreground disabled:opacity-50">{label}</button>
          ))}
        </div>
      </div>
    </div>
  );
}

function Timeline({ day, layer }: { day: string; layer: string }) {
  const [items, setItems] = useState<NewsSignalCard[]>([]);
  const [selected, setSelected] = useState('');
  const [more, setMore] = useState(false);
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<ParsedApiError>();
  const [loading, setLoading] = useState(true);
  const anchor = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    let active = true;
    newsSignalsApi.list({ timeline: true, status: 'active', signalDate: day, signalLayer: layer || undefined,
      limit: pageSize, offset }).then(result => {
      if (!active) return;
      setItems(previous => [...new Map([...previous, ...result.items].map(row => [row.cardId, row])).values()]);
      setMore(Boolean(result.hasMore));
    }).catch(err => {
      if (active) setError(getParsedApiError(err));
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [day, layer, offset, attempt]);

  useEffect(() => {
    const button = anchor.current;
    if (button && button.getBoundingClientRect().top < 60) button.scrollIntoView?.({ block: 'start' });
  }, [selected]);

  return (
    <div className="divide-y divide-border">
      {items.map(row => {
        const open = selected === row.cardId;
        const title = titleOf(row);
        return (
          <article key={row.cardId} className={cn('px-3 transition-colors sm:px-6', open && 'bg-card')}>
            <h2>
              <button ref={open ? anchor : undefined} type="button" aria-expanded={open}
                className="group grid w-full scroll-mt-16 grid-cols-[3rem_1fr_1rem] items-start gap-2 py-4 text-left sm:grid-cols-[4rem_1fr_1rem] sm:gap-4 sm:py-5"
                onClick={() => setSelected(open ? '' : row.cardId)}>
                <span className={cn('mt-0.5 font-mono text-[13px] tabular-nums leading-6', open ? 'text-primary-text' : 'text-muted-text')}>
                  {timeLabel(row.publishedAt)}
                </span>
                <span className={cn('min-w-0 break-words text-[15px] leading-[1.75] group-hover:text-primary-text sm:text-[16px]', open ? 'font-semibold text-primary-text' : 'font-medium text-foreground')}>{title}</span>
                <ChevronDown aria-hidden size={16} className={cn('mt-1.5 text-muted-text transition-transform', open && 'rotate-180')} />
              </button>
            </h2>
            {open && <div className="sm:pl-20"><StoryDetail cardId={row.cardId} headline={title} /></div>}
          </article>
        );
      })}
      {loading && <p role="status" className="py-12 text-center text-sm text-muted-text">正在读取快讯…</p>}
      {error && <ApiErrorAlert error={error} actionLabel="重试" onAction={() => {
        setError(undefined); setLoading(true); setAttempt(n => n + 1);
      }} />}
      {!loading && !error && items.length === 0 && <p className="py-16 text-center text-sm text-muted-text">这一天暂无匹配的消息</p>}
      {!loading && !error && more && <button type="button" className="w-full py-5 text-sm text-primary-text hover:underline"
        onClick={() => { setLoading(true); setOffset(n => n + pageSize); }}>查看更早的消息</button>}
    </div>
  );
}

export default function NewsSignalsPage() {
  const today = getTodayInShanghai();
  const [day, setDay] = useState(today);
  const [layer, setLayer] = useState('');
  const [refresh, setRefresh] = useState(0);
  return (
    <div className="mx-auto max-w-[960px] px-3 py-5 sm:px-8 sm:py-9">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-[22px] font-semibold tracking-tight sm:text-2xl">消息信号</h1>
        <div className="flex items-center gap-2">
          <input aria-label="消息日期" type="date" max={today} value={day}
            onChange={event => setDay(event.target.value || today)}
            className="h-9 min-w-0 rounded-lg border border-border bg-card px-2 text-[13px] text-foreground" />
          <button type="button" aria-label="刷新消息" onClick={() => setRefresh(n => n + 1)}
            className="grid h-9 w-9 place-items-center rounded-lg border border-border bg-card text-secondary-text hover:text-primary-text">
            <RefreshCw size={15} />
          </button>
        </div>
      </div>
      <div className="flex items-center justify-between border-b border-border">
        <div className="flex gap-5 sm:gap-8" role="group" aria-label="消息分类">
          {sections.map(([key, label]) => <button key={key} type="button" aria-pressed={layer === key} onClick={() => setLayer(key)}
            className={cn('border-b-2 pb-3 text-sm transition-colors', layer === key ? 'border-primary font-semibold text-primary-text' : 'border-transparent text-secondary-text hover:text-foreground')}>
            {label}
          </button>)}
        </div>
        <span className="pb-3 text-xs text-muted-text">北京时间</span>
      </div>
      <Timeline key={day + layer + refresh} day={day} layer={layer} />
    </div>
  );
}
