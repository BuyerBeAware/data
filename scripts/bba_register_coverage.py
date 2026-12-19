"""Compare all observed St. Johns development applications with map channels."""
import json
import re
from pathlib import Path

from bba_display_policy import disposition

ROOT = Path(__file__).resolve().parents[1]


def clearance_review(client, row, reference):
    from bs4 import BeautifulSoup
    from bba_permit_crosscheck import CLEARANCE, check_permit
    from urllib.parse import urlencode

    match = re.fullmatch(r'C(\d{4})-(\d{1,6})(\*\d{3})?', reference)
    if not match:
        raise ValueError('Invalid clearance reference')
    year, number, suffix = match.groups()
    clearance = f'C{year}-{int(number):06d}{suffix or ""}'
    url = CLEARANCE + urlencode({'Clrsht': clearance})
    html, _ = client.read(url)
    soup = BeautifulSoup(html, 'html.parser')
    def field(name):
        node = soup.find(id='cphBody_' + name)
        return node.get_text(' ', strip=True) if node else ''
    identity = row['record_type'] + '-' + row['record_number']
    if field('HyperLinkClrsht') != clearance or not field('LabelDevelopment').startswith(identity + ' '):
        raise ValueError('Clearance identity could not be verified')
    permit = field('HyperLinkPermit')
    result = dict(clearanceID=clearance, sourceURL=url, address=field('LabelAddress'),
                  permitNumber=permit if re.fullmatch(r'\d{6,12}', permit) else None,
                  physicalWorkStatus='unknown', publicationAllowed=False)
    if result['permitNumber']:
        try:
            finding = check_permit(client, permit, set(), set())
            if finding['commercialApplicationID'] != identity.replace('-', ''):
                raise ValueError('Linked permit application identity mismatch')
            result['permitEvidence'] = finding
            if finding['approvedWorkInspections']:
                result['physicalWorkStatus'] = 'construction activity documented'
        except (ValueError, OSError) as exc:
            result['permitError'] = str(exc)[:180]
    return result


def audit(records, channels):
    indexes = {}
    for name, data in channels.items():
        rows = data if isinstance(data, list) else data['projects']
        indexes[name] = (
            {row['projectId'] for row in rows},
            {row['projectId']: row.get('disposition') for row in
             (data.get('displayExclusions', []) if isinstance(data, dict) else [])},
        )
    # Related phases are useful leads, but an exact match remains a distinct check.
    links = {}
    for row in records:
        identity = row.get('record_type', '') + row.get('record_number', '')
        for related in row.get('related_records', []):
            match = re.fullmatch(r'([A-Z]+)-(\d{10})', related.get('label', '').strip())
            if match:
                linked = ''.join(match.groups())
                links.setdefault(identity, set()).add(linked)
                links.setdefault(linked, set()).add(identity)
    findings = []
    for row in records:
        number = row.get('record_number', '')
        typ = row.get('record_type', '')
        if not re.fullmatch(r'\d{10}', number) or not re.fullmatch(r'[A-Z]+', typ):
            continue
        identity = typ + number
        coverage = {}
        for name, (ids, exclusions) in indexes.items():
            coverage[name] = ('present' if identity in ids else
                              'excluded:' + str(exclusions[identity]) if identity in exclusions else
                              'missing')
        if all(value == 'present' for value in coverage.values()):
            continue
        terminal = disposition(row.get('status')) or disposition(row.get('title', '').split('(')[-1].rstrip(')'))
        # Completion of a planning application is not completion of the construction.
        findings.append(dict(projectId=identity, title=row['title'],
                             applicationType=typ, sourceURLs=row['source_urls'],
                             observedInCurrentListing=row.get('in_current_snapshot', True),
                             applicationCreated=row.get('application_created'),
                             applicationUpdated=row.get('application_updated'),
                             linkedRecords=row.get('related_records', []),
                             linkedMapIDs={name: sorted(links.get(identity, set()) & ids)
                                           for name, (ids, _) in indexes.items()},
                             clearanceIDs=row.get('clearance_ids', []),
                             clearanceChecks=row.get('clearance_checks', []),
                             channelCoverage=coverage, applicationDisposition=terminal,
                             priority='construction-plan' if typ in {'COMM', 'CGCP', 'MODCP', 'SUBCON'} else 'planning',
                             followup=['Check linked construction permits and inspections',
                                       'Verify parcel and site geometry independently'],
                             physicalWorkStatus='unknown', coordinates=None,
                             reviewOnly=True, publicationAllowed=False))
    return dict(schemaVersion=1, countyID='FL-12109', reviewOnly=True,
                publicationAllowed=False, observedRecords=len(records),
                findings=sorted(findings, key=lambda item: (item['applicationDisposition'] is not None,
                    item['channelCoverage'].get('beta') != 'missing',
                    not item['observedInCurrentListing'], item['priority'] != 'construction-plan', item['projectId'])))


def write_review(records, output, root=ROOT):
    channels = {name: json.loads(path.read_text()) for name, path in {
        'production': root / 'projects.json', 'beta': root / 'feeds/beta-v2.json',
    }.items()}
    report = audit(records, channels)
    output.write_text(json.dumps(report, indent=2) + '\n')
    return report
