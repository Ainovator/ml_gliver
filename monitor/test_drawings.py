import sqlite3
import unittest
import json
from drawings import initialize_drawings, import_drawing, straight_drawing_catalog


class DrawingTests(unittest.TestCase):
    def setUp(self):
        self.con=sqlite3.connect(':memory:')
        initialize_drawings(self.con)
        self.record=dict(source_sha256='a'*64,source_name='sample.dwg',source_location='local',
                         archived_path='sample.dwg',product_name='Sample',dimensions_basis='unknown',
                         review_status='needs_review',review_notes='Check dimensions',assumptions='One copy')
        self.layouts=[dict(layout_name='P1',declared_length_mm=2200,measured_length_mm=2617.5,
                           evidence={},review_status='needs_review',review_notes='Mismatch')]

    def tearDown(self):
        self.con.close()

    def test_import_idempotent_and_preserves_review(self):
        first,created=import_drawing(self.con,self.record,self.layouts)
        self.assertTrue(created)
        self.con.execute("UPDATE drawing_records SET review_notes='Manual review' WHERE id=?",(first,))
        self.con.commit()
        initialize_drawings(self.con)
        second,created=import_drawing(self.con,self.record,self.layouts)
        self.assertEqual(first,second)
        self.assertFalse(created)
        self.assertEqual(self.con.execute('SELECT review_notes FROM drawing_records').fetchone()[0],'Manual review')
        self.assertEqual(self.con.execute('SELECT declared_total_m,measured_total_m,actual_consumption_m FROM drawing_summary').fetchone(),(2.2,2.6175,None))

    def test_invalid_layout_rolls_back_whole_import(self):
        with self.assertRaises(sqlite3.IntegrityError):
            import_drawing(self.con,self.record,[self.layouts[0],{**self.layouts[0],'layout_name':'P2','copies':0}])
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM drawing_records').fetchone()[0],0)
        self.assertEqual(self.con.execute('SELECT COUNT(*) FROM drawing_layouts').fetchone()[0],0)

    def test_actual_consumption_requires_evidence(self):
        import_drawing(self.con,self.record,self.layouts)
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute('UPDATE drawing_records SET actual_consumption_m=7.2')
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("UPDATE drawing_records SET review_status='verified'")


class StraightCatalogTests(unittest.TestCase):
    def test_only_straight_upholstery_and_conflicts_excluded_from_plot(self):
        con=sqlite3.connect(':memory:')
        con.execute('CREATE TABLE drawing_product_register (construction_type TEXT,category TEXT,is_backup INTEGER,payload_json TEXT)')
        base=dict(sha256='a'*64,label='Француз 160',source_name='sample.dwg',source_path='disk:/sample.dwg',
                  evidence_type='drawing_text',material='обивка / не уточнено',material_role=None,
                  width_mm=1600,depth_mm=1080,declared_usage_m=None,panel_total_m=6.4,panel_count=3)
        fixtures=[('прямой',base),('угловой',{**base,'sha256':'corner'}),
                  ('прямой',{**base,'sha256':'technical','material':'холлкон 300'}),
                  ('прямой',{**base,'sha256':'partial','panel_count':1}),
                  ('прямой',{**base,'sha256':'conflict','declared_usage_m':8.2}),
                  ('прямой',{**base,'sha256':'filename','evidence_type':'filename'})]
        for shape,r in fixtures:con.execute('INSERT INTO drawing_product_register VALUES (?,?,?,?)',(shape,'диван/модуль',0,json.dumps(r)))
        result=straight_drawing_catalog(con)
        self.assertEqual(result['counts'],{'rows':3,'plot_rows':1,'conflicts':1,'missing_usage':0})
        self.assertEqual([r['usage_m'] for r in result['rows'] if r['plot_eligible']],[6.4])
        self.assertEqual(result['rows'][0]['length_mm'],1600)
        self.assertEqual(result['rows'][0]['depth_mm'],1080)
        con.close()

    def test_corrected_length_sort_and_unknown_length(self):
        con=sqlite3.connect(':memory:')
        con.execute('CREATE TABLE drawing_product_register (construction_type TEXT,category TEXT,is_backup INTEGER,payload_json TEXT)')
        for i,(first,second) in enumerate([(900,1800),(None,1400),(700,1000),(800,1200)]):
            r=dict(sha256=str(i),label='Француз',source_name='sample.dwg',source_path='disk:/sample.dwg',
                   evidence_type='drawing_text',material='обивка / не уточнено',material_role=None,
                   width_mm=first,depth_mm=second,declared_usage_m=5,panel_total_m=None,panel_count=0)
            con.execute('INSERT INTO drawing_product_register VALUES (?,?,?,?)',('прямой','диван/модуль',0,json.dumps(r)))
        result=straight_drawing_catalog(con)
        self.assertEqual([r['length_mm'] for r in result['rows']],[700,800,900,None])
        self.assertEqual([r['depth_mm'] for r in result['rows']],[1000,1200,1800,1400])
        self.assertFalse(result['rows'][-1]['plot_eligible'])
        con.close()

    def test_missing_depth_stays_unknown_without_imputation(self):
        con=sqlite3.connect(':memory:')
        con.execute('CREATE TABLE drawing_product_register (construction_type TEXT,category TEXT,is_backup INTEGER,payload_json TEXT)')
        base=dict(label='Француз 210',source_name='sample.dwg',source_path='disk:/sample.dwg',
                  evidence_type='drawing_text',material='обивка / не уточнено',material_role=None,
                  width_mm=2100,depth_mm=None,declared_usage_m=8,panel_total_m=None,panel_count=0)
        cases=[{},dict(depth_mm=1500),dict(dimension_conflict=True,filename_dimensions={'width_mm':1300,'depth_mm':1000}),
               dict(filename_dimensions={'depth_mm':1800}),dict(label='Француз 210. Глубина 190')]
        for i,changes in enumerate(cases):
            r={**base,'sha256':str(i),'id':str(i),**changes}
            con.execute('INSERT INTO drawing_product_register VALUES (?,?,?,?)',('прямой','диван/модуль',0,json.dumps(r)))
        result={r['id']:r for r in straight_drawing_catalog(con)['rows']}
        self.assertEqual((result['0']['depth_mm'],result['0']['depth_source']),(None,'unknown'))
        self.assertEqual((result['1']['depth_mm'],result['1']['depth_source']),(1500,'drawing'))
        for i in ['2','3','4']:self.assertIsNone(result[i]['depth_mm'])
        comparison=result['2']['dimension_comparisons'][0]
        self.assertEqual(comparison['drawing'],{'length_mm':2100,'depth_mm':None})
        self.assertEqual(comparison['filename'],{'length_mm':1300,'depth_mm':1000})
        self.assertEqual(result['0']['dimension_comparisons'],[])
        con.close()


if __name__=='__main__':
    unittest.main()
