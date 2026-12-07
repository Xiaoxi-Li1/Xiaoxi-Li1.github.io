import copy
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sync_site_metrics import AUTHOR_ID, prepare, sync


class SyncMetricsTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
        self.source = {
            'scholar_id': AUTHOR_ID,
            'updated': '2026-12-07 07:07:30.271017',
            'citedby': 3574,
            'github_stars': 15118,
            'github_stars_k': 'invalid source label',
            'publications': {AUTHOR_ID + ':paper': {'num_citations': 101, 'bib': {'title': 'Not needed in the public feed'}}},
            'unrelated': 'Do not publish this field',
        }
        self.previous = {'source_updated': '2026-10-09 02:48:32.994363', 'citedby': 3030, 'github_stars': 13951}

    def prepare(self):
        return prepare(self.source, self.previous, self.now)

    def test_actual_format_and_public_allowlist(self):
        profile, feed = self.prepare()
        self.assertEqual(profile['citedby'], 3574)
        self.assertEqual(profile['github_stars_k'], '15.1k')
        self.assertEqual(profile['source_updated'], '2026-12-07T07:07:30.271017Z')
        self.assertEqual(set(profile), {'source_url', 'source_updated', 'citedby', 'github_stars', 'github_stars_k'})
        self.assertEqual(set(feed), {'scholar_id', 'updated', 'citedby', 'github_stars', 'publications'})
        self.assertEqual(feed['publications'], {AUTHOR_ID + ':paper': {'num_citations': 101}})

    def test_half_up_rounding(self):
        self.source['github_stars'] = 15150
        self.assertEqual(self.prepare()[0]['github_stars_k'], '15.2k')

    def test_legitimate_nonzero_decrease(self):
        self.source['citedby'] = 3029
        self.assertEqual(self.prepare()[0]['citedby'], 3029)

    def test_invalid_totals_leave_previous_intact(self):
        for key in ['citedby', 'github_stars']:
            for value in [None, '3574', -1, 1.5, True, 0, 9_007_199_254_740_992]:
                with self.subTest(key=key, value=value):
                    source = copy.deepcopy(self.source)
                    source[key] = value
                    with self.assertRaises(ValueError):
                        prepare(source, self.previous, self.now)

    def test_wrong_author(self):
        self.source['scholar_id'] = 'another-author'
        with self.assertRaises(ValueError):
            self.prepare()

    def test_invalid_timestamp(self):
        for date in [None, 'not-a-date', '2026-12-08T07:00:00Z', '2026-10-01T07:00:00Z']:
            with self.subTest(date=date):
                self.source['updated'] = date
                with self.assertRaises(ValueError):
                    self.prepare()

    def test_timezone_normalization(self):
        self.source['updated'] = '2026-12-07T15:07:30.271017+08:00'
        self.assertEqual(self.prepare()[0]['source_updated'], '2026-12-07T07:07:30.271017Z')

    def test_invalid_per_paper_data(self):
        for papers in [None, [], {}, {AUTHOR_ID + ':paper': {'num_citations': -1}}, {'wrong:paper': {'num_citations': 100}}]:
            with self.subTest(papers=papers):
                self.source['publications'] = papers
                with self.assertRaises(ValueError):
                    self.prepare()

    def test_idempotent_and_scoped_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '_data').mkdir()
            profile_path = root / '_data/profile_metrics.json'
            profile_path.write_text(json.dumps(self.previous))
            footer = root / '_pages/about.md'
            footer.parent.mkdir()
            footer.write_text('Keep November unchanged')
            source = root / 'source.json'
            source.write_text(json.dumps(self.source))
            sync(source, root)
            feed = root / 'assets/data/scholar-metrics.json'
            before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in [profile_path, feed]]
            sync(source, root)
            self.assertEqual(before, [(p.read_bytes(), p.stat().st_mtime_ns) for p in [profile_path, feed]])
            self.assertEqual(footer.read_text(), 'Keep November unchanged')
            self.source['github_stars'] = 0
            source.write_text(json.dumps(self.source))
            with self.assertRaises(ValueError):
                sync(source, root)
            self.assertEqual(before, [(p.read_bytes(), p.stat().st_mtime_ns) for p in [profile_path, feed]])


if __name__ == '__main__':
    unittest.main()
