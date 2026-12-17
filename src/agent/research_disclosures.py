"""Page-level evidence from the CNINFO A-share disclosure archive."""
from __future__ import annotations

import re
import subprocess
import time
from datetime import date
from urllib.parse import parse_qs, urlsplit

import requests

from src.agent.tools.registry import ToolDefinition, ToolParameter


_MAX_BYTES = 12 * 1024 * 1024
_MAX_PAGES = 100
_DENIAL = re.compile(r"(?:未|不|没有|并无|尚无|从未|否认|不存在)[^。！？；]{0,42}"
                     r"(?:持有|参股|投资|股权|合作|签署|合同|订单|业务关系|关联关系|收入|供应)")


def _archive_url(row, code, day):
    """Rebuild a fixed-origin URL from a matched disclosure, never follow arbitrary links."""
    symbol = str(row.get("ts_code") or row.get("stock_code") or "").split(".")[0]
    stamp = str(row.get("ann_date") or "").replace("-", "")[:8]
    if symbol != code or stamp != day.strftime("%Y%m%d"):
        return None
    try:
        url = urlsplit(str(row.get("url") or ""))
    except ValueError:
        return None
    if url.scheme not in ("http", "https"):
        return None
    if url.netloc == "static.cninfo.com.cn":
        match = re.fullmatch(r"/finalpage/(\d{4}-\d\d-\d\d)/(\d{6,18})\.pdf", url.path, re.I)
        if not match or match[1] != day.isoformat():
            return None
        return "https://static.cninfo.com.cn" + url.path
    if url.netloc == "www.cninfo.com.cn" and url.path == "/new/disclosure/detail":
        query = parse_qs(url.query)
        ident = query.get("announcementId", [""])[0]
        if query.get("stockCode") == [code] and re.fullmatch(r"\d{6,18}", ident):
            return f"https://static.cninfo.com.cn/finalpage/{day.isoformat()}/{ident}.PDF"
    return None


def _pages(url):
    deadline = time.monotonic() + 10
    with requests.get(url, stream=True, timeout=(5, 6), allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("公告下载失败")
        data = bytearray()
        for block in response.iter_content(65536):
            if time.monotonic() > deadline:
                raise TimeoutError
            if len(data) + len(block) > _MAX_BYTES:
                raise ValueError("文件超限")
            data.extend(block)
    if not data.startswith(b"%PDF-"):
        raise ValueError("格式异常")
    result = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", "-l", str(_MAX_PAGES + 1), "-", "-"],
        input=bytes(data), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=6, check=True,
    )
    return result.stdout.decode("utf-8", errors="replace").removesuffix("\f").split("\f")


def topic_pattern(keyword):
    # The legal entity and its model appear under different names in Chinese filings.
    return r"DeepSeek|深度求索" if keyword.casefold() in {"deepseek", "深度求索"} else re.escape(keyword)


def _issuer_stake(text, offsets, keyword):
    """Bind an explicit issuer-level percentage to a unique target alias in this filing."""
    alias = r"[（(](?:以下简称|下称)[：:]?[“\"]标的公司[”\"][）)]"
    if len(re.findall(alias, text)) != 1:
        return None
    binding = re.search(r"(?:" + topic_pattern(keyword) + r")[\u4e00-\u9fff]{0,24}" + alias, text, re.I)
    if not binding:
        return None
    pattern = (r"(?:本公司|公司)通过[\u4e00-\u9fff]{2,24}间接投资标的公司[^。；！？]{0,42}?"
               r"穿透持股比例(?:为|约为|为约)?(\d{1,3}(?:\.\d+)?)%[^。；！？]{0,110}")
    hits = list(re.finditer(pattern, text))
    if len(hits) != 1 or hits[0].start() < binding.end() or not 0 < float(hits[0][1]) <= 100:
        return None
    hit = hits[0]
    prefix = text[:hit.start()].split("。")[-1]
    if re.search(r"假设|预计|如果|可能|其他|拟|未|假如|测算|若|子$", prefix):
        return None
    return dict(percent=hit[1], excerpt=hit[0], page=next(i for i, n in enumerate(offsets, 1) if n > hit.start()))


def _extract(pages, keyword, code):
    clean = [re.sub(r"\s+", "", p) for p in pages[:_MAX_PAGES]]
    if not clean or not re.search(r"(?:证券|股票)代码[：:]?" + code + r"(?!\d)", clean[0]):
        return [], "无法核对公告首页证券代码"
    text = "".join(clean)
    offsets = []
    end = 0
    for page in clean:
        end += len(page)
        offsets.append(end)
    passages = []
    for sentence in re.finditer(r"[^。！？]+[。！？]?", text):
        value = sentence[0]
        hit = re.search(topic_pattern(keyword), value, re.I)
        if not hit:
            continue
        start = max(0, hit.start() - 135)
        snippet = value[start:start + 360]
        a = sentence.start() + start
        b = a + len(snippet)
        first = next(i for i, n in enumerate(offsets, 1) if n > a)
        last = next(i for i, n in enumerate(offsets, 1) if n >= b)
        excerpt = ("…" if start else "") + snippet + ("…" if b < sentence.end() else "")
        passages.append(dict(page=first, end_page=last, excerpt=excerpt,
                             check_negation=bool(_DENIAL.search(snippet))))
    passages.sort(key=lambda p: not p["check_negation"])
    if not passages:
        return [], "已读取范围内未找到关键词"
    stake = _issuer_stake(text, offsets, keyword)
    if stake:
        for row in passages:
            if "间接投资" in row["excerpt"] and "标的公司" in row["excerpt"]:
                row["issuer_stake"] = stake
    passages.sort(key=lambda p: (not p["check_negation"], not p.get("issuer_stake")))
    return passages[:3], ""


def read_disclosure(base, stock_code, ann_date, keyword, as_of, title_contains="", fund_names=()):
    """Use existing announcement indexes; preserve gaps when text cannot be verified."""
    code = str(stock_code).strip()
    term = re.sub(r"\s+", "", str(keyword or ""))
    try:
        day = date.fromisoformat(str(ann_date))
        if day > date.fromisoformat(as_of) or not re.fullmatch(r"\d{6}", code) or not 2 <= len(term) <= 40:
            raise ValueError
    except ValueError:
        return dict(status="invalid", error="需要六位证券代码、已披露日期和2至40字的关键词")
    stamp = day.strftime("%Y%m%d")
    chain, docs = [], {}
    for source in ("get_tushare_announcements", "get_stock_disclosure_events"):
        if source not in base:
            continue
        try:
            payload = base.execute(source, stock_code=code, start_date=stamp, end_date=stamp, limit=30)
            rows = payload.get("items") or []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                url = _archive_url(row, code, day)
                title = str(row.get("title") or "")
                if url and str(title_contains or "") in title:
                    docs[url] = title[:160]
            chain.append(dict(provider=source, result=payload.get("status"), matched=len(docs)))
        except Exception:
            chain.append(dict(provider=source, result="failed"))
        if docs:
            break
    if not docs:
        return dict(status="empty", items=[], source_chain=chain, error="未定位到匹配公司和日期的巨潮原文")
    items, gaps = [], []
    if len(docs) > 2:
        gaps.append("同日匹配超过两份，仅检查前两份，可指定标题缩小范围")
    for url, title in list(docs.items())[:2]:
        try:
            pages = _pages(url)
            hits, reason = _extract(pages, term, code)
            if not hits and reason == "已读取范围内未找到关键词":
                for fund in fund_names[:3] if isinstance(fund_names, (list, tuple)) else ():
                    if not isinstance(fund, str) or not re.fullmatch(r"[\u4e00-\u9fff]{4,12}", fund):
                        continue
                    hits, reason = _extract(pages, fund, code)
                    if hits:
                        for hit in hits:
                            hit["fund_only"] = fund
                        break
        except FileNotFoundError:
            gaps.append("未安装公告解析器")
            break
        except (subprocess.SubprocessError, requests.RequestException, ValueError, OSError):
            gaps.append("原文下载或解析失败")
            continue
        if reason:
            gaps.append(reason)
        if len(pages) > _MAX_PAGES or any(not p.strip() for p in pages):
            gaps.append("文件超出页数限制或存在无法提取文本的页面")
        for hit in hits:
            items.append(dict(**hit, title=title, stock_code=code, ann_date=day.isoformat(),
                              source="巨潮资讯", url=f"{url}#page={hit['page']}"))
    if not items:
        return dict(status="empty", items=[], source_chain=chain, error="；".join(dict.fromkeys(gaps)))
    return dict(status="partial" if gaps else "ok", items=items, source_chain=chain,
                gaps=list(dict.fromkeys(gaps)), basis="按关键词摘录，每份至多三段。否定词仅提示复核，请核对主体和披露日期。")


def disclosure_tool(base, as_of):
    return ToolDefinition(
        "research_disclosure",
        "查A股指定披露日的巨潮公告正文，提供原文与页码。先查公告目录确定日期，关键词用简称或核心名词。",
        [ToolParameter("stock_code", "string", "六位证券代码"),
         ToolParameter("ann_date", "string", "实际披露日期 YYYY-MM-DD"),
         ToolParameter("keyword", "string", "原文关键词，不超过40字"),
         ToolParameter("title_contains", "string", "可选标题片段", required=False)],
        lambda **kwargs: read_disclosure(base, as_of=as_of, **kwargs))
