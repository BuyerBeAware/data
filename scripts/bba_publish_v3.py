"""Build-38 Beta feed; preserve v2 clients and publish only reviewed state permit identities."""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import bba_feed_contract as contract
import bba_publish_feed as core

ROOT = Path(__file__).resolve().parents[1]


def state_identity(url, ident):
    p = urlsplit(url)
    if (p.scheme != 'https' or p.hostname != 'permitting.sjrwmd.com'
            or p.username or p.password or p.port not in (None, 443)
            or p.path != '/ep/' or p.query or not p.fragment.startswith('/prmtInfo?')):
        return False
    params = parse_qs(p.fragment.split('?', 1)[1], keep_blank_values=True)
    if set(params) != {'offclId', 'seqNo'} or any(len(v) != 1 for v in params.values()):
        return False
    permit, sequence = params['offclId'][0], params['seqNo'][0]
    return (re.fullmatch('[1-9][0-9]*', permit) is not None
            and re.fullmatch('[0-9]+', sequence) is not None
            and ident == f'FL-12109:sjrwmd:{permit}:{sequence}')


def source(row):
    return contract.source(row) or (
        row.get('countyID') == 'FL-12109' and row.get('locationPrecision') == 'estimated'
        and state_identity(row.get('sourceURL', ''), row.get('projectId', ''))
    )


def retirement_source(row):
    return state_identity(row.get('sourceURL', ''), row.get('projectId', ''))


def validate(feed, previous=None):
    return contract.validate(feed, previous=previous, source_checker=source,
                             retirement_source_checker=retirement_source)


def publish(root=ROOT):
    v2 = json.loads((root/'feeds/beta-v2.json').read_text())
    contract.validate(v2)
    prior_path = root/'feeds/beta-v3.json'
    previous = json.loads(prior_path.read_text()) if prior_path.exists() else v2
    reviewed = json.loads((root/'config/madeira-reviewed-v3.json').read_text())
    by_id = {p['projectId']: dict(p) for p in v2['projects']}
    retired = {p['projectId'] for p in previous.get('displayExclusions', [])+v2.get('displayExclusions', [])}
    for row in reviewed:
        ident = row['projectId']
        if not source(row) or ident in by_id:
            raise ValueError('Invalid or duplicate reviewed state identity: '+ident)
        if ident not in retired:
            by_id[ident] = dict(row)
    dutch = by_id.get('COMM2026000109')
    # Preserve future verified work evidence; only clarify the stale generic application label.
    if dutch and dutch['status'] == 'Application listed; decision not provided':
        dutch.update(title='Dutch Bros Coffee — CR 210 W',status='Proposed project; construction permit not verified',
                     projectHorizon='future',
                     schedule='County commercial application under review; construction and opening dates unverified.')
        dutch['locationEvidenceURLs'] = list(dict.fromkeys(dutch.get('locationEvidenceURLs', [])+[
            'https://webapp.sjcfl.us/CSubmitalWeb/Record?ApplNum=2026000109&ApplType=COMM']))
    output = dict(v2, projects=list(by_id.values()), generatedAt=datetime.now(timezone.utc).isoformat())
    output = core.display_policy.apply_output(output, root=root, previous=previous)
    validate(output, previous=v2)
    validate(output, previous=previous)
    if prior_path.exists() and output['revision'] == previous['revision']:
        return previous
    history = root/'feeds/history-v3'
    history.mkdir(parents=True, exist_ok=True)
    if not (history/(previous['revision']+'.json')).exists():
        core.write(history/(previous['revision']+'.json'), previous)
    core.write(history/(output['revision']+'.json'), output)
    core.write(prior_path, output)
    return output


if __name__ == '__main__':
    result = publish()
    print(json.dumps({'pins':len(result['projects']),'revision':result['revision']}))
