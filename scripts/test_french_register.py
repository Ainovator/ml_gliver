import unittest
from build_french_register import observation,rows_for_source,summarize

PATH='disk:/Француз/Двухместный/Француз 160 х 180.dwg'
def obs(s):return observation({'text':s},PATH)

class RegisterTests(unittest.TestCase):
    def test_pilot_size_and_three_panels(self):
        rows,loose=rows_for_source({'name':'test.dwg','path':PATH},{'texts':[
            {'text':f'Француз 2х м. 160 х 180 П{i}\nПолотно {length} х 140'}
            for i,length in [(1,220),(2,255),(3,220)]]})
        self.assertEqual(len(rows),1);self.assertEqual(loose,[])
        self.assertEqual((rows[0]['width_mm'],rows[0]['depth_mm']),(1600,1800))
        self.assertEqual(rows[0]['panel_total_m'],6.95)
        self.assertIsNone(rows[0]['actual_usage_m'])

    def test_variants_materials_and_sides_remain_separate(self):
        captions=['Вариант 1.\nРасход: 5,4 м.п.','Вариант 2. Основа (верх)\nРасход: 3,0 м.п.',
                  'Вариант 2. Компаньон (низ)\nРасход: 2,9 м.п.','Холлкон 300\nРасход: 2,7 м.п.']
        rows,_=rows_for_source({'name':'test.dwg','path':PATH},{'texts':[
            {'text':'Француз угловой ЛЕВЫЙ 1080 х 1080\nРаскладка. '+s} for s in captions]})
        self.assertEqual(len(rows),4)
        self.assertEqual(sorted(r['declared_usage_m'] for r in rows),[2.7,2.9,3.0,5.4])
        self.assertTrue(all(r['is_corner']==1 and r['side']=='левый' for r in rows))

    def test_duplicate_panel_not_counted_twice(self):
        p=obs('Француз 160 х 180 П1\nПолотно 220 х 140')
        self.assertEqual(summarize([p,p])['panel_total_m'],2.2)

    def test_missing_and_conflicting_panels(self):
        one=obs('Француз 160 х 180 П1\nПолотно 220 х 140')
        gap=obs('Француз 160 х 180 П3\nПолотно 220 х 140')
        conflict=obs('Француз 160 х 180 П1\nПолотно 255 х 140')
        self.assertIsNone(summarize([one,gap])['panel_total_m'])
        self.assertIsNone(summarize([one,conflict])['panel_total_m'])

    def test_unassigned_consumption_not_attached_to_multiple_products(self):
        rows,loose=rows_for_source({'name':'test.dwg','path':PATH},{'texts':[
            {'text':'Француз 160 х 180'},{'text':'Француз 140 х 180'},{'text':'Расход: 6,4 м'}]})
        self.assertEqual(len(loose),1)
        self.assertTrue(all(r['declared_usage_m'] is None for r in rows))

    def test_components_and_mixed_units_are_not_product_dimensions(self):
        self.assertIsNone(obs('Француз подлокотник 250 х 650 х 10')['width_mm'])
        self.assertIsNone(obs('Француз 160 х 1800')['width_mm'])
        self.assertIsNone(obs('Полотно 800 х 140')['panels'][0]['length_m'])

    def test_abbreviated_material_not_confused_with_product_depth(self):
        p=obs('Француз 2-х м. 140 х 100\nПолотно 220 х 140')
        self.assertEqual(p['depth_mm'],1000)
        self.assertEqual(p['material'],'обивка / не уточнено')
        technical=obs('Француз 2-х м. 140 х 100 Х300\nПолотно 220 х 140')
        self.assertNotEqual(technical['material'],'обивка / не уточнено')
        self.assertIsNone(technical['height_mm'])
        self.assertEqual(obs('Француз 3-х. м. 270')['width_mm'],2700)

    def test_separate_panel_subtitles_are_linked_by_position(self):
        texts=[{'text':'Француз 1-м. 70 х 90 П1','point':[1000,2500,0],'space':2,'handle':'A'},
               {'text':'Француз 1-м. 70 х 90 П2','point':[4500,2500,0],'space':2,'handle':'B'},
               {'text':'Полотно - 245 х 140','point':[1010,2350,0],'space':2,'handle':'C'},
               {'text':'Полотно - 120 х 140','point':[4510,2350,0],'space':2,'handle':'D'}]
        rows,loose=rows_for_source({'name':'test.dwg','path':PATH},{'texts':texts})
        self.assertEqual(len(rows),1);self.assertEqual(loose,[])
        self.assertEqual(rows[0]['panel_total_m'],3.65)
        # Two equidistant headings must not silently resolve to an arbitrary one.
        texts[1]['point']=[1000,2500,0]
        rows,_=rows_for_source({'name':'test.dwg','path':PATH},{'texts':texts})
        self.assertIsNone(rows[0]['panel_total_m'])

if __name__=='__main__':unittest.main()
