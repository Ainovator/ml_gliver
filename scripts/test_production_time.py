"""Check units, missing values, batch allocation and snapshot reconciliation."""
import copy
import json
from pathlib import Path
import unittest
from build_production_time import build, dimension, time_value, comfort_group


class ProductionTimeTests(unittest.TestCase):
    def test_comfort_group_keeps_unknown_and_conflicting_values_separate(self):
        self.assertEqual(comfort_group('Комфорт (Лебяжий пух)'), 'Комфорт')
        self.assertEqual(comfort_group('Кресло ДеФранс - Премиум'), 'Премиум')
        self.assertEqual(comfort_group('Подиум ДеФранс'), 'Не указана')
        self.assertEqual(comfort_group('Комфорт / Премиум'), 'Неоднозначная')

    def test_year_snapshot_french_scope_reconciles(self):
        path=Path(__file__).resolve().parents[1]/'data/production_time/2025-12_2026-11/source/export.json'
        if not path.exists():self.skipTest('Private year snapshot is not in Git')
        source=json.loads(path.read_text(encoding='utf-8'))
        result=build(source,french_only=True)
        self.assertTrue(all(r['family']=='Француз' and r['comfort_group']!='Стандарт' for r in result['rows']))
        self.assertAlmostEqual(result['summary']['quantity']+result['excluded_summary']['quantity'],source['control']['quantity'])
        self.assertEqual(sum(len(r['documents']) for r in result['rows']+result['excluded']),source['control']['rows'])

    def test_dimension_units_and_ambiguous_values(self):
        self.assertEqual(dimension('160 см'), 1600)
        self.assertEqual(dimension('1,08 м'), 1080)
        self.assertEqual(dimension('900'), 900)
        self.assertIsNone(dimension('350/400 мм'))
        self.assertIsNone(dimension(''))
        self.assertIsNone(dimension('0'))

    def work(self, minutes, quantity=2, **updates):
        return dict(record_code='record', quantity=quantity, duration=minutes,
                    done=True, entered=True, processed=True, pending=False, **updates)

    def test_repeated_work_lines_sum_once_and_quantity_is_not_multiplied(self):
        result = time_value([self.work(30), self.work(50)], 2, 2)
        self.assertEqual(result['total_minutes'], 80)
        self.assertEqual(result['per_unit_minutes'], 40)

    def test_missing_zero_and_unconfirmed_are_distinct(self):
        self.assertIsNone(time_value([], 1, 1)['total_minutes'])
        self.assertEqual(time_value([self.work(0, 1)], 1, 1)['total_minutes'], 0)
        work = self.work(20, 1)
        work['processed'] = False
        self.assertIsNone(time_value([work], 1, 1)['total_minutes'])

    def test_partial_batches_and_quantity_conflicts_not_allocated(self):
        self.assertIsNone(time_value([self.work(60, 2)], 1, 2)['per_unit_minutes'])
        self.assertIsNone(time_value([self.work(60, 2)], 3, 3)['per_unit_minutes'])
        # Zero is an unfilled work quantity; documented actual output is the basis.
        self.assertEqual(time_value([self.work(60, 0)], 2, 2)['per_unit_minutes'], 30)

    def test_snapshot_reconciles_with_source(self):
        path = Path(__file__).resolve().parents[1] / 'data/production_time/2026-11/source/export.json'
        if not path.exists():
            self.skipTest('Private source snapshot is not in Git')
        source = json.loads(path.read_text(encoding='utf-8'))
        result = build(source)
        self.assertEqual(result['summary']['quantity'] + result['excluded_summary']['quantity'], source['control']['quantity'])
        self.assertEqual(sum(len(r['documents']) for r in result['rows'] + result['excluded']), source['control']['rows'])
        for row in result['rows']:
            self.assertNotRegex(row['comfort'].lower(), r'\bстандарт\b')
            if 'дефранс' in row['product'].lower() or 'француз' in row['product'].lower():
                self.assertEqual(row['family'], 'Француз')
        for row in result['excluded']:
            self.assertRegex(row['comfort'].lower(), r'\bстандарт\b')
        self.assertEqual(len({r['id'] for r in result['rows']}), len(result['rows']))
        for kind in ('cut', 'glue'):
            selected = [r for r in result['rows'] if r[kind]['total_minutes'] is not None]
            self.assertEqual(sum(r[kind]['total_minutes'] for r in selected), result['summary'][kind]['total_minutes'])
            for row in selected:
                self.assertAlmostEqual(row[kind]['per_unit_minutes'] * row['quantity'], row[kind]['total_minutes'])
        duplicate = copy.deepcopy(source)
        duplicate['work'].append(duplicate['work'][0])
        with self.assertRaises(ValueError):
            build(duplicate)


if __name__ == '__main__':
    unittest.main()
