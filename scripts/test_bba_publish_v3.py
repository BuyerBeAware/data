import json
import unittest
from pathlib import Path
from bba_publish_v3 import source, state_identity
from bba_feed_contract import source as legacy_source

class V3Sources(unittest.TestCase):
    def test_exact_reviewed_permit_identity(self):
        rows=json.loads((Path(__file__).resolve().parents[1]/'config/madeira-reviewed-v3.json').read_text())
        for row in rows:
            self.assertTrue(source(row))
            self.assertFalse(legacy_source(row))
            self.assertFalse(source(dict(row, projectId='FL-12109:sjrwmd:94964:1')))
            self.assertFalse(source(dict(row, countyID='FL-12035')))
            self.assertFalse(source(dict(row, sourceURL=row['sourceURL']+'&seqNo=2')))
            self.assertFalse(source(dict(row, sourceURL=row['sourceURL'].replace('permitting.sjrwmd.com','example.org'))))
