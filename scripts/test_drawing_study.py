"""Integrity checks on real study artifacts; no new model fitting required."""
import json
from pathlib import Path
import unittest
import joblib
import numpy as np
from train_drawing_study import assert_disjoint, candidates

ROOT=Path(__file__).resolve().parents[1]


class DrawingStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (ROOT/'outputs/drawing_study/report.json').exists():
            raise unittest.SkipTest('Run the local drawing study first; private artifacts are not in Git')
        cls.data=json.loads((ROOT/'data/yandex_drawings/verified/dataset.json').read_text(encoding='utf-8'))
        cls.report=json.loads((ROOT/'outputs/drawing_study/report.json').read_text(encoding='utf-8'))
        cls.audit=json.loads((ROOT/'outputs/drawing_study/audit.json').read_text(encoding='utf-8'))
        cls.rows={r['id']:r for r in cls.data['rows']}

    def test_artifacts_match_current_data_and_models_exist(self):
        self.assertEqual(self.data['dataset_hash'],self.report['source_dataset_hash'])
        self.assertEqual(self.data['dataset_hash'],self.audit['source_dataset_hash'])
        for c in self.report['cohorts']:
            self.assertEqual(set(c['scores']),set(candidates()))
            for name in c['scores']:
                self.assertTrue((ROOT/'outputs/drawing_study'/c['key']/f'{name}.joblib').exists())

    def test_all_validation_rows_unseen_and_once_per_method(self):
        for c in self.report['cohorts']:
            rows=[self.rows[i] for i in c['ids']]; index={r['id']:i for i,r in enumerate(rows)}
            seen=[]
            for fold in c['fold_manifest']:
                self.assertFalse(set(fold['train_ids'])&set(fold['validation_ids']))
                self.assertEqual(set(fold['train_ids'])|set(fold['validation_ids']),set(c['ids']))
                assert_disjoint(rows,[index[i] for i in fold['train_ids']],[index[i] for i in fold['validation_ids']])
                seen.extend(fold['validation_ids'])
            self.assertCountEqual(seen,c['ids'])
            for key,score in c['scores'].items():
                errors=np.array([abs(p['predictions'][key]-p['actual_m']) for p in c['predictions']])
                self.assertEqual(len(errors),c['rows'])
                self.assertAlmostEqual(float(errors.mean()),score['mae_m'])
                self.assertAlmostEqual(float(errors.max()),score['max_error_m'])
            nested=[abs(p['nested_prediction_m']-p['actual_m']) for p in c['predictions']]
            self.assertAlmostEqual(float(np.mean(nested)),c['nested_selection']['mae_m'])

    def test_final_models_fit_every_row_in_their_cohort(self):
        for c in self.report['cohorts']:
            for name in c['scores']:
                model=joblib.load(ROOT/'outputs/drawing_study'/c['key']/f'{name}.joblib')
                features=model.steps[0][1]
                scaler=features.named_transformers_['sizes']
                self.assertEqual(scaler.n_samples_seen_,len(c['ids']))
                columns=features.transformers_[0][2]
                expected=np.array([[self.rows[i][k] for k in columns] for i in c['ids']])
                np.testing.assert_allclose(scaler.mean_,expected.mean(axis=0))

    def test_primary_cohort_contains_all_eligible_drawings(self):
        c=next(c for c in self.report['cohorts'] if c['key']==self.report['primary_cohort'])
        expected={r['id'] for r in self.data['rows'] if r['form_code']=='straight'
                  and r['style']=='Основное' and r['depth_mm']<=1300}
        self.assertEqual(set(c['ids']),expected)

    def test_limited_cohort_cannot_include_long_or_other_forms(self):
        for key,limit in [('limited',1300),('depth1200',1200),('sofas',1300)]:
            c=next(c for c in self.report['cohorts'] if c['key']==key)
            for ident in c['ids']:
                r=self.rows[ident]
                self.assertEqual(r['form_code'],'straight')
                self.assertEqual(r['style'],'Основное')
                self.assertLessEqual(r['depth_mm'],limit)
                if key=='sofas':self.assertGreaterEqual(r['seats'],2)

    def test_inner_selection_cannot_choose_using_outer_score(self):
        for c in self.report['cohorts']:
            pred={p['id']:p for p in c['predictions']}
            for choice,fold in zip(c['inner_selection'],c['fold_manifest']):
                self.assertEqual(choice['selected'],min(choice['inner_mae'],key=choice['inner_mae'].get))
                for ident in fold['validation_ids']:
                    self.assertEqual(pred[ident]['nested_prediction_m'],pred[ident]['predictions'][choice['selected']])

    def test_only_dimensions_enter_models(self):
        for pipeline in candidates().values():
            columns=pipeline.steps[0][1].transformers[0][2]
            self.assertTrue(set(columns)<= {'width_mm','depth_mm'})


if __name__=='__main__':unittest.main()
