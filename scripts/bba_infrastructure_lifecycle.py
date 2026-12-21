#!/usr/bin/env python3
"""Seven-stage official infrastructure discovery, with conservative Beta catalogue publication."""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from bba_daily_evidence import CAPITAL, digest, stamp, write
from bba_long_range_sources import pdf_text
from bba_road_sources import run as road_run

ROOT = Path(__file__).resolve().parents[1]
COUNTIES = ['Baker', 'Clay', 'Duval', 'Flagler', 'Nassau', 'Putnam', 'St. Johns']
NORTH = [c for c in COUNTIES if c != 'Flagler']
TPO = ['Clay', 'Duval', 'Nassau', 'St. Johns']
STAGES = ['need', 'long_range', 'funding', 'engineering', 'bid', 'award', 'construction']
SOURCES = [
    (TPO, 'need', 'https://northfloridatpo.com/planning/lopp'),
    (TPO, 'long_range', 'https://northfloridatpo.com/planning/lrtp'),
    (TPO, 'funding', 'https://northfloridatpo.com/planning/tip'),
    (TPO, 'funding', 'https://cdn.northfloridatpo.com/v1/uploads/TIP-27-31-Adopted-6-11-2026.pdf'),
    (['Flagler'], 'need', 'https://www.r2ctpo.org/planning-studies/volusia-flagler-2050-long-range-transportation-plan/'),
    (['Flagler'], 'long_range', 'https://www.r2ctpo.org/planning-studies/volusia-flagler-2050-long-range-transportation-plan/'),
    (['Flagler'], 'funding', 'https://www.r2ctpo.org/wp-content/uploads/VFTPO-FY-2027-2031-TIP-Final-Adopted-06.24.26-1.pdf'),
    (COUNTIES, 'long_range', 'https://www.fdot.gov/planning/ftp/default.shtm'),
    (COUNTIES, 'funding', 'https://fdotewp1.dot.state.fl.us/FMSupportApps/WorkProgram/WorkProgram.aspx'),
    (NORTH, 'need', 'https://www.fdot.gov/topics/fdot-work-program/district-2-wp-public-hearings'),
    (['Flagler'], 'need', 'https://www.fdot.gov/topics/fdot-work-program/district-5-wp-public-hearings'),
    (NORTH, 'bid', 'https://www.fdot.gov/contracts/district-offices/d2/lettings/dist-letting-project-info.shtm'),
    (['Flagler'], 'bid', 'https://www.fdot.gov/contracts/district-offices/d5/lettings/dist-letting-project-info.shtm'),
    (COUNTIES, 'award', 'https://bidletting.fdot.gov/LettingMain'),
    (COUNTIES, 'construction', 'https://www.fdot.gov/agencyresources/projects.shtm'),
    (COUNTIES, 'engineering', 'https://www.fdot.gov/agencyresources/projects.shtm'),
]
PROCUREMENT = dict(zip(COUNTIES, [
    'https://www.bakercountyfl.org/purchasing.php',
    'https://www.claycountygov.com/government/purchasing/formal-bid-solicitations',
    'https://www.jacksonville.gov/departments/office-of-administrative-services/procurement/jacksonville-area-bidding-opportunities',
    'https://www.flaglercounty.gov/departments/financial-services/purchasing',
    'https://www.nassaucountyfl.com/1442/Procurement',
    'https://www.putnam-fl.com/departments/general-services/procurement/',
    'https://www.sjcfl.us/active-bids/',
]))
SOURCES += [([county], 'bid', url) for county, url in PROCUREMENT.items()]
PID = re.compile(r'(?<![\d-])\d{6}-\d{1,2}(?:-\d{1,2}){0,2}(?![\d-])')
REVIEWED = {'011204', '011223', '011242', '010398', '011357', '010894', '011212', '011210', '011209', '011365', '002742', '010560', '011363'}
DASHBOARD = 'https://maps.coj.net/capitalprojects/'


def download(url):
    response = requests.get(url, timeout=(10, 25), stream=True, headers={'User-Agent': 'BuyerBeAware public infrastructure research'})
    with response:
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_content(65536):
            data.extend(chunk)
            if len(data) > 40_000_000:
                raise ValueError('document size limit')
        return bytes(data), response.url


def evidence(text):
    matches = {}
    for match in PID.finditer(text):
        identifier = match.group()
        excerpt = ' '.join(text[max(0, match.start()-180):match.end()+250].split())
        matches.setdefault(identifier, excerpt)
    return [{'financialProjectID': key, 'excerpt': value} for key, value in matches.items()]


def inspect(source):
    counties, stage, url = source
    result = {'countiesInSourceScope': counties, 'stage': stage, 'sourceURL': url, 'checkedAt': stamp(), 'status': 'unavailable', 'projectEvidence': []}
    try:
        raw, final = download(url)
        if raw.startswith(b'%PDF'):
            text, count = pdf_text(raw)
            result['pages'] = count
        else:
            soup = BeautifulSoup(raw, 'html.parser')
            for tag in soup(['script', 'style', 'nav', 'footer']):
                tag.decompose()
            text = soup.get_text('\n', strip=True)
            result['documentLinks'] = [{'title': a.get_text(' ', strip=True), 'url': urljoin(final, a['href'])} for a in soup.select('a[href]') if re.search(r'award|bid|letting|project|plan|\.pdf', a.get_text(' ', strip=True) + a['href'], re.I)][:100]
        if len(text) < 100 or re.search(r'access denied|verify you are human|just a moment', text[:1000], re.I):
            raise ValueError('no usable public source content')
        result.update(status='checked', resolvedURL=final, sha256=hashlib.sha256(raw).hexdigest(), projectEvidence=evidence(text), evidenceMeaning='Document context only; each project phase and county requires exact official corroboration.')
    except Exception as exc:
        result['error'] = str(exc)[:200]
    return result


def publish_capital(root):
    path = root / 'feeds/planning-roads-v1.json'
    old = json.loads(path.read_text())
    response = requests.get(CAPITAL, params={'f': 'json', 'where': "PROJPHASE='Planning' AND EXCLUDED=0", 'outFields': 'OBJECTID,PROJID,PROJNAME,PROJDESC,PROJPHASE,EXCLUDED', 'returnGeometry': 'false'}, timeout=(10, 25))
    response.raise_for_status()
    payload = response.json()
    if payload.get('error') or payload.get('exceededTransferLimit') or not payload.get('features'):
        raise ValueError('incomplete capital query')
    rows = [feature['attributes'] for feature in payload['features']]
    projects = {row['id']: row for row in old['projects']}
    added = []
    for identifier in sorted(REVIEWED):
        matches = [row for row in rows if row['PROJID'] == identifier]
        if len(matches) != 1:
            continue
        row = matches[0]
        title, scope = row['PROJNAME'].strip(), row['PROJDESC'].strip()
        if row['PROJPHASE'] != 'Planning' or row['EXCLUDED'] != 0 or not title or not 20 <= len(scope) <= 5500:
            continue
        key = 'FL-12031:coj-capital:' + identifier + ':planning'
        if key not in projects:
            added.append(key)
        projects[key] = {'id': key, 'title': title, 'summary': scope + ' Official Jacksonville capital project ' + identifier + ', currently in planning. No confirmed physical work dates or route geometry.', 'status': 'Planning', 'county': 'Duval', 'sourceURL': DASHBOARD, 'checkedAt': stamp(), 'start': None, 'completion': None, 'aliases': [title, identifier], 'documents': [{'title': 'City capital project ' + identifier, 'url': DASHBOARD}], 'mapURL': None, 'publicationAllowed': False}
    old.update(projects=list(projects.values()), generatedAt=stamp(), sourceSHA256=hashlib.sha256(response.content).hexdigest())
    old['revision'] = digest(old['projects'])
    if len(projects) > 500 or len(json.dumps(old)) > 1_900_000:
        raise ValueError('catalogue consumer limits exceeded')
    write(path, old)
    return {'status': 'checked', 'added': added, 'catalogueCount': len(projects)}


def main():
    # PDF extraction uses a process alarm; run it on the main thread.
    sources = [inspect(source) for source in SOURCES]
    roads = road_run(root=ROOT, max_details=500, county_scope={'baker', 'clay', 'duval', 'flagler', 'nassau', 'putnam', 'stjohns'})
    coverage = {county: {stage: {'checked': sum(s['status'] == 'checked' for s in sources if county in s['countiesInSourceScope'] and stage == s['stage']), 'unavailable': sum(s['status'] != 'checked' for s in sources if county in s['countiesInSourceScope'] and stage == s['stage'])} for stage in STAGES} for county in COUNTIES}
    try:
        publication = publish_capital(ROOT)
    except Exception as exc:
        publication = {'status': 'source_unavailable_retained_previous_catalogue', 'error': str(exc)[:200]}
    report = {'checkedAt': stamp(), 'coverage': coverage, 'sources': sources, 'roadCollectorStatus': roads['status'], 'roadProjectCount': len(roads['projects']), 'betaCatalogue': publication, 'publicationAllowedForUnverifiedLeads': False}
    write(ROOT / 'research-output/infrastructure-lifecycle.review.json', report)
    print(json.dumps({'coverage': coverage, 'roadProjectCount': len(roads['projects']), 'betaCatalogue': publication}, indent=2))


if __name__ == '__main__':
    main()
