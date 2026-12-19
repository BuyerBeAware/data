import unittest
from bba_address_location import unique_address_point


def feature(site, unit, x):
    return {'attributes': {'address': '100 SAINT JOHNS PKWY', 'siteid': site,
                           'unit': unit, 'unit_type': 'STE' if unit else ''},
            'geometry': {'x': x, 'y': 30.0}}


class AddressRecoveryTests(unittest.TestCase):
    def test_exact_suite_disambiguates(self):
        features = [feature(1, '101', -81.51), feature(2, '102', -81.52)]
        self.assertEqual(unique_address_point('100 ST JOHNS PKWY STE 102', features)['siteIDs'], [2])
        self.assertIsNone(unique_address_point('100 ST JOHNS PKWY STE 103', features))

    def test_base_site_and_ambiguous_sites(self):
        self.assertEqual(unique_address_point('100 ST JOHNS PKWY', [feature(1, None, -81.51), feature(2, '102', -81.52)])['siteIDs'], [1])
        self.assertIsNone(unique_address_point('100 ST JOHNS PKWY', [feature(1, None, -81.51), feature(2, None, -81.52)]))

    def test_shared_point_accepted(self):
        point = unique_address_point('100 ST JOHNS PKWY', [feature(1, '101', -81.51), feature(2, '102', -81.51)])
        self.assertEqual(point['siteIDs'], [1, 2])
