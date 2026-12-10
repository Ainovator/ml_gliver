import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
import tempfile
from verified_drawings import classify_form, product_dimensions, reviewed_forms, catalog


class VerifiedDrawingTests(unittest.TestCase):
    def test_bottom_dimensions_are_not_product_dimensions(self):
        self.assertIsNone(product_dimensions('Француз П-образный 200. Дно 195 х 101'))
        self.assertEqual(product_dimensions('Француз 240 х 100. Дно 235 х 93'), (2400,1000))
        self.assertIsNone(product_dimensions('Француз. Каркас 1080 х 1080'))
        self.assertIsNone(product_dimensions('Француз 90. Полотно 270 х 140'))

    def test_size_spacing_does_not_change_dimensions(self):
        for value in ('170 х130','170 х 130','170×130'):
            self.assertEqual(product_dimensions('Француз угловой '+value), (1700,1300))
        self.assertIsNone(product_dimensions('Француз 1700 х 130'))

    def test_explicit_ottoman_overrides_straight_folder(self):
        base=dict(construction_type='прямой',source_path='/Одноместные/',evidence_type='drawing_text')
        for label in ('Француз Оттоманка 90 х 180','Француз одноместный отт. 100 х 160'):
            self.assertEqual(classify_form(dict(base,label=label))['code'], 'ottoman')
        self.assertEqual(classify_form(dict(base,label='Француз 90 х 180'))['code'], 'elongated_unknown')
        self.assertEqual(classify_form(dict(base,label='Француз 90 х 200'))['code'], 'elongated_unknown')
        ordinary=classify_form(dict(base,label='Француз 90 х 108'))
        self.assertEqual(ordinary['code'], 'straight')
        self.assertIn('не подтверждена', ordinary['label'])

    def test_changed_source_does_not_receive_old_form_review(self):
        con=sqlite3.connect(':memory:')
        con.execute('CREATE TABLE drawing_form_reviews(record_id,source_sha256,evidence_json)')
        con.execute('INSERT INTO drawing_form_reviews VALUES (?,?,?)', ('x','sha',json.dumps(dict(label='one',form=dict(code='ottoman')))))
        rows=[dict(id='x',source_sha256='changed',label='one'),dict(id='x',source_sha256='sha',label='changed')]
        reviewed_forms(con,rows)
        self.assertTrue(all('reviewed_form' not in row for row in rows))

    def test_model_metrics_are_hidden_if_dataset_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            data=Path(folder)/'data.json';model=Path(folder)/'model.json'
            data.write_text(json.dumps(dict(dataset_hash='new',rows=[])),encoding='utf-8')
            model.write_text(json.dumps(dict(dataset_hash='old')),encoding='utf-8')
            with patch('verified_drawings.DATA',data),patch('verified_drawings.MODEL_REPORT',model):
                self.assertIsNone(catalog()['model'])

    def test_study_and_audit_must_both_match_current_dataset(self):
        with tempfile.TemporaryDirectory() as folder:
            data=Path(folder)/'data.json';model=Path(folder)/'absent.json'
            report=Path(folder)/'report.json';audit=Path(folder)/'audit.json'
            data.write_text(json.dumps(dict(dataset_hash='current',rows=[])),encoding='utf-8')
            report.write_text(json.dumps(dict(source_dataset_hash='current')),encoding='utf-8')
            audit.write_text(json.dumps(dict(source_dataset_hash='stale')),encoding='utf-8')
            with patch('verified_drawings.DATA',data),patch('verified_drawings.MODEL_REPORT',model),patch('verified_drawings.STUDY_REPORT',report),patch('verified_drawings.STUDY_AUDIT',audit):
                self.assertIsNone(catalog()['study'])
                audit.write_text(json.dumps(dict(source_dataset_hash='current')),encoding='utf-8')
                self.assertIsNotNone(catalog()['study'])
