from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from requests.exceptions import ConnectTimeout

from bba_source_health import collect_source


class SourceHealthTests(TestCase):
    def test_retry_is_scoped_to_failed_source(self):
        good = ([{'id': 'one'}], [], {'status': 'complete_snapshot'})
        collect = Mock(side_effect=[ConnectTimeout(), good])
        rows, _, status = collect_source('zoning', collect, '2026-12-26T12:00:00+00:00', None, sleep=Mock())
        self.assertEqual(rows, good[0])
        self.assertEqual(collect.call_count, 2)
        self.assertEqual(status['attempts'], 2)

    def test_outage_preserves_snapshot_and_escalates_without_changing_date(self):
        with TemporaryDirectory() as directory:
            location = Path(directory)
            first = '2026-12-26T12:00:00+00:00'
            collect_source('zoning', Mock(return_value=([{'id': 'one', 'checked_at': first}], [],
                           {'status': 'complete_snapshot'})), first, location)
            unavailable = Mock(side_effect=ConnectTimeout('source offline'))
            rows, _, status = collect_source('zoning', unavailable, '2026-12-27T12:00:00+00:00',
                                             location, sleep=Mock())
            self.assertFalse(status['escalate'])
            self.assertEqual(status['lastSuccessfulCheck'], first)
            self.assertEqual(status['status'], 'source_outage')
            self.assertEqual(rows[0]['checked_at'], first)
            self.assertFalse(rows[0]['sourceStatusCurrent'])
            self.assertFalse(rows[0]['publication_eligible'])
            _, _, status = collect_source('zoning', unavailable, '2026-12-29T12:00:00+00:00',
                                          location, sleep=Mock())
            self.assertTrue(status['escalate'])
            recovered = Mock(return_value=([], [], {'status': 'complete_snapshot'}))
            rows, _, status = collect_source('zoning', recovered, '2026-12-30T12:00:00+00:00',
                                             location, sleep=Mock())
            self.assertEqual(rows, [])
            self.assertEqual(status['status'], 'complete_snapshot')

    def test_validation_errors_fail_without_retry(self):
        broken = Mock(side_effect=ValueError('duplicate identity'))
        with self.assertRaisesRegex(ValueError, 'duplicate identity'):
            collect_source('zoning', broken, '2026-12-26T12:00:00+00:00', None)
        broken.assert_called_once()
