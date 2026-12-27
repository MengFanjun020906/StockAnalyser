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
  const names = new Map<string, string>();
  // Only identify names present in both the publisher's list and the actual text.
  for (const entry of raw?.stocks || []) {
    if (!entry || typeof entry !== 'object') continue;
    const stock = entry as Record<string, unknown>;
    const name = String(stock.name || '').trim();
    const code = String(stock.code || stock.symbol || stock.tsCode || '').split('.')[0];
    if (name.length >= 2 && (headline.includes(name) || text.includes(name)) && /^\d{5,6}$/.test(code)) {
      names.set(code, name);
    }
  }
  return { body, names, link: sourceLink(raw?.url), publisher: sources[raw?.source || ''] || '消息来源' };
}

function StoryDetail({ cardId, headline }: { cardId: string; headline: string }) {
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
  const { body, names, link, publisher } = story(item, headline);
  const recorded = reactions.find(([key]) => feedback === key || Number(item.feedbackCounts?.[key]) > 0);
  return (
    <div className="pb-5 sm:pr-10">
      {body && <p className="whitespace-pre-line break-words text-[15px] leading-[1.95] text-secondary-text">{body}</p>}
      {names.size > 0 && (
        <p className="mt-3 text-[13px] leading-6 text-secondary-text">
          <span className="mr-3 text-muted-text">文中提及</span>
          {[...names].map(([code, name]) => <span key={code} className="mr-4 inline-block">{name} <span className="font-mono text-xs text-muted-text">{code}</span></span>)}
        </p>
      )}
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
