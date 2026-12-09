import csv
import json
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import patch

import domain
import server
import calculator


class CalculatorTests(unittest.TestCase):
    def test_both_models_match_saved_holdout_predictions(self):
        path = Path(__file__).resolve().parents[1] / 'outputs/catboost_training/test_predictions.csv'
        with path.open(encoding='utf-8-sig', newline='') as f:
            for row in csv.DictReader(f):
                result = calculator.calculate({'width': row['Ширина_мм'], 'depth': row['Глубина_мм'],
                                               'height': row['Высота_мм'], 'comfort': row['Уровень'],
                                               'family': row['СемействоТкани']})
                for prediction in result['predictions']:
                    self.assertAlmostEqual(prediction['value'], float(row['Прогноз' + prediction['name'] + '_погм']), places=9)

    def test_invalid_inputs_and_extrapolation(self):
        valid = {'width': 2100, 'depth': 1080, 'height': 850, 'comfort': 'Комфорт',
                 'family': calculator.metadata()['families'][0]}
        for field, value in [('width', 0), ('depth', float('nan')), ('height', float('inf')),
                             ('width', True), ('width', 10001), ('comfort', 'Стандарт'), ('family', 'Oxford')]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                calculator.calculate({**valid, field: value})
        with self.assertRaises(ValueError):
            calculator.calculate([])
        result = calculator.calculate({**valid, 'width': 3500})
        self.assertTrue(any('диапазона' in text for text in result['warnings']))


class DomainTests(unittest.TestCase):
    def test_inference_and_cleaning_match_all_saved_rows(self):
        root = Path(__file__).resolve().parents[1]
        source = json.loads((root / 'data/francuz_three_years/source/response.json').read_text(encoding='utf-8'))
        grouped = defaultdict(list)
        for values in source['rows']:
            r = dict(zip(source['columns'], values))
            key = r['order_date'] + '|' + r['order_number'] + '|' + str(r['product_line'])
            grouped[key].append(r)
        with (root / 'data/francuz_three_years/francuz_clean.csv').open(encoding='utf-8-sig', newline='') as f:
            expected = {r['IDИзделия']: r for r in csv.DictReader(f)}
        accepted = {}
        for key, rows in grouped.items():
            try:
                accepted[key] = domain.normalize(rows)
            except ValueError:
                pass
        self.assertEqual(set(expected), set(accepted))
        for key, result in accepted.items():
            self.assertEqual(result['norm'], float(expected[key]['РасходПоСпецификации_погм']))
            self.assertEqual(result['features']['СемействоТкани'], expected[key]['СемействоТкани'])
        with (root / 'outputs/three_year_training/test_predictions.csv').open(encoding='utf-8-sig', newline='') as f:
            for r in csv.DictReader(f):
                self.assertAlmostEqual(accepted[r['IDИзделия']]['prediction'], float(r['Прогноз_погм']), places=10)

    def test_prices_use_latest_purchase_and_correct_vat(self):
        r = {'purchase_date': '2026-11-30', 'unit': 'п/м', 'currency': 'руб.', 'quantity': 10,
             'amount': 12000, 'vat': 2000, 'includes_vat': True, 'document_number': '001'}
        p = domain.purchase_price([r, {**r, 'purchase_date': '2020-01-01', 'amount': 100000}])
        self.assertEqual(p['net'], 1000)
        self.assertEqual(p['gross'], 1200)
        self.assertEqual(domain.purchase_price([{**r, 'amount': 10000, 'includes_vat': False}])['gross'], 1200)
        self.assertIsNone(domain.purchase_price([{**r, 'currency': 'USD'}]))
        self.assertIsNone(domain.purchase_price([{**r, 'unit': 'рулон'}]))
        self.assertIsNone(domain.purchase_price([]))

    def test_nonfinite_prediction_rejected(self):
        with self.assertRaises(ValueError):
            domain.predict({'Ширина_мм': float('nan')})


class PersistenceTests(unittest.TestCase):
    def test_reimports_do_not_inflate_counts_and_revisions_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(server, 'DB', Path(tmp) / 'checks.db'):
                server.initialize()
                self.assertEqual(len(server.state()['rows']), 472)
                server.initialize()
                self.assertEqual(len(server.state()['rows']), 472)
                with server.connection() as con:
                    item = json.loads(con.execute('SELECT payload FROM checks LIMIT 1').fetchone()['payload'])
                self.assertEqual(server.upsert(item), 'unchanged')
                item['norm'] += .1
                self.assertEqual(server.upsert(item), 'updated')
                self.assertEqual(server.upsert(item), 'unchanged')
                with server.connection() as con:
                    self.assertEqual(con.execute('SELECT COUNT(*) FROM revisions WHERE id=?', (item['id'],)).fetchone()[0], 2)
                self.assertEqual(len(server.state()['rows']), 472)
                self.assertEqual(sum(r['price'] is not None for r in server.state()['rows']), 0)


if __name__ == '__main__':
    unittest.main()
