import json
import sqlite3
import unittest

from drawing_comparison import attach_comparison, compare, saved_examples


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(length_mm=1600, depth_mm=1080, seats=2, usage_m=6.4, partial=False, conflicts=[])
        self.example = dict(id='2026|1|1', order_number='1', order_date='2026-01-01', line=1,
                            product='Француз 2-местный', type='Диван прямой', width=1600, depth=1080,
                            seats=2, norm=6.5, specification='S1', fabric_code='F1')

    def test_multiple_specs_remain_distinct_and_delta_sign_is_one_c_minus_drawing(self):
        result = compare(self.row, [self.example, dict(self.example, id='2', specification='S2', norm=6.2)])
        self.assertEqual(result['status'], 'dimensions_match')
        self.assertEqual(result['norms_m'], [6.2, 6.5])
        self.assertEqual(result['delta_m'], [-0.2, 0.1])
        self.assertEqual(len(result['examples']), 2)
        self.assertFalse(result['confirmed_specification_link'])

    def test_missing_depth_is_a_candidate_and_not_imputed(self):
        row = dict(self.row, depth_mm=None)
        result = compare(row, [self.example])
        self.assertEqual(result['status'], 'candidates')
        self.assertEqual(result['delta_m'], [])
        self.assertIsNone(row['depth_mm'])

    def test_known_dimension_and_seat_mismatches_are_not_candidates(self):
        for field, value in [('width', 1080), ('depth', 1600), ('seats', 3)]:
            self.assertEqual(compare(self.row, [dict(self.example, **{field: value})])['examples'], [])

    def test_missing_length_never_matches_whole_catalog(self):
        result = compare(dict(self.row, length_mm=None), [self.example])
        self.assertEqual(result['status'], 'insufficient_dimensions')
        self.assertEqual(result['examples'], [])

    def test_unreliable_or_partial_drawing_does_not_get_delta(self):
        for change in [dict(conflicts=['conflict']), dict(partial=True), dict(usage_m=None),
                       dict(variant='2'), dict(stage='part 1')]:
            result = compare(dict(self.row, **change), [self.example])
            self.assertTrue(result['examples'])
            self.assertFalse(result['delta_m'])

    def test_other_models_and_invalid_norms_do_not_enter_sample(self):
        con = sqlite3.connect(':memory:')
        con.execute('CREATE TABLE checks (payload TEXT)')
        examples = [self.example, dict(self.example, model_version='another predictor'),
                    dict(self.example, product='Другая модель'), dict(self.example, type='Диван угловой'),
                    dict(self.example, norm=None), dict(self.example, norm=-3)]
        for item in examples:
            con.execute('INSERT INTO checks VALUES (?)', (json.dumps(item),))
        self.assertEqual(len(saved_examples(con)), 1)
        output = attach_comparison(con, dict(rows=[self.row]))
        self.assertEqual(output['one_c']['example_count'], 1)
        self.assertFalse(output['one_c']['live_scan_complete'])
        con.close()

    def test_missing_cache_is_not_reported_as_global_absence(self):
        con = sqlite3.connect(':memory:')
        result = attach_comparison(con, dict(rows=[self.row]))
        self.assertEqual(result['rows'][0]['one_c']['status'], 'not_in_sample')
        self.assertEqual(result['one_c']['source'], 'saved_checks')
        con.close()

    def test_defrans_renamed_products_are_included(self):
        con = sqlite3.connect(':memory:')
        con.execute('CREATE TABLE checks (payload TEXT)')
        con.execute('INSERT INTO checks VALUES (?)', (json.dumps(dict(self.example, product='Диван ДеФранс 2-местный - Комфорт')),))
        self.assertEqual(len(saved_examples(con)), 1)
        con.close()


if __name__ == '__main__':
    unittest.main()
