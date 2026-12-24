"""Offline contract and publication tests. All account data below is synthetic."""
import copy
from datetime import date, datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import fetch_wxread as wr

NOW = datetime(2027, 1, 5, 4, 17, tzinfo=wr.TZ)


def ts(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=wr.TZ).timestamp())


class FakeClient:
    def __init__(self):
        self.warnings = set()
        self.calls = []
        self.shelf = {'books': [
            {'bookId': 'private', 'title': 'PRIVATE_BOOK_MUST_NOT_APPEAR', 'secret': 1, 'readUpdateTime': ts('2027-01-05')},
            {'bookId': 'unknown', 'title': 'UNKNOWN_PRIVACY', 'readUpdateTime': ts('2027-01-05')},
            {'bookId': 'a', 'title': '<script>alert(1)</script>', 'author': 'A & B', 'secret': 0, 'readUpdateTime': ts('2027-01-04')},
            {'bookId': 'b', 'title': 'Finished', 'secret': '0', 'readUpdateTime': ts('2027-01-03'), 'finishReading': 1},
            {'bookId': 'c', 'title': '100 without finish date', 'secret': 0, 'readUpdateTime': ts('2027-01-02')},
        ], 'albums': [], 'mp': {}}
        self.monthly = {'totalReadTime': 3600, 'dayAverageReadTime': 720, 'readTimes': {str(ts('2027-01-04')): 3600},
                        'readStat': [{'stat': '读完', 'counts': '12本'}]}
        self.overall = {'totalReadTime': 360000, 'readDays': 80,
                        'preferCategory': [{'categoryTitle': '技术', 'readingTime': 7200, 'readingCount': 2, 'val': 100},
                                           {'categoryTitle': '文学', 'readingTime': 3600, 'readingCount': 1, 'val': 90}]}
        self.annual = {'totalReadTime': 3600, 'readTimes': {str(ts('2027-01-01')): 3600}}
        self.progress = {'a': {'progress': 1, 'recordReadingTime': 60, 'isStartReading': 1},
                         'b': {'progress': 100, 'finishTime': ts('2027-01-03'), 'recordReadingTime': 7200},
                         'c': {'progress': 100, 'recordReadingTime': 1800}}

    def call(self, api, **params):
        self.calls.append((api, params))
        if api == '/shelf/sync':
            return copy.deepcopy(self.shelf)
        if api == '/readdata/detail':
            if params.get('baseTime'):
                return {'readTimes': {str(ts('2026-12-31')): 1800}}
            return copy.deepcopy({'monthly': self.monthly, 'overall': self.overall, 'annually': self.annual}[params['mode']])
        if api == '/user/notebooks':
            return {'totalNoteCount': 123, 'books': [
                {'bookId': 'private', 'sort': ts('2027-01-05')},
                {'bookId': 'a', 'sort': ts('2027-01-04')}]}
        if api == '/book/getprogress':
            return {'book': copy.deepcopy(self.progress[params['bookId']])}
        if api == '/book/info':
            return {'wordCount': 123456, 'newRating': 86.2, 'cover': 'javascript:alert(1)', 'readerLink': 'https://weread.qq.com/test?a=1&b=2'}
        if api == '/review/list/mine':
            return {'reviews': [], 'hasMore': 0}
        if api == '/book/bookmarklist':
            return {'updated': [{'markText': '<img src=x onerror=alert(1)>', 'createTime': ts('2027-01-04'), 'chapterUid': 1}],
                    'chapters': [{'chapterUid': 1, 'title': '<Chapter>'}]}
        raise AssertionError((api, params))

    def optional(self, api, **params):
        return self.call(api, **params)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.model = wr.collect(self.client, NOW, 24)

    def test_private_and_unknown_books_never_queried_or_rendered(self):
        ids = [p['bookId'] for api, p in self.client.calls if 'bookId' in p]
        self.assertNotIn('private', ids)
        self.assertNotIn('unknown', ids)
        rendered = wr.render(self.model)
        self.assertNotIn('PRIVATE_BOOK', rendered)
        self.assertNotIn('UNKNOWN_PRIVACY', rendered)

    def test_progress_one_is_one_percent_and_completed_needs_date(self):
        self.assertEqual([b['bookId'] for b in self.model['books'] if b['finished']], ['b'])
        self.assertIn('--progress:1%', wr.book_card(self.model['books'][0]))

    def test_full_month_finished_stat_not_sample_count(self):
        self.assertIn('12本', wr.render(self.model))
        self.model['monthly']['readStat'] = []
        self.assertIn('wr-live-value">—', wr.render(self.model))

    def test_cross_year_previous_month_request(self):
        previous = [p for api, p in self.client.calls if p.get('baseTime')]
        self.assertEqual(wr.day(previous[0]['baseTime']), date(2026, 12, 7))
        self.assertEqual(self.model['daily']['2026-12-31'], 1800)
        self.assertIn('2026-12-31', self.model['covered'])

    def test_annual_monthly_buckets_never_used_as_daily(self):
        self.assertNotIn('2027-01-01', self.model['daily'])
        self.assertEqual(self.model['daily']['2027-01-04'], 3600)

    def test_html_escape_rating_and_no_guessed_start_date(self):
        result = wr.render(self.model)
        self.assertNotIn('<script>', result)
        self.assertIn('&lt;script&gt;', result)
        self.assertIn('A &amp; B', result)
        self.assertIn('8.6 / 10', result)
        self.assertNotIn('开始阅读', result)
        self.assertNotIn('javascript:', result)
        self.assertIn('a=1&amp;b=2', result)

    def test_notes_off_by_default(self):
        self.assertFalse(any(api == '/book/bookmarklist' for api, _ in self.client.calls))
        self.assertIn('划线正文暂未开启公开展示', wr.render(self.model))

    def test_opt_in_notes_only_from_public_books_and_escaped(self):
        model = wr.collect(self.client, NOW, 24, True)
        queried = [p['bookId'] for api, p in self.client.calls if api == '/book/bookmarklist']
        self.assertEqual(queried, ['a'])
        result = wr.render(model)
        self.assertIn('&lt;img src=x', result)
        self.assertNotIn('<img src=x', result)
        self.assertIn('&lt;Chapter&gt;', result)

    def test_categories_use_reading_time_not_relative_weight(self):
        result = wr.category_panel(self.model['overall'])
        self.assertIn('--amount:66.67%', result)
        self.assertIn('--amount:33.33%', result)
        self.assertNotIn('--amount:100', result)

    def test_leap_year_and_unknown_dates(self):
        self.model['daily'] = {'2028-02-29': 60}
        self.model['covered'] = ['2028-02-29']
        result = wr.heatmap(self.model, date(2028, 3, 1))
        self.assertEqual(result.count('<rect'), 366)
        self.assertIn('2028-02-29 · 1 分钟', result)
        self.assertIn('2028-01-01 · 暂无数据', result)
        self.assertIn('2028-12-31 · 尚未到来', result)

    def test_trend_has_exactly_thirty_bars(self):
        self.model['covered'].remove('2026-12-07')
        result = wr.trend(self.model, NOW.date())
        self.assertEqual(result.count('<rect'), 30)
        self.assertIn('暂无数据', result)

    def test_optional_missing_chart_shows_empty_state(self):
        self.model['daily'] = {}
        self.model['covered'] = []
        self.assertIn('暂无逐日阅读数据', wr.heatmap(self.model, NOW.date()))
        self.assertIn('暂无近 30 天', wr.trend(self.model, NOW.date()))

    def test_missing_and_zero_distinguished(self):
        self.assertEqual(wr.duration(None), '暂无数据')
        self.assertEqual(wr.duration(0), '0 分钟')
        self.assertEqual(wr.duration(60), '1 分钟')
        self.assertEqual(wr.duration(3600), '1 小时 0 分')
        self.assertIsNone(wr.number(float('nan')))
        self.assertIsNone(wr.number(float('inf')))

    def test_malformed_or_unavailable_daily_records_are_not_zeroes(self):
        for source in [{"invalid-date": 60}, {str(ts('2027-01-01')): -1}, {}]:
            values, coverage = wr.daily_buckets({'readTimes': source, 'totalReadTime': 3600}, 'readTimes', date(2027, 1, 1), date(2027, 1, 5))
            self.assertEqual(values, {})
            self.assertEqual(coverage, set())
        _, coverage = wr.daily_buckets({'readTimes': {}, 'totalReadTime': 0}, 'readTimes', date(2027, 1, 1), date(2027, 1, 5))
        self.assertEqual(len(coverage), 5)

    def test_safe_urls(self):
        for bad in ['http://example.com', 'javascript:alert(1)', '//example.com', 'https://x/\nx', 'https://user:password@x', 'https://[invalid', None]:
            self.assertEqual(wr.safe_url(bad), '')
        self.assertEqual(wr.safe_url('https://example.com/a'), 'https://example.com/a')

    def test_broken_critical_response_rejected(self):
        self.client.shelf = {}
        with self.assertRaises(wr.SyncError):
            wr.collect(self.client, NOW, 24)
        self.client = FakeClient()
        self.client.monthly = {}
        with self.assertRaises(wr.SyncError):
            wr.collect(self.client, NOW, 24)

    def test_atomic_replace_and_idempotence(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'page.md'
            original = 'HEADER\n'+wr.START+'\nold\n'+wr.END+'\nFOOTER'
            path.write_text(original, encoding='utf-8')
            with patch.object(wr.os, 'replace', side_effect=OSError('failure')):
                with self.assertRaises(OSError):
                    wr.write_page(path, 'new')
            self.assertEqual(path.read_text(encoding='utf-8'), original)
            self.assertEqual(list(Path(temp).iterdir()), [path])
            self.assertTrue(wr.write_page(path, 'new'))
            self.assertFalse(wr.write_page(path, 'new'))
            self.assertEqual(path.read_text(encoding='utf-8'), 'HEADER\n'+wr.START+'\nnew\n'+wr.END+'\nFOOTER')

    def test_missing_duplicate_reversed_markers(self):
        for original in ['', wr.END+wr.START, wr.START+wr.START+wr.END, wr.START+wr.END+wr.END]:
            with self.assertRaises(wr.SyncError):
                wr.replace_region(original, 'new')

    def test_repository_template_migrated_status_inside_markers(self):
        original = wr.PAGE.read_text(encoding='utf-8-sig')
        result = wr.replace_region(original, wr.render(self.model))
        self.assertNotIn('设计预览', result)
        self.assertNotIn('演示封面', result)
        self.assertNotIn('等待首次同步', result)
        self.assertIn('<style>', result)
        self.assertIn('已同步', result)
        self.assertIn('# 微信读书', result)

    def test_no_key_fails_without_network_and_preserves_page(self):
        before = wr.PAGE.read_bytes()
        with patch.dict(os.environ, {}, clear=True), patch.object(wr, 'urlopen') as network, patch.object(wr.sys, 'argv', ['fetch_wxread.py']):
            with self.assertRaises(wr.SyncError):
                wr.main()
            network.assert_not_called()
        self.assertEqual(wr.PAGE.read_bytes(), before)

    def test_end_to_end_main_writes_only_requested_output(self):
        before = wr.PAGE.read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            page = Path(temp) / 'preview.md'
            page.write_bytes(before)
            with patch.dict(os.environ, {'WXREAD_API_KEY': 'offline-test-key'}, clear=True), patch.object(wr, 'Client', return_value=FakeClient()), patch.object(wr.sys, 'argv', ['fetch_wxread.py', '--output', str(page)]):
                with patch('sys.stdout', new=io.StringIO()) as output:
                    wr.main()
                self.assertIn('已更新', output.getvalue())
            self.assertIn('已同步', page.read_text(encoding='utf-8'))
            self.assertNotIn('offline-test-key', page.read_text(encoding='utf-8'))
        self.assertEqual(wr.PAGE.read_bytes(), before)


class ReviewAndTimeTests(unittest.TestCase):
    def test_overall_rank_overrides_misleading_progress_zero(self):
        c = FakeClient()
        c.progress['a']['recordReadingTime'] = 0
        c.overall['readLongest'] = [{'book': {'bookId': 'a'}, 'readTime': 36000}]
        model = wr.collect(c, NOW, 24)
        a = next(b for b in model['books'] if b['bookId'] == 'a')
        self.assertEqual(a['readingSeconds'], 36000)
        self.assertEqual(a['readingTimeLabel'], '累计阅读')
        self.assertIn('10 小时 0 分', wr.book_card(a))
        self.assertNotIn('<dt>阅读时长</dt><dd>0 分钟', wr.book_card(a))

    def test_time_scope_is_preserved_not_added_or_renamed_as_total(self):
        rank = {'readLongest': [{'book': {'bookId': 'a'}, 'readTime': 1800}]}
        self.assertEqual(wr.book_reading_time('a', {}, rank, rank, {'recordReadingTime': 0}), (1800, '本年阅读'))
        self.assertEqual(wr.book_reading_time('a', {}, {}, rank, {}), (1800, '本月阅读'))
        self.assertEqual(wr.book_reading_time('a', {}, {}, {}, {'recordReadingTime': 60}), (60, '进度记录时长'))
        self.assertEqual(wr.book_reading_time('a', {}, {}, {}, {'recordReadingTime': 0}), (None, '阅读时长'))
        # An album with the same numeric identifier is a different entity.
        self.assertEqual(wr.book_reading_time('a', {'readLongest': [{'albumInfo': {'albumId': 'a'}, 'readTime': 100}]}, {}, {}, {}), (None, '阅读时长'))

    def test_missing_time_does_not_show_false_zero(self):
        c = FakeClient()
        c.progress['a']['recordReadingTime'] = 0
        book = next(b for b in wr.collect(c, NOW, 24)['books'] if b['bookId'] == 'a')
        self.assertIn('<dt>阅读时长</dt><dd>暂无数据', wr.book_card(book))

    def test_nested_book_metadata(self):
        for field in ['bookInfo', 'book']:
            self.assertEqual(wr.book_info({field: {'wordCount': 123, 'newRating': 80}})['wordCount'], 123)
        self.assertEqual(wr.book_info({'wordCount': 123})['wordCount'], 123)

    def test_metadata_uses_real_fields_and_does_not_erase_valid_values(self):
        base = {'bookId': 'a', 'wordCount': 500, 'newRating': 75}
        overall = {'readLongest': [{'book': {'bookId': 'a', 'wordCount': 123456, 'newRating': 86.2}}]}
        merged = wr.book_metadata(base, {'wordCount': None, 'newRating': 0}, overall)
        self.assertEqual(merged['wordCount'], 123456)
        self.assertEqual(merged['newRating'], 86.2)
        merged = wr.book_metadata(base, {'wordCount': 200000, 'newRating': 90}, overall)
        self.assertEqual(merged['wordCount'], 200000)
        self.assertEqual(merged['newRating'], 90)
        nested = wr.book_info({'wordCount': 123, 'bookInfo': {}, 'book': {'newRating': 80}})
        self.assertEqual(nested['wordCount'], 123)
        self.assertEqual(nested['newRating'], 80)

    def test_notebook_pagination_and_cursor_contract(self):
        class Pages(FakeClient):
            def call(self, api, **params):
                if api == '/user/notebooks':
                    self.calls.append((api, params))
                    return {'books': [{'bookId': 'b', 'reviewCount': 1, 'sort': 90}], 'hasMore': 0}
                return super().call(api, **params)
        c = Pages()
        first = {'books': [{'bookId': 'a', 'sort': 100}], 'hasMore': 1}
        result = wr.all_notebooks(c, first)
        self.assertEqual([n['bookId'] for n in result], ['a', 'b'])
        self.assertEqual(c.calls, [('/user/notebooks', {'count': 100, 'lastSort': 100})])

    def test_review_pagination_dedup_full_text_privacy_and_book_limit_independence(self):
        long_text = '全文第一行\n第二行 <script> & 尾部' + '很长的评论' * 100
        class Pages(FakeClient):
            def call(self, api, **params):
                if api == '/review/list/mine':
                    self.calls.append((api, params))
                    if params['bookid'] == 'b':
                        return {'reviews': [{'review': {'reviewId': 'r3', 'content': '不在首页候选中的书评', 'createTime': ts('2027-01-03')}}], 'hasMore': 0}
                    r1 = {'review': {'reviewId': 'r1', 'content': long_text, 'abstract': '<原文>', 'createTime': ts('2027-01-01')}}
                    if params['synckey'] == 0:
                        return {'reviews': [r1], 'hasMore': 1, 'synckey': 99}
                    return {'reviews': [r1, {'review': {'review': {'reviewId': 'r2', 'content': '第二页个人想法', 'createTime': ts('2027-01-02')}}}], 'hasMore': 0}
                if api == '/user/notebooks':
                    self.calls.append((api, params))
                    return {'books': [{'bookId': 'a', 'reviewCount': 2}, {'bookId': 'b', 'reviewCount': 1}, {'bookId': 'private', 'reviewCount': 5}], 'hasMore': 0}
                return super().call(api, **params)
        c = Pages()
        model = wr.collect(c, NOW, 1, publish_reviews=True)
        self.assertEqual(len(model['books']), 1)
        self.assertEqual(len(model['reviews']), 3)
        self.assertEqual({r['bookId'] for r in model['reviews']}, {'a', 'b'})
        calls = [p for api, p in c.calls if api == '/review/list/mine']
        self.assertEqual(calls[1], {'bookid': 'a', 'count': 100, 'synckey': 99})
        self.assertNotIn('private', [p['bookid'] for p in calls])
        panel = wr.reviews_panel(model)
        self.assertIn('3 条', panel)
        self.assertIn(wr.esc(long_text), panel)
        self.assertNotIn('<script>', panel)
        self.assertIn('&lt;原文&gt;', panel)
        self.assertIn('第二页个人想法', panel)
        self.assertIn('不在首页候选中的书评', panel)

    def test_pagination_repetition_or_malformed_payload_fails_not_truncates(self):
        class Broken(FakeClient):
            def call(self, api, **params):
                return {'reviews': [{'review': {'reviewId': 'x', 'content': 'test'}}], 'hasMore': 1, 'synckey': 0}
        public = [{'bookId': 'a', 'title': 'A'}]
        with self.assertRaises(wr.SyncError):
            wr.all_reviews(Broken(), public, [{'bookId': 'a'}])
        with self.assertRaises(wr.SyncError):
            wr.all_notebooks(Broken(), {'books': [{'bookId': 'a'}], 'hasMore': 1})
        with self.assertRaises(wr.SyncError):
            wr.all_notebooks(Broken(), {})

    def test_review_failure_does_not_publish_partial_new_page(self):
        class Broken(FakeClient):
            def call(self, api, **params):
                if api == '/review/list/mine':
                    raise wr.SyncError('offline error')
                return super().call(api, **params)
        before = wr.PAGE.read_bytes()
        with patch.dict(os.environ, {'WXREAD_API_KEY': 'offline-test-key', 'WXREAD_PUBLISH_REVIEWS': 'true'}, clear=True), patch.object(wr, 'Client', return_value=Broken()), patch.object(wr.sys, 'argv', ['fetch_wxread.py']):
            with self.assertRaises(wr.SyncError):
                wr.main()
        self.assertEqual(wr.PAGE.read_bytes(), before)

    def test_reviews_disabled_by_default(self):
        c = FakeClient()
        model = wr.collect(c, NOW, 24)
        self.assertFalse(any(api == '/review/list/mine' for api, _ in c.calls))
        self.assertEqual('', wr.reviews_panel(model))

    def test_promotional_header_is_removed(self):
        page = wr.PAGE.read_text(encoding='utf-8')
        self.assertNotIn('<div class="wr-hero">', page)
        self.assertNotIn('在字里行间，慢慢走。', page)
        self.assertIn('<!-- WXREAD_START -->', page)


class TransportTests(unittest.TestCase):
    def test_flat_body_version_and_no_key_in_body(self):
        response = io.BytesIO(json.dumps({'books': []}).encode())
        with patch.object(wr, 'urlopen', return_value=response) as network:
            result = wr.Client('offline-secret').call('/shelf/sync')
        request = network.call_args.args[0]
        self.assertEqual(json.loads(request.data), {'api_name': '/shelf/sync', 'skill_version': '1.0.6'})
        self.assertEqual(request.get_header('Authorization'), 'Bearer offline-secret')
        self.assertNotIn(b'offline-secret', request.data)
        self.assertEqual(result, {'books': []})

    def test_auth_failure_is_fatal_even_for_optional_calls(self):
        error = HTTPError(wr.GATEWAY, 401, 'unauthorized', {}, None)
        with patch.object(wr, 'urlopen', side_effect=error) as network:
            with self.assertRaises(wr.AuthError):
                wr.Client('key').optional('/book/info', bookId='a')
        self.assertEqual(network.call_count, 1)

    def test_transient_errors_retry_three_times_without_body_leaks(self):
        with patch.object(wr, 'urlopen', side_effect=URLError('offline-secret')), patch.object(wr.time, 'sleep') as sleep:
            with self.assertRaises(wr.SyncError) as error:
                wr.Client('offline-secret').call('/shelf/sync')
            self.assertNotIn('offline-secret', str(error.exception))
            self.assertEqual(sleep.call_count, 2)

    def test_optional_failure_degrades_and_business_error_is_not_success(self):
        response = io.BytesIO(b'{"errcode": -1, "errmsg": "offline-secret"}')
        client = wr.Client('offline-secret')
        with patch.object(wr, 'urlopen', return_value=response):
            self.assertEqual(client.optional('/book/info', bookId='a'), {})
        self.assertEqual(client.warnings, {'/book/info'})

    def test_data_envelope_and_upgrade_notice_do_not_break_result(self):
        response = io.BytesIO(b'{"errcode":0,"upgrade_info":{},"data":{"books":[]}}')
        with patch.object(wr, 'urlopen', return_value=response):
            self.assertEqual(wr.Client('key').call('/shelf/sync'), {'books': []})


if __name__ == '__main__':
    unittest.main()

