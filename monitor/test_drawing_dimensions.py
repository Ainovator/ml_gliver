import json
import sqlite3
import unittest
from drawing_dimensions import initialize_dimension_reviews, apply_dimension_reviews


class AcceptedDimensionsTests(unittest.TestCase):
    def test_only_accepted_matching_source_and_missing_depth_are_changed(self):
        con = sqlite3.connect(':memory:')
        initialize_dimension_reviews(con)
        con.execute('INSERT INTO drawing_dimension_reviews VALUES (?,?,?,?,?,?,?)',
                    ('a', 'sha', 'label', 1500, 1080, json.dumps({'cad_units': 0}), '2026-12-09'))
        base = dict(id='a', source_sha256='sha', label='label', length_mm=1500, depth_mm=None,
                    depth_source='unknown', conflicts=['original conflict'])
        rows = [dict(base), dict(base, source_sha256='changed'), dict(base, depth_mm=1200), dict(base, id='other')]
        apply_dimension_reviews(con, rows)
        self.assertEqual([r['depth_mm'] for r in rows], [1080, None, 1200, None])
        self.assertEqual(rows[0]['conflicts'], ['original conflict'])
        self.assertEqual(rows[0]['depth_source'], 'pattern_accepted')
        self.assertEqual(rows[0]['depth_evidence']['cad_units'], 0)
        con.close()
