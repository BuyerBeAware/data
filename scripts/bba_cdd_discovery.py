"""Read public special-district agenda packets and surface traceable project leads."""
import hashlib
import json
import re
from datetime import datetime, timezone
from io import BytesIO
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from pypdf import PdfReader

from bba_county_discovery import ROOT, session, request_json
from bba_county_datasets import ERP, ERP_FIELDS

DATE = re.compile(r'20\d{2}-\d{2}-\d{2}')
TOPIC = re.compile(r'\b(?:construction|site work|site plan|grading|clearing|infrastructure|permit|traffic signal|commercial parcel|development order|platting|road improvements)\b', re.I)
PERMIT = re.compile(r'\b(?:permit\s*(?:number|no\.?|#)\s*[:#]?\s*)(\d{4,9}(?:-\d{1,4})?)\b', re.I)
PARCEL = re.compile(r'\b\d{6}[- ]\d{4}\b')


def allowed(url, district):
    p = urlsplit(url)
    return p.scheme == 'https' and p.hostname in district['allowed_hosts']


def agenda_links(html, district, year):
    links = {}
    for anchor in BeautifulSoup(html, 'html.parser').select('a[href]'):
        url = urljoin(district['index'], anchor['href'])
        path = unquote(urlsplit(url).path)
        date = DATE.search(path)
        if not allowed(url, district) or not date or not path.lower().endswith('.pdf'):
            continue
        if int(date.group()[:4]) not in (year, year-1) or not re.search(r'agenda|minutes|packet', path, re.I):
            continue
        key = path.rsplit('/', 1)[-1].lower()
        links.setdefault(key, (date.group(), url))
    return sorted(links.values(), reverse=True)


def page_candidates(text, district, url, date, page):
    flat = ' '.join(text.split())
    rows = []
    for term in district['watch_terms']:
        for match in re.finditer(re.escape(term), flat, re.I):
            excerpt = flat[max(0, match.start()-240):match.end()+340]
            if TOPIC.search(excerpt):
                rows.append((term, excerpt))
    for match in PERMIT.finditer(flat):
        rows.append(('permit reference', flat[max(0, match.start()-140):match.end()+200]))
    result = []
    for term, excerpt in rows:
        identity = hashlib.sha256((url+str(page)+excerpt).encode()).hexdigest()[:24]
        result.append({'id': identity, 'district': district['name'], 'county_id': district['county'],
                       'source_url': url, 'document_date': date, 'page': page, 'matched_term': term,
                       'excerpt': excerpt, 'permit_references': PERMIT.findall(excerpt),
                       'parcel_references': PARCEL.findall(excerpt), 'publication_eligible': False,
                       'status': 'district document evidence; verify exact project, agency permit and location'})
    return result


def run(district, client, year):
    report = {'district': district['name'], 'county_id': district['county'], 'index': district['index'],
              'documents': [], 'leads': [], 'publication_eligible': False}
    try:
        res = client.get(district['index'], timeout=25)
        res.raise_for_status()
        links = agenda_links(res.text, district, year)
    except Exception as exc:
        report['index_status'] = 'failed: '+str(exc)[:200]
        links = []
        for url in district.get('fallback_documents', []):
            date = DATE.search(unquote(urlsplit(url).path))
            if allowed(url, district) and date:
                links.append((date.group(), url))
        report['fallback_documents_used'] = len(links)
    else:
        report['index_status'] = 'listed' if links else 'no matching public documents; incomplete coverage'
    report['listed_documents'] = len(links)
    # Read recent documents each run. Explicitly report remaining coverage.
    report['deferred_documents'] = max(0, len(links)-6)
    for date, url in links[:6]:
        try:
            response = client.get(url, timeout=50)
            response.raise_for_status()
            if not allowed(response.url, district) or not response.content.startswith(b'%PDF'):
                raise ValueError('Unexpected document response')
            if len(response.content)>40_000_000:
                raise ValueError('Document exceeds 40 MB')
            reader = PdfReader(BytesIO(response.content))
            count = 0
            leads = []
            for index, page in enumerate(reader.pages, 1):
                text = page.extract_text() or ''
                count += bool(text.strip())
                leads.extend(page_candidates(text, district, url, date, index))
            report['documents'].append({'url': url, 'date': date, 'pages': len(reader.pages),
                                        'text_pages': count, 'candidate_count': len(leads), 'status': 'read'})
            report['leads'].extend(leads)
        except Exception as exc:
            report['documents'].append({'url':url, 'date':date, 'status':'failed', 'error':str(exc)[:200]})
    report['leads'] = list({row['id']: row for row in report['leads']}.values())
    report['environmental_permits'] = []
    report['environmental_checks'] = []
    # Explicit district permit families plus permit references discovered in packets.
    families = set(district.get('environmental_permit_ids', []))
    for row in report['leads']:
        for ref in row['permit_references']:
            if '-' in ref:
                families.add(int(ref.split('-')[0]))
    for family in sorted(families)[:20]:
        try:
            data = request_json(client, ERP+'/query', {
                'f':'json', 'where':f'OFFCL_PRMT_ID={family}',
                'outFields': ERP_FIELDS, 'returnGeometry':'false'
            })
            records = [f['attributes'] for f in data['features'] if f['attributes'].get('COUNTY') == 'St. Johns']
            unique = {(r['OFFCL_PRMT_ID'], r['SEQ_NO']): r for r in records}
            report['environmental_permits'].extend(unique.values())
            report['environmental_checks'].append({'family':family,'status':'checked','count':len(unique),'source':ERP})
        except Exception as exc:
            report['environmental_checks'].append({'family':family,'status':'failed','error':str(exc)[:200]})
    return report


def main():
    year = datetime.now(timezone.utc).year
    out = ROOT/'research-output/cdd-discovery'
    out.mkdir(parents=True, exist_ok=True)
    client = session()
    for district in json.loads((ROOT/'config/cdd-sources.json').read_text()):
        report = run(district, client, year)
        (out/(district['id']+'.json')).write_text(json.dumps(report, indent=2)+'\n')
        print(district['name'], len(report['documents']), 'documents', len(report['leads']), 'review leads', flush=True)


if __name__ == '__main__':
    main()
