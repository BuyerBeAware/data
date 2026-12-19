import json
import tempfile
import unittest
from pathlib import Path
from bba_silverleaf_beta import apply_reviewed

ROOT = Path(__file__).resolve().parents[1]


class ReviewedSilverleafTests(unittest.TestCase):
    def test_exact_additions_and_reconciliations_idempotent(self):
        manifest = json.loads((ROOT/'config/silverleaf-reviewed-beta.json').read_text())
        original = json.loads((ROOT/'feeds/beta-v2.json').read_text())['projects']
        additions = {row['projectId'] for row in manifest['pins']}
        baseline = [row for row in original if row['projectId'] not in additions]
        result = apply_reviewed(baseline, ROOT)
        lookup = {row['projectId']: row for row in result}
        self.assertEqual(set(lookup) - {row['projectId'] for row in baseline}, additions)
        for old in baseline:
            self.assertEqual((old['latitude'], old['longitude']),
                             (lookup[old['projectId']]['latitude'], lookup[old['projectId']]['longitude']))
        self.assertEqual(apply_reviewed(result, ROOT), result)
        retired = [{'projectId': next(iter(additions))}]
        retained = apply_reviewed(baseline, ROOT, retired)
        self.assertNotIn(retired[0]['projectId'], {row['projectId'] for row in retained})
