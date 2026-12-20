"""Apply the approved address recovery without moving or duplicating published pins."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def apply_reviewed(rows, research, root=ROOT, retired=()):
    path = root / 'config/unmapped-address-beta.json'
    if not path.exists():
        return rows, research
    manifest = json.loads(path.read_text())
    if manifest['schemaVersion'] != 1 or manifest['approvedForBeta'] is not True:
        raise ValueError('Unapproved unmapped address manifest')
    from bba_publish_feed import validate
    validate(manifest['pins'])
    by_id = {r['projectId']: r for r in rows}
    excluded = {r['projectId'] for r in retired}
    for pin in manifest['pins']:
        key = pin['projectId']
        if key in excluded:
            continue
        existing = by_id.get(key)
        if existing is None:
            by_id[key] = pin
        elif any(existing[k] != pin[k] for k in ('latitude', 'longitude')):
            raise ValueError('Address recovery would move protected pin: ' + key)
    for reconciliation in manifest.get('pinStatusReconciliations', []):
        key = reconciliation['projectId']
        existing = by_id.get(key)
        if existing and existing.get('status') == reconciliation['previousStatus']:
            approved = next(pin for pin in manifest['pins'] if pin['projectId'] == key)
            fields = ('status', 'plannedYear', 'schedule', 'projectHorizon', 'relatedApplicationIDs', 'evidenceEvents', 'locationEvidenceURLs')
            by_id[key] = dict(existing, **{field: approved[field] for field in fields if field in approved})
    represented = {r['permitID'] for r in manifest['alreadyRepresented']
                   if any(key in by_id for key in r['mappedProjectIDs'])}
    mapped = set(by_id) | represented
    updates = {r['projectId']: r for r in manifest.get('researchStatusUpdates', [])}
    remaining = []
    for row in research:
        if row['projectId'] in mapped:
            continue
        update = updates.get(row['projectId'])
        # Keep later source observations when the research catalogue refreshes.
        if update and row.get('checkedAt', '') < update['checkedAt']:
            row = dict(row, **update)
        remaining.append(row)
    return list(by_id.values()), remaining


def publish(root=ROOT):
    from datetime import datetime, timezone
    from bba_publish_feed import digest, write
    from bba_feed_contract import validate
    target = root / 'feeds/beta-v2.json'
    previous = json.loads(target.read_text())
    rows, research = apply_reviewed(previous['projects'], previous.get('researchProjects', []),
                                    root, previous.get('displayExclusions', []))
    if rows == previous['projects'] and research == previous.get('researchProjects', []):
        return previous
    result = dict(previous, projects=rows, researchProjects=research,
                  generatedAt=datetime.now(timezone.utc).isoformat())
    content = dict(projects=rows, researchProjects=research)
    if result.get('displayExclusions'):
        content['displayExclusions'] = result['displayExclusions']
    result['revision'] = digest(content)
    validate(result, previous=previous)
    history = root / 'feeds/history-v2'
    if not (history / (previous['revision'] + '.json')).exists():
        write(history / (previous['revision'] + '.json'), previous)
    write(history / (result['revision'] + '.json'), result)
    write(target, result)
    return result


if __name__ == '__main__':
    output = publish()
    print(json.dumps({'projects': len(output['projects']), 'unmapped': len(output['researchProjects']),
                      'revision': output['revision']}))
