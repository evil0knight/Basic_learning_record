#!/usr/bin/env python3
"""Sync the public WeRead dashboard. Python 3.11+, standard library only."""
from __future__ import annotations

import argparse
import calendar
from datetime import date, datetime, timedelta, timezone
import html
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / '微信读书.md'
GATEWAY = 'https://i.weread.qq.com/api/agent/gateway'
VERSION = '1.0.6'
TZ = timezone(timedelta(hours=8))
START, END = '<!-- WXREAD_START -->', '<!-- WXREAD_END -->'


class SyncError(Exception):
    pass


class AuthError(SyncError):
    pass


def number(value):
    """Missing/invalid values stay missing, never become invented zeroes."""
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) and result >= 0 else None
    except (ValueError, TypeError):
        return None


def num(value, default=0):
    result = number(value)
    return result if result is not None else default


def esc(value):
    return html.escape(str(value if value is not None else ''), quote=True)


def duration(value):
    seconds = number(value)
    if seconds is None:
        return '暂无数据'
    h, m = divmod(int(seconds) // 60, 60)
    if seconds and not h and not m:
        return '不足 1 分钟'
    return f'{h} 小时 {m} 分' if h else f'{m} 分钟'


def day(value):
    try:
        seconds = number(value)
        return datetime.fromtimestamp(seconds, TZ).date() if seconds else None
    except (ValueError, OverflowError, OSError):
        return None


def date_text(value):
    result = day(value)
    return result.isoformat() if result else '暂无数据'


def safe_url(value):
    if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value):
        return ''
    try:
        parsed = urlsplit(value)
        return value if parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password else ''
    except ValueError:
        return ''


class Client:
    def __init__(self, key):
        self.key = key
        self.warnings = set()

    def call(self, api, **params):
        payload = json.dumps({'api_name': api, 'skill_version': VERSION, **params}).encode()
        for attempt in range(3):
            request = Request(GATEWAY, data=payload, headers={
                'Authorization': f'Bearer {self.key}', 'Content-Type': 'application/json',
                'User-Agent': 'WeReadDashboard/1.0',
            })
            try:
                with urlopen(request, timeout=25) as response:
                    data = json.load(response)
                if not isinstance(data, dict):
                    raise SyncError(f'{api}: 响应不是 JSON 对象')
                code = data.get('errcode', 0)
                if code not in (0, '0', None):
                    # Never print server text or response bodies: they may contain secrets.
                    raise SyncError(f'{api}: 接口返回业务错误，请检查 Key 和接口权限')
                # The documented gateway returns top-level fields; tolerate a data envelope.
                if isinstance(data.get('data'), dict):
                    data = data['data']
                    if data.get('errcode', 0) not in (0, '0', None):
                        raise SyncError(f'{api}: 数据层返回业务错误')
                return data
            except HTTPError as exc:
                if exc.code in (401, 403):
                    raise AuthError(f'{api}: HTTP {exc.code}，请更新 WXREAD_API_KEY') from None
                if exc.code != 429 and exc.code < 500:
                    raise SyncError(f'{api}: HTTP {exc.code}') from None
                failure = f'{api}: HTTP {exc.code}'
            except (URLError, TimeoutError, OSError, ValueError):
                failure = f'{api}: 网络超时或响应格式异常'
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))
        raise SyncError(failure)

    def optional(self, api, **params):
        try:
            return self.call(api, **params)
        except AuthError:
            raise
        except SyncError:
            self.warnings.add(api)
            return {}


def valid_list(data, field):
    value = data.get(field, [])
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def daily_buckets(data, field, begin, end):
    """Only documented DAILY buckets; annual readTimes are monthly, never use here."""
    source = data.get(field)
    if not isinstance(source, dict):
        return {}, set()
    if not source and num(data.get('totalReadTime')) > 0:
        return {}, set()
    values = {}
    for key, value in source.items():
        d = day(key)
        seconds = number(value)
        if d is None or seconds is None:
            return {}, set()
        if begin <= d <= end:
            values[d.isoformat()] = seconds
    covered = {(begin + timedelta(days=n)).isoformat() for n in range((end-begin).days+1)}
    return values, covered


def book_info(data):
    """Accept gateway metadata envelopes without losing book fields."""
    result = dict(data)
    for field in ('bookInfo', 'book'):
        if isinstance(data.get(field), dict):
            result.update({k: v for k, v in data[field].items() if v is not None and v != ''})
    return result


def book_metadata(base, info, *statistics):
    """Use actual book fields, not chapter sums or progress-based word estimates."""
    bid = str(base['bookId'])
    sources = [base]
    for stats in reversed(statistics):
        for entry in valid_list(stats, 'readLongest'):
            candidate = entry.get('book')
            if isinstance(candidate, dict) and str(candidate.get('bookId')) == bid:
                sources.append(book_info(candidate))
    sources.append(info)
    merged = dict(base)
    for source in sources:
        for key, value in source.items():
            if value is None or value == '':
                continue
            if key == 'wordCount' and not num(value):
                continue
            if key == 'newRating' and not (0 < num(value) <= 100):
                continue
            merged[key] = value
    return merged


def book_reading_time(bid, overall, annually, monthly, progress):
    """Keep overall/year/month scopes distinct; a progress zero is inconclusive."""
    for label, data in [('累计阅读', overall), ('本年阅读', annually), ('本月阅读', monthly)]:
        for entry in valid_list(data, 'readLongest'):
            book = entry.get('book')
            if isinstance(book, dict) and str(book.get('bookId')) == bid:
                seconds = number(entry.get('readTime'))
                if seconds is not None and seconds > 0:
                    return seconds, label
    recorded = number(progress.get('recordReadingTime'))
    if recorded is not None and recorded > 0:
        return recorded, '进度记录时长'
    # Zero in this field does not prove the book has never been read.
    return None, '阅读时长'


def all_notebooks(client, first):
    """Traverse every lastSort page; fail on bad cursors rather than truncate."""
    page, books, seen = first, {}, set()
    for _ in range(1000):
        if not isinstance(page.get('books'), list):
            raise SyncError('笔记本响应缺少 books 数组，保留旧页面')
        rows = valid_list(page, 'books')
        for row in rows:
            if row.get('bookId'):
                books[str(row['bookId'])] = row
        if page.get('hasMore', 0) in (0, '0', False, None):
            return list(books.values())
        cursor = rows[-1].get('sort') if rows else None
        if number(cursor) is None or str(cursor) in seen:
            raise SyncError('笔记本分页游标无效或重复，保留旧页面')
        seen.add(str(cursor))
        page = client.call('/user/notebooks', count=100, lastSort=cursor)
    raise SyncError('笔记本分页超过安全上限，未发布不完整评论')


def all_reviews(client, public, notebooks):
    """Own comments only, for shelf entries explicitly marked public."""
    public_by_id = {str(b['bookId']): b for b in public}
    result, identities = [], set()
    for nb in notebooks:
        bid = str(nb.get('bookId'))
        if bid not in public_by_id or number(nb.get('reviewCount')) == 0:
            continue
        cursor, seen = 0, {'0'}
        for _ in range(1000):
            page = client.call('/review/list/mine', bookid=bid, count=100, synckey=cursor)
            if not isinstance(page.get('reviews'), list):
                raise SyncError('个人评论响应缺少 reviews 数组，保留旧页面')
            for row in valid_list(page, 'reviews'):
                review = row.get('review', row)
                # Some gateway wrappers add one more review envelope.
                if isinstance(review, dict) and isinstance(review.get('review'), dict):
                    review = review['review']
                if not isinstance(review, dict):
                    continue
                text, abstract = review.get('content'), review.get('abstract')
                if not text and not abstract:
                    continue
                identity = (bid, str(review.get('reviewId'))) if review.get('reviewId') else (
                    bid, str(review.get('createTime')), str(text), str(abstract), str(review.get('chapterUid')))
                if identity in identities:
                    continue
                identities.add(identity)
                result.append({'bookId': bid, 'title': public_by_id[bid].get('title') or '未命名书籍',
                               'text': str(text or ''), 'abstract': str(abstract or ''),
                               'chapter': str(review.get('chapterName') or ''),
                               'date': review.get('createTime'), 'star': review.get('star'),
                               'readerLink': public_by_id[bid].get('readerLink') or public_by_id[bid].get('deepLink')})
            if page.get('hasMore', 0) in (0, '0', False, None):
                break
            next_cursor = page.get('synckey')
            if number(next_cursor) is None or str(next_cursor) in seen:
                raise SyncError('个人评论分页游标无效或重复，保留旧页面')
            seen.add(str(next_cursor))
            cursor = next_cursor
        else:
            raise SyncError('个人评论分页超过安全上限，未发布不完整评论')
    result.sort(key=lambda r: num(r.get('date')), reverse=True)
    return result


def collect(client, now, limit, publish_notes=False, publish_reviews=True):
    today = now.date()
    shelf = client.call('/shelf/sync')
    if not isinstance(shelf.get('books'), list):
        raise SyncError('/shelf/sync: 缺少 books 数组，保留旧页面')
    monthly = client.call('/readdata/detail', mode='monthly')
    overall = client.call('/readdata/detail', mode='overall')
    if number(monthly.get('totalReadTime')) is None or number(overall.get('totalReadTime')) is None:
        raise SyncError('阅读统计缺少 totalReadTime，保留旧页面')
    annually = client.optional('/readdata/detail', mode='annually')
    notebooks = (client.call('/user/notebooks', count=100) if publish_reviews
                 else client.optional('/user/notebooks', count=20))
    daily, covered = daily_buckets(annually, 'dailyReadTimes', date(today.year, 1, 1), today)
    current, current_covered = daily_buckets(monthly, 'readTimes', today.replace(day=1), today)
    daily.update(current)
    covered.update(current_covered)
    first = today-timedelta(days=29)
    if first.month != today.month or first.year != today.year:
        previous = client.optional('/readdata/detail', mode='monthly', baseTime=int(datetime.combine(first, datetime.min.time(), TZ).timestamp()))
        end = today.replace(day=1)-timedelta(days=1)
        values, coverage = daily_buckets(previous, 'readTimes', first.replace(day=1), end)
        daily.update(values)
        covered.update(coverage)
    # Exclude private and unknown-privacy entries from public book details.
    public = [b for b in valid_list(shelf, 'books') if b.get('secret') in (0, '0') and b.get('bookId')]
    public.sort(key=lambda b: num(b.get('readUpdateTime')), reverse=True)
    candidates = [b for b in public if num(b.get('readUpdateTime')) > 0 or num(b.get('finishReading')) == 1][:limit]
    books = []
    for base in candidates:
        bid = str(base['bookId'])
        progress = client.optional('/book/getprogress', bookId=bid).get('book')
        if not isinstance(progress, dict) or number(progress.get('progress')) is None:
            client.warnings.add('/book/getprogress')
            continue
        info = book_info(client.optional('/book/info', bookId=bid))
        item = {**book_metadata(base, info, overall, annually, monthly), **progress, 'bookId': bid}
        item['finished'] = num(progress.get('progress')) == 100 and day(progress.get('finishTime')) is not None
        item['lastRead'] = progress.get('updateTime') or base.get('readUpdateTime')
        item['readingSeconds'], item['readingTimeLabel'] = book_reading_time(
            bid, overall, annually, monthly, progress)
        # The API has no documented first-read field; do not invent a start date.
        if num(progress.get('isStartReading')) or num(progress.get('progress')) or num(base.get('readUpdateTime')):
            books.append(item)
    notebook_rows = all_notebooks(client, notebooks) if publish_reviews else valid_list(notebooks, 'books')
    reviews = all_reviews(client, public, notebook_rows) if publish_reviews else []
    notes = []
    if publish_notes:
        public_by_id = {str(b['bookId']): b for b in public}
        recent = sorted(notebook_rows, key=lambda b: num(b.get('sort')), reverse=True)
        for nb in [b for b in recent if str(b.get('bookId')) in public_by_id][:3]:
            bid = str(nb['bookId'])
            result = client.optional('/book/bookmarklist', bookId=bid)
            chapters = {str(c.get('chapterUid')): c.get('title', '') for c in valid_list(result, 'chapters')}
            for mark in valid_list(result, 'updated'):
                if mark.get('markText') and day(mark.get('createTime')):
                    notes.append({'text': str(mark['markText'])[:240], 'date': mark['createTime'],
                                  'title': public_by_id[bid].get('title', ''),
                                  'chapter': chapters.get(str(mark.get('chapterUid')), '')})
        notes.sort(key=lambda n: num(n['date']), reverse=True)
    return {'now': now.isoformat(), 'monthly': monthly, 'overall': overall,
            'books': books, 'daily': daily, 'covered': sorted(covered),
            'noteCount': notebooks.get('totalNoteCount'), 'notes': notes[:1],
            'publishNotes': publish_notes, 'reviews': reviews, 'publishReviews': publish_reviews,
            'warnings': sorted(client.warnings), 'limit': limit}


def section(title, caption, content):
    return f'<section class="wr-section" aria-label="{esc(title)}"><div class="wr-heading"><h3>{esc(title)}</h3><span class="wr-small">{esc(caption)}</span></div>{content}</section>'


def empty(text):
    return f'<div class="wr-panel wr-empty">{esc(text)}</div>'


def heatmap(model, today):
    daily, covered = model['daily'], set(model['covered'])
    if not any(d.startswith(str(today.year)) for d in covered):
        return empty('暂无逐日阅读数据，年度总时长不能替代每日记录。')
    start = date(today.year, 1, 1)
    total = 366 if calendar.isleap(today.year) else 365
    offset = start.weekday()
    width = 26 + ((total+offset-1)//7+1)*12
    out = [f'<svg class="wr-heatmap" viewBox="0 0 {width} 112" role="img" aria-label="{today.year} 年逐日阅读时长"><title>阅读足迹，灰色未知日期不代表零阅读</title>']
    for month in range(1, 13):
        col = ((date(today.year, month, 1)-start).days+offset)//7
        out.append(f'<text x="{26+col*12}" y="12">{month}月</text>')
    for row, text in [(0, '一'), (2, '三'), (4, '五'), (6, '日')]:
        out.append(f'<text x="0" y="{32+row*12}">{text}</text>')
    for n in range(total):
        d = start+timedelta(days=n)
        col, row = divmod(n+offset, 7)
        key = d.isoformat()
        seconds = num(daily.get(key))
        known = key in covered and d <= today
        level = sum(seconds >= threshold for threshold in (60, 1800, 3600, 7200))
        cls = ('wr-l'+str(level) if level else 'wr-cell') if known else 'wr-unknown'
        label = duration(seconds) if known else ('尚未到来' if d > today else '暂无数据')
        out.append(f'<rect class="{cls}" x="{26+col*12}" y="{24+row*12}" width="9" height="9" rx="2"><title>{key} · {label}</title></rect>')
    out.append('</svg>')
    return '<div class="wr-panel"><div class="wr-scroll">'+''.join(out)+'</div><div class="wr-legend">少<i></i><i></i><i></i><i></i><i></i>多 · 空心为暂无数据</div></div>'


def trend(model, today):
    dates = [today-timedelta(days=29-n) for n in range(30)]
    covered = set(model['covered'])
    if not any(d.isoformat() in covered for d in dates):
        return empty('暂无近 30 天逐日阅读记录。')
    ceiling = max(30, math.ceil(max((num(model['daily'].get(d.isoformat()))/60 for d in dates), default=0)/30)*30)
    out = ['<svg class="wr-trend" viewBox="0 0 640 158" role="img" aria-label="近 30 天每日阅读时长"><title>近 30 天阅读时长，单位为分钟</title>']
    for i in range(4):
        y = 15+i*36
        out.append(f'<text x="0" y="{y+3}">{ceiling*(3-i)/3:g}m</text><line class="wr-gridline" x1="36" x2="634" y1="{y}" y2="{y}"/>')
    for n, d in enumerate(dates):
        known = d.isoformat() in covered
        seconds = num(model['daily'].get(d.isoformat()))
        height = seconds/60/ceiling*108 if known else 3
        cls = ('wr-peak' if seconds >= 3600 else 'wr-bar') if known else 'wr-unknown'
        label = duration(seconds) if known else '暂无数据'
        out.append(f'<rect class="{cls}" x="{39+n*20}" y="{123-height:.2f}" width="11" height="{height:.2f}" rx="2"><title>{d} · {label}</title></rect>')
        if n % 6 == 0 or n == 29:
            out.append(f'<text x="{44+n*20}" y="146" text-anchor="middle">{d:%m.%d}</text>')
    return '<div class="wr-panel wr-scroll">'+''.join(out)+'</svg><p class="wr-small">未知日期显示为空心标记，不计作零分钟。</p></div>'


def book_card(book):
    title, author = esc(book.get('title') or '未命名书籍'), esc(book.get('author') or '作者暂无')
    pct = min(100, max(0, num(book.get('progress'))))
    cover = safe_url(book.get('cover'))
    if cover:
        cover_html = f'<div class="wr-cover wr-real-cover"><img src="{esc(cover)}" alt="{title}封面" loading="lazy" referrerpolicy="no-referrer" /></div>'
    else:
        cover_html = f'<div class="wr-cover" style="--book-bg:#40594e;--book-fg:#e6e2c5"><span class="wr-cover-top">THE READING ROOM</span><span class="wr-cover-name">{title[:60]}</span><span class="wr-cover-author">暂无封面</span></div>'
    progress = '<span class="wr-finished">✓ 已读完</span>' if book['finished'] else f'<span class="wr-ring" style="--progress:{pct:g}%"><span>{pct:g}%</span></span>'
    count = number(book.get('wordCount'))
    words = (f'{count/10000:.1f} 万字' if count >= 10000 else f'{int(count)} 字') if count is not None else '字数暂无'
    rating = number(book.get('newRating'))
    score = f'{rating/10:.1f} / 10' if rating is not None and 0 < rating <= 100 else '暂无评分'
    last = book.get('finishTime') if book['finished'] else book.get('lastRead')
    card = f'''<details class="wr-book"><summary aria-label="{title}，点击切换阅读详情"><div class="wr-inner"><div class="wr-face">{cover_html}<div class="wr-book-name" title="{title}">{title}</div><div class="wr-author" title="{author}">{author}</div><div class="wr-book-bottom">{progress}<span>{words}</span></div></div><div class="wr-face wr-back"><span class="wr-eyebrow">READING NOTES</span><div class="wr-book-name" title="{title}">{title}</div><dl><dt>{esc(book.get('readingTimeLabel', '阅读时长'))}</dt><dd>{duration(book.get('readingSeconds'))}</dd><dt>全书字数</dt><dd>{words}</dd><dt>读者评分</dt><dd>{score}</dd><dt>{'读完时间' if book['finished'] else '最近阅读'}</dt><dd>{date_text(last)}</dd></dl><div class="wr-back-hint">悬停查看 · 点击固定 / 收起</div></div></div></summary></details>'''
    link = safe_url(book.get('readerLink')) or safe_url(book.get('deepLink'))
    # Link lives outside summary so tapping it never toggles the card.
    if link:
        card = '<div class="wr-book-wrap">'+card+f'<a class="wr-reader-link" href="{esc(link)}" target="_blank" rel="noopener noreferrer">打开阅读 ↗</a></div>'
    return card


def category_panel(overall):
    categories = [c for c in valid_list(overall, 'preferCategory') if num(c.get('readingTime')) > 0]
    total = sum(num(c.get('readingTime')) for c in categories)
    if not total:
        return empty('暂无阅读分类统计。')
    out = []
    for c in sorted(categories, key=lambda c: num(c.get('readingTime')), reverse=True)[:8]:
        pct = num(c.get('readingTime'))/total*100
        count = number(c.get('readingCount'))
        name = c.get('categoryTitle') or c.get('parentCategoryTitle') or '未分类'
        suffix = f'{int(count)} 本 · ' if count is not None else ''
        out.append(f'<div class="wr-category"><div class="wr-category-label"><span>{esc(name)}</span><span class="wr-small">{suffix}{pct:.0f}%</span></div><div class="wr-track"><span style="--amount:{pct:.2f}%;--opacity:1"></span></div></div>')
    return '<div class="wr-panel">'+''.join(out)+'<p class="wr-small wr-chart-note">占比按已返回分类的阅读时长计算。</p></div>'


def reviews_panel(model):
    if not model.get('publishReviews', False):
        return section('我的评论', '公开阅读书籍中的个人想法与书评', empty('评论展示已关闭。'))
    reviews = model.get('reviews', [])
    if not reviews:
        return section('我的评论', '公开阅读书籍中的个人想法与书评', empty('当前书架的公开阅读书籍中暂无可获取的个人评论。'))
    # Group by book to keep the page manageable while retaining every full text.
    groups = {}
    for review in reviews:
        groups.setdefault(review['bookId'], []).append(review)
    out = ['<div class="wr-reviews">']
    for rows in groups.values():
        out.append(f'<details class="wr-review-book"><summary><span>{esc(rows[0]["title"])}</span><span class="wr-small">{len(rows)} 条评论 · 展开查看</span></summary><div class="wr-review-list">')
        for review in rows:
            abstract = f'<blockquote class="wr-review-abstract">{esc(review["abstract"])}</blockquote>' if review.get('abstract') else ''
            text = f'<p class="wr-review-text">{esc(review["text"])}</p>' if review.get('text') else ''
            star = number(review.get('star'))
            score = f' · {star:g} / 5 星' if star is not None and star <= 5 else ''
            chapter = f' · {esc(review["chapter"])}' if review.get('chapter') else ''
            link = safe_url(review.get('readerLink'))
            anchor = f'<a class="wr-reader-link" href="{esc(link)}" target="_blank" rel="noopener noreferrer">打开阅读 ↗</a>' if link else ''
            out.append(f'<article class="wr-review-item"><div class="wr-small">{date_text(review.get("date"))}{chapter}{score}</div>{abstract}{text}{anchor}</article>')
        out.append('</div></details>')
    out.append('</div>')
    return section('我的评论', f'公开阅读书籍 · {len(groups)} 本书 / {len(reviews)} 条 · 全文展示', ''.join(out))


def render(model):
    now = datetime.fromisoformat(model['now']).astimezone(TZ)
    today = now.date()
    monthly, overall = model['monthly'], model['overall']
    finished_stat = next((s.get('counts') for s in valid_list(monthly, 'readStat') if s.get('stat') == '读完'), None)
    average = number(monthly.get('dayAverageReadTime'))
    avg = f'{average/60:.0f}' if average is not None else '—'
    finished_value = esc(finished_stat) if finished_stat is not None else '—'
    note_count = number(model.get('noteCount'))
    note_total = f'{int(note_count)} 条' if note_count is not None else '暂无数据'
    read_days = number(overall.get('readDays'))
    days = f'{int(read_days)} 天' if read_days is not None else '暂无数据'
    warning = '部分可选数据暂不可用；' if model.get('warnings') else ''
    out = [f'<div class="wr-status"><span class="wr-badge">已同步</span><span>{warning}更新于 {now:%Y-%m-%d %H:%M}（北京时间）</span></div>']
    kpis = [('本月阅读 / 含听书', esc(duration(monthly.get('totalReadTime'))), '接口统计口径'), ('自然日均', avg+'<span class="wr-unit">分钟</span>', '按本月已过去的自然日计算'), ('本月读完', finished_value, '来自整月统计，非当前书架估算')]
    out.append('<div class="wr-kpis">'+''.join(f'<div class="wr-kpi"><div class="wr-label">{label}</div><div class="wr-value wr-live-value">{value}</div><div class="wr-small">{hint}</div></div>' for label, value, hint in kpis)+'</div>')
    out.append(f'<div class="wr-totals"><span>累计阅读 / 含听书<b>{duration(overall.get("totalReadTime"))}</b></span><span>有效阅读<b>{days}</b></span><span>笔记总数 / 含书签<b>{note_total}</b></span></div>')
    out.append(section('阅读足迹', f'{today.year} / 暂无记录的日期不补造数据', heatmap(model, today)))
    out.append(section('最近的阅读节奏', '近 30 天 · 分钟', trend(model, today)))
    reading = sorted([b for b in model['books'] if not b['finished']], key=lambda b: num(b.get('lastRead')), reverse=True)[:6]
    finished = sorted([b for b in model['books'] if b['finished']], key=lambda b: num(b.get('finishTime')), reverse=True)[:6]
    for title, caption, books in [('手边的书', '最近在读 / 仅公开电子书', reading), ('合上的书页', '最近读完 / 仅公开电子书', finished)]:
        content = '<div class="wr-books">'+''.join(book_card(b) for b in books)+'</div>' if books else empty('本次扫描范围内暂无可展示的书籍。')
        out.append(section(title, caption, content))
    if model.get('notes'):
        note = model['notes'][0]
        note_html = f'<div class="wr-panel"><div class="wr-quote-mark" aria-hidden="true">“</div><p class="wr-quote">{esc(note["text"])}</p><div class="wr-note-source">《{esc(note["title"])}》 · {esc(note.get("chapter"))}<div class="wr-small">{date_text(note["date"])}</div></div></div>'
    else:
        note_html = empty('最近笔记书籍中暂无可展示的划线。' if model.get('publishNotes') else '划线正文暂未开启公开展示。')
    out.append('<div class="wr-bottom">'+section('阅读的方向', '已返回分类的时长占比', category_panel(overall))+section('留下的句子', '近期公开书籍中的最新划线', note_html)+'</div>')
    out.append(reviews_panel(model))
    out.append(f'<div class="wr-end"><span>微信读书 · 每日同步</span><span>最近 {model["limit"]} 本公开候选书籍 · 统计值为全账户口径</span></div>')
    return '\n'.join(out)


def replace_region(original, content):
    if original.count(START) != 1 or original.count(END) != 1 or original.index(START) >= original.index(END):
        raise SyncError('页面必须包含且仅包含一对 WXREAD_START / WXREAD_END 标记')
    begin, end = original.index(START)+len(START), original.index(END)
    return original[:begin]+'\n'+content+'\n'+original[end:]


def write_page(path, content):
    """Atomic replacement: failures leave the previous page intact."""
    original = path.read_text(encoding='utf-8')
    updated = replace_region(original, content)
    if original == updated:
        return False
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=path.parent, prefix='.wxread-', suffix='.tmp', delete=False) as temp:
            temp.write(updated)
            temp_name = temp.name
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=PAGE, help='要更新的 Markdown 页面')
    parser.add_argument('--book-limit', type=int, default=24, help='最多扫描的公开候选书籍，1-100，默认24')
    args = parser.parse_args()
    if not 1 <= args.book_limit <= 100:
        parser.error('--book-limit 必须为 1-100')
    key = (os.environ.get('WXREAD_API_KEY') or os.environ.get('WEREAD_API_KEY') or '').strip()
    if not key:
        raise SyncError('缺少 WXREAD_API_KEY，请在 GitHub Actions Secrets 中添加，或本地设置环境变量')
    if '\n' in key or '\r' in key:
        raise SyncError('API Key 含换行，请重新复制')
    # Validate template before making any authenticated requests.
    replace_region(args.output.read_text(encoding='utf-8'), '')
    client = Client(key)
    model = collect(client, datetime.now(TZ), args.book_limit,
                    os.environ.get('WXREAD_PUBLISH_NOTES', '').lower() == 'true',
                    os.environ.get('WXREAD_PUBLISH_REVIEWS', 'true').lower() != 'false')
    content = render(model)
    if key in content:
        raise SyncError('生成内容意外包含 API Key，已拒绝写入')
    books = model['books']
    valid_times = sum(number(b.get('readingSeconds')) is not None for b in books)
    valid_words = sum(num(b.get('wordCount')) > 0 for b in books)
    valid_ratings = sum(0 < num(b.get('newRating')) <= 100 for b in books)
    print(f'单本数据覆盖：时长 {valid_times}/{len(books)}，字数 {valid_words}/{len(books)}，评分 {valid_ratings}/{len(books)}；公开书籍评论 {len(model.get("reviews", []))} 条。')
    changed = write_page(args.output, content)
    print('微信读书页面已更新。' if changed else 'no change')
    if client.warnings:
        print('可选接口暂不可用：'+', '.join(sorted(client.warnings)))


if __name__ == '__main__':
    try:
        main()
    except (SyncError, OSError, ValueError) as exc:
        print(f'同步失败：{exc}', file=sys.stderr)
        sys.exit(1)
