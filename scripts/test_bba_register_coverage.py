import unittest
from unittest.mock import Mock
from bba_register_coverage import audit, clearance_review, project_data_review


class RegisterCoverageTests(unittest.TestCase):
    def test_completed_application_missing_from_map_stays_reviewable(self):
        record = dict(record_number='2026000007', record_type='COMM',
                      title='Silverleaf Retail Marketplace', status='Completed',
                      source_urls=['https://example.org/record'], clearance_ids=['C2026-3356'])
        result = audit([record], {'beta': {'projects': []}, 'production': []})
        finding = result['findings'][0]
        self.assertEqual(finding['projectId'], 'COMM2026000007')
        self.assertEqual(finding['channelCoverage']['beta'], 'missing')
        self.assertEqual(finding['physicalWorkStatus'], 'unknown')
        self.assertFalse(finding['publicationAllowed'])
        self.assertIsNone(finding['coordinates'])
        self.assertEqual(finding['clearanceIDs'], ['C2026-3356'])

    def test_exclusion_and_present_are_distinct(self):
        record = dict(record_number='2026000007', record_type='COMM',
                      title='Development', source_urls=[])
        result = audit([record], {'beta': {'projects': [],
                      'displayExclusions': [{'projectId': 'COMM2026000007', 'disposition': 'withdrawn'}]},
                      'production': [{'projectId': 'COMM2026000007'}]})
        self.assertEqual(result['findings'][0]['channelCoverage'],
                         {'beta': 'excluded:withdrawn', 'production': 'present'})

    def test_short_clearance_reference_padded_and_identity_checked(self):
        client = Mock()
        client.read.return_value = ("""
            <span id="cphBody_HyperLinkClrsht">C2026-003356</span>
            <span id="cphBody_LabelDevelopment">COMM-2026000007 Silverleaf Retail Marketplace</span>
            <span id="cphBody_LabelAddress">125 Arbor Wood WAY Saint Augustine</span>
            <span id="cphBody_HyperLinkPermit"></span>
        """, "")
        record = dict(record_type='COMM', record_number='2026000007')
        result = clearance_review(client, record, 'C2026-3356')
        self.assertEqual(result['clearanceID'], 'C2026-003356')
        self.assertIsNone(result['permitNumber'])
        self.assertIn('125 Arbor Wood', result['address'])
        with self.assertRaises(ValueError):
            clearance_review(client, dict(record_type='COMM', record_number='2026000008'), 'C2026-3356')

    def test_project_data_requires_identity_and_parcel_link(self):
        session = Mock()
        response=session.get.return_value
        response.url='https://webapp.sjcfl.us/CSubmitalWeb/ProjData.aspx?ApplType=COMM&ApplNum=2026000076'
        response.text="""
            <input id="ContentPlaceHolder1_txtProjName" value="Silverleaf Corner Shoppes">
            <table id="ContentPlaceHolder1_gdvParcels">
              <tr><td><a id="ContentPlaceHolder1_gdvParcels_Parcel_0">026920-0013</a></td></tr>
            </table>
        """
        row=dict(record_type='COMM', record_number='2026000076', title='Silverleaf Corner Shoppes')
        result=project_data_review(session,row)
        self.assertEqual(result['parcelIDs'], ['0269200013'])
        self.assertFalse(result['publicationAllowed'])
        row['title']='Different project'
        with self.assertRaises(ValueError):
            project_data_review(session,row)
