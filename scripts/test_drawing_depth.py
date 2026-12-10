import math
import unittest

from analyze_drawing_depth import assess, contour_markers


class DepthAuditTests(unittest.TestCase):
    def raw(self, points, **changes):
        return {'OBJECTS': [dict(entity='LWPOLYLINE', entmode=2, handle=[0, 1, 123],
                                points=points, bulges=[], flag=0, **changes)]}

    def test_marker_survives_rotation_translation_and_mirroring(self):
        shape = [(0, 0), (0, -683), (135, -727), (174, -862)]
        for mirror in (1, -1):
            for angle in (0, .7, 2.1):
                points = [(300 + mirror*x*math.cos(angle)-y*math.sin(angle),
                           -500 + mirror*x*math.sin(angle)+y*math.cos(angle)) for x, y in shape]
                found = contour_markers(self.raw(points))
                self.assertEqual(len(found), 1)
                self.assertAlmostEqual(found[0]['length_mm'], 683)

    def test_matching_edge_length_alone_is_not_evidence(self):
        self.assertEqual(contour_markers(self.raw([(0, 0), (0, -683), (140, -727), (174, -862)])), [])

    def test_unused_block_and_curved_edges_are_excluded(self):
        raw = self.raw([(0, 0), (0, -683), (135, -727), (174, -862)])
        raw['OBJECTS'][0]['entmode'] = 0
        self.assertEqual(contour_markers(raw), [])
        raw['OBJECTS'][0]['entmode'] = 2
        raw['OBJECTS'][0]['bulges'] = [.1, 0, 0, 0]
        self.assertEqual(contour_markers(raw), [])

    def test_known_extended_depth_is_not_overwritten(self):
        result = assess([{'length_mm':1115}, {'length_mm':1115}], 1800, 397)
        self.assertEqual(result['status'], 'formula_not_applicable')
        self.assertIsNone(result['candidate_depth_mm'])

    def test_two_agreeing_sides_required_and_conflicts_retained(self):
        self.assertEqual(assess([{'length_mm':683}], None, 397)['status'], 'ambiguous_geometry')
        pair = [{'length_mm':683}, {'length_mm':683}]
        self.assertEqual(assess(pair, None, 397)['candidate_depth_mm'], 1080)
        self.assertEqual(assess(pair, None, 397, True)['status'], 'candidate_conflict')
        self.assertIsNone(assess([{'length_mm':683}, {'length_mm':783}], None, 397)['candidate_depth_mm'])


if __name__ == '__main__':
    unittest.main()
