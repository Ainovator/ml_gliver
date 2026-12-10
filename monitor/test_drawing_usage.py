import copy
import json
import sqlite3
import unittest

from drawing_usage import initialize_usage_reviews, apply_usage_reviews, fingerprint


class UsageReviewTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(':memory:')
        initialize_usage_reviews(self.con)
        self.row = dict(id='one', source_sha256='sha', label='sofa', length_mm=1600,
                        evidence=[{'handle': '10', 'raw_text': 'Полотно 270 × 140'}],
                        declared_usage_m=None, panel_total_m=None, panel_count=3,
                        usage_m=None, partial=True, conflicts=['original dimension conflict'])

    def tearDown(self):
        self.con.close()

    def store(self, status='panel_sum', value=7.02, conflicts=None):
        self.con.execute('INSERT OR REPLACE INTO drawing_usage_reviews VALUES (?,?,?,?,?)',
            ('one', 'sha', fingerprint(self.row), json.dumps(dict(status=status, allocation_m=value,
                                                                conflicts=conflicts or [])), 'date'))

    def test_fill_preserves_original_evidence_and_conflicts(self):
        self.store()
        before = copy.deepcopy(self.row)
        apply_usage_reviews(self.con, [self.row])
        self.assertEqual(self.row['usage_m'], 7.02)
        self.assertEqual(self.row['evidence'], before['evidence'])
        self.assertIsNone(self.row['panel_total_m'])
        self.assertEqual(self.row['conflicts'], before['conflicts'])
        self.assertFalse(self.row['plot_eligible'])

    def test_rejects_stale_source_or_annotations(self):
        self.store()
        source = dict(self.row, source_sha256='changed')
        annotation = dict(self.row, evidence=[{'raw_text': 'changed'}])
        apply_usage_reviews(self.con, [source, annotation])
        self.assertIsNone(source['usage_m'])
        self.assertIsNone(annotation['usage_m'])

    def test_fragments_geometry_and_conflicts_cannot_be_full_usage(self):
        for status in ('fragment', 'geometry_only', 'alternatives', 'geometry_conflict'):
            with self.subTest(status=status):
                self.store(status=status, value=5)
                row = copy.deepcopy(self.row)
                apply_usage_reviews(self.con, [row])
                self.assertIsNone(row['usage_m'])
                self.assertTrue(row['partial'])
        self.store(conflicts=['too short'])
        apply_usage_reviews(self.con, [self.row])
        self.assertIsNone(self.row['usage_m'])

    def test_idempotent_on_fresh_catalog_rows(self):
        self.store()
        first, second = copy.deepcopy(self.row), copy.deepcopy(self.row)
        apply_usage_reviews(self.con, [first])
        apply_usage_reviews(self.con, [second])
        self.assertEqual(first, second)
