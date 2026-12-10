import unittest
from build_verified_drawings import eligibility, style
from train_drawing_model import leakage_groups


class DatasetPolicyTests(unittest.TestCase):
    def test_combo_filename_cannot_enter_basic_execution(self):
        self.assertEqual(style('Француз 70 х 100', '.Француз одноместный 70 х 100 комбо.dwg'),'Комбо')
        self.assertEqual(style('Француз 70 х 100', 'Француз 70 х 100.dwg'),'Основное')
        self.assertEqual(style('Француз Слим 70 х 160', 'Француз.dwg'),'Слим')
        self.assertEqual(style('Француз 70 х 100', 'Француз Озон.dwg'),'Озон')
        self.assertEqual(style('Француз 15258','15258.dwg','disk:/Француз/15258 комбо/15258.dwg'),'Комбо')
    def test_same_source_and_configuration_form_transitive_groups(self):
        def row(sha,w): return dict(sources=[dict(sha256=sha)],form_code='straight',width_mm=w,depth_mm=1000)
        groups=leakage_groups([row('a',1000),row('a',1100),row('b',1100),row('c',1300)])
        self.assertEqual(groups[0],groups[2])
        self.assertNotEqual(groups[0],groups[3])

    def test_numbered_single_panel_is_not_complete_pouf(self):
        layout=dict(title_handle='1',title='Пуф',panel=1,cloth=[dict(length_m=1.5,width_mm=1400)],
                    dimension_length_mm=1400,dimension_width_mm=1300,outline_length_mm=1400,outline_width_mm=1300)
        group=dict(records=[dict(evidence=[dict(handle='1',explicit_usage_m=[])])],form=dict(code='pouf'))
        reasons,_=eligibility(group,[layout])
        self.assertTrue(any('частью комплекта' in v for v in reasons))

    def test_conflicting_total_on_another_stage_blocks_training(self):
        layout=dict(title_handle='1',title='Пуф',panel=None,cloth=[dict(length_m=1.7,width_mm=1400)],
                    dimension_length_mm=1600,dimension_width_mm=1300,outline_length_mm=1600,outline_width_mm=1300)
        group=dict(records=[dict(evidence=[dict(handle='1',explicit_usage_m=[])])],form=dict(code='pouf'),related_declarations=[1.8])
        reasons,_=eligibility(group,[layout])
        self.assertTrue(any('различаются' in v for v in reasons))


if __name__=='__main__': unittest.main()
