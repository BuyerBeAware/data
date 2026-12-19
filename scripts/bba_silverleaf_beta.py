"""Apply the explicitly approved SilverLeaf Beta additions and related-case evidence."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def apply_reviewed(rows, root, retired=()):
    path = root / 'config/silverleaf-reviewed-beta.json'
    if not path.exists():
        return rows
    approved = json.loads(path.read_text())
    if approved['schemaVersion'] != 1 or approved['approvedForBeta'] is not True:
        raise ValueError('Invalid SilverLeaf reviewed publication manifest')
    from bba_publish_feed import validate
    validate(approved['pins'])
    by_id = {row['projectId']: dict(row) for row in rows}
    excluded = {row['projectId'] for row in retired}
    for row in approved['pins']:
        key = row['projectId']
        if key in excluded:
            continue
        previous = by_id.get(key)
        if previous is None:
            by_id[key] = dict(row)
        elif any(previous.get(k) != row.get(k) for k in ('latitude', 'longitude', 'countyID')):
            raise ValueError('SilverLeaf protected identity location differs: ' + key)
        # Later source-specific enrichment and retirement take precedence over static initial evidence.
    for patch in approved['reconciliations']:
        key = patch['projectId']
        if key in excluded:
            continue
        if key not in by_id:
            raise ValueError('SilverLeaf reconciliation target missing: ' + key)
        row = by_id[key]
        incoming = {k: v for k, v in patch.items() if k not in (
            'projectId', 'locationEvidenceURLs', 'relatedApplicationIDs', 'locationReviewedAt')}
        # Preserve later explicit physical-work timing if a verification agent updates it.
        if row.get('constructionStatus') or row.get('projectedStartDate') or row.get('projectedCompletionDate'):
            incoming.pop('status', None)
            incoming.pop('schedule', None)
            incoming.pop('projectHorizon', None)
        row.update(incoming)
        for field in ('locationEvidenceURLs', 'relatedApplicationIDs'):
            row[field] = list(dict.fromkeys(row.get(field, []) + patch[field]))
        row['locationReviewedAt'] = max(row.get('locationReviewedAt', ''), patch['locationReviewedAt'])
    result = list(by_id.values())
    validate(result)
    return result


def publish(root=ROOT):
    from datetime import datetime, timezone
    from bba_publish_feed import write, digest
    from bba_feed_contract import validate
    target = root / 'feeds/beta-v2.json'
    previous = json.loads(target.read_text())
    rows = apply_reviewed(previous['projects'], root, previous.get('displayExclusions', []))
    if rows == previous['projects']:
        return previous
    output = dict(previous, projects=rows, generatedAt=datetime.now(timezone.utc).isoformat())
    content = {'projects': rows, 'researchProjects': output.get('researchProjects', []),
               'displayExclusions': output['displayExclusions']} if output.get('displayExclusions') else (
        {'projects': rows, 'researchProjects': output['researchProjects']} if output.get('researchProjects') else rows)
    output['revision'] = digest(content)
    validate(output, previous=previous)
    history = root / 'feeds/history-v2'
    if not (history / (previous['revision'] + '.json')).exists():
        write(history / (previous['revision'] + '.json'), previous)
    write(history / (output['revision'] + '.json'), output)
    write(target, output)
    return output


if __name__ == '__main__':
    result = publish()
    print(json.dumps({'revision': result['revision'], 'projects': len(result['projects'])}))
