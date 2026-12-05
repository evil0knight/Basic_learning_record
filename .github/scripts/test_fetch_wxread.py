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

