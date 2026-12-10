import unittest
from review_drawing_usage import outline_points, attach_outline_bounds


class OutlineTests(unittest.TestCase):
    def test_arc_extrema_are_included(self):
        e = dict(entity='LWPOLYLINE', points=[[-1, 0], [1, 0]], bulges=[1], flag=0)
        points = outline_points(e)
        self.assertAlmostEqual(min(p[1] for p in points), -1)
        self.assertAlmostEqual(max(p[0] for p in points), 1)

    def test_nap_arrow_and_its_shaft_do_not_inflate_fabric_width(self):
        layout = dict(title_handle='1', point=[0, 2000], dimensions=[dict(left=0, right=2500)])
        objects = [dict(entity='LWPOLYLINE', entmode=2, handle=[1],
                        points=[[0, 500], [2500, 500], [2500, 1800], [0, 1800]], flag=512),
                   dict(entity='LWPOLYLINE', entmode=2, handle=[2],
                        points=[[1413, 80], [1500, 102], [1410, 120]], flag=0),
                   dict(entity='LINE', entmode=2, handle=[3], start=[1000, 102], end=[1500, 102])]
        attach_outline_bounds([layout], objects)
        self.assertEqual(layout['outline_width_mm'], 1300)
        self.assertEqual(layout['outline_length_mm'], 2500)
        self.assertEqual(layout['outline_handles'], ['1'])

    def test_closed_small_triangle_is_not_treated_as_arrow(self):
        triangle = dict(entity='LWPOLYLINE', points=[[0, 0], [90, 20], [0, 40]], flag=512)
        self.assertTrue(outline_points(triangle))

    def test_stacked_layouts_do_not_share_outlines_or_page_frames(self):
        layouts=[dict(title_handle='a', point=[0,2000], dimensions=[dict(left=0,right=2000)],
                      dimension_width_mm=1300,vertical_bottom=500,vertical_top=1800),
                 dict(title_handle='b', point=[0,-1000], dimensions=[dict(left=0,right=2000)],
                      dimension_width_mm=1300,vertical_bottom=-2500,vertical_top=-1200)]
        def rectangle(handle,left,bottom,right,top):
            return dict(entity='LWPOLYLINE',entmode=2,handle=[handle],flag=512,
                        points=[[left,bottom],[right,bottom],[right,top],[left,top]])
        objects=[rectangle(1,0,500,2000,1800),rectangle(2,0,-2500,2000,-1200),rectangle(3,-10000,-10000,10000,10000)]
        attach_outline_bounds(layouts,objects)
        self.assertEqual(layouts[0]['outline_handles'],['1'])
        self.assertEqual(layouts[1]['outline_handles'],['2'])


if __name__ == '__main__':
    unittest.main()
