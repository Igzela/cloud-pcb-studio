import unittest

from compare_drc import budget_flags, signature


class DrcControls(unittest.TestCase):
    def test_budgets(self):
        report = dict(kicad_version='9.0.2', unconnected_items=[{}]*499,
                      violations=[{'type': 'clearance'}]*498 + [{'type': 'hole_clearance'}]*199)
        self.assertEqual(set(budget_flags(report)), {'unconnected_items', 'hole_clearance'})
        for count in (499, 500, 501):
            report['violations'].append({'type': 'clearance'})
            self.assertEqual(budget_flags(report)['clearance'],
                             dict(reported=count, budget=499, completeness='UNKNOWN'))
        report['kicad_version'] = '10.0.0'
        with self.assertRaises(ValueError):
            budget_flags(report)

    def test_signature_preserves_location_and_severity(self):
        a = dict(items=[dict(uuid='a', pos=[1, 2]), dict(uuid='b', pos=[3, 4])], severity='error')
        b = dict(items=[dict(uuid='c', pos=[3, 4]), dict(uuid='d', pos=[1, 2])], severity='error')
        self.assertEqual(signature(a), signature(b))
        self.assertNotEqual(signature(a), signature(dict(b, severity='warning')))
        b['items'][0]['pos'][1] += .001
        self.assertNotEqual(signature(a), signature(b))


if __name__ == '__main__':
    unittest.main()
