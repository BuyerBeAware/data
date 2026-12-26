"""Retry transient public-source failures and preserve their verified snapshots."""
import hashlib
import json
import time
from datetime import datetime, timedelta

import requests


def is_outage(error):
    if isinstance(error, requests.exceptions.SSLError):
        return False
    if isinstance(error, (requests.exceptions.Timeout, requests.exceptions.ConnectionError,
                          requests.exceptions.RetryError)):
        return True
    return (isinstance(error, requests.exceptions.HTTPError) and error.response is not None
            and error.response.status_code in {429, 500, 502, 503, 504})


def collect_source(name, collector, checked, state_dir, sleep=time.sleep):
    key = hashlib.sha256(name.encode()).hexdigest()
    path = state_dir / (key + '.json') if state_dir is not None else None
    prior = json.loads(path.read_text()) if path is not None and path.exists() else {}

    def save(value):
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix('.tmp')
            temp.write_text(json.dumps(value, allow_nan=False))
            temp.replace(path)

    for attempt in (1, 2):
        try:
            rows, withheld, source = collector()
        except requests.exceptions.RequestException as error:
            if not is_outage(error):
                raise
            if attempt == 1:
                sleep(3)
                continue
            previous = prior.get('verified')
            since = prior.get('outageSince') or checked
            save(dict(prior, outageSince=since))
            retained = [dict(row, sourceStatusCurrent=False, in_current_snapshot=False, retainedFromOutage=True,
                             publication_eligible=False) for row in (previous or {}).get('rows', [])]
            return retained, [], {
                'source': name, 'status': 'source_outage', 'checkedAt': checked,
                'lastSuccessfulCheck': (previous or {}).get('checkedAt'),
                'outageSince': since, 'attempts': attempt, 'retainedRecords': len(retained),
                'escalate': datetime.fromisoformat(checked) - datetime.fromisoformat(since) >= timedelta(hours=48),
                'error': str(error)[:400], 'coverageComplete': False,
            }
        if source.get('status') != 'stale_snapshot':
            save({'verified': {'checkedAt': checked, 'rows': rows}})
        else:
            save({k: v for k, v in prior.items() if k != 'outageSince'})
        return rows, withheld, dict(source, attempts=attempt)
