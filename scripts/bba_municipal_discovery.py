"""Discover municipal planning cases and permit access gaps for independent review."""
import json
import re
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from pypdf import PdfReader

from bba_planning_review import review, TOPICS
from bba_county_discovery import ROOT, session, rss_leads

BOARD = re.compile(r'planning.{0,12}zoning|historic architectural|corridor review|development review', re.I)
CASE = re.compile(r'\b(?:PZB|HARB|CRC|DRC|PZ|VAR|REZ|CU)[ -]?\d{4}[- ]\d{2,6}\b', re.I)
ADDRESS = re.compile(r'\b\d{1,5}\s+(?:[NSEW]\.?\s+)?[A-Za-z0-9][A-Za-z0-9 .\'-]{1,45}\s+(?:Street|St\.?|Road|Rd\.?|Avenue|Ave\.?|Drive|Dr\.?|Lane|Ln\.?|Boulevard|Blvd\.?|Court|Ct\.?|Way)\b', re.I)


def agenda_links(html, url, year):
    links = {}
    for anchor in BeautifulSoup(html, 'html.parser').select('a[href]'):
        label = anchor.get('aria-label', '')
        href = urljoin(url, anchor['href'])
        if not BOARD.search(label) or not re.search(r'\b(?:' + str(year) + '|' + str(year - 1) + r')\b', label):
            continue
        if '/agendacenter/viewfile/agenda/' not in href.lower() or urlsplit(href).netloc != urlsplit(url).netloc:
            continue
        key = href.split('?')[0]
        if key not in links or 'html=true' in href:
            links[key] = (href, label)
    return list(links.values())


def civicclerk_links(client, config, year):
    """Enumerate the public CivicClerk event list and agenda files, following its cursor."""
    base = config['api']
    categories = json.dumps(config['category_ids'], separators=(',', ':'))
    cursor = 0
    seen = set()
    links = []
    while True:
        path = (f"/Events/GetEventsList(fromDate='{year}-01-01',toDate='{year}-12-31',"
                f"categoryIds={categories},skip=0,sortDescending=true,cursorId={cursor})")
        response = client.get(base + path, timeout=25)
        response.raise_for_status()
        data = response.json()
        for event in data['items']:
            for item in event.get('publishedFiles', []):
                if item['type'] == 'Agenda':
                    url = base + f"/Meetings/GetMeetingFileStream(fileId={item['fileId']},plainText=false)"
                    minutes = next((f['fileId'] for f in event.get('publishedFiles', []) if f['type'] == 'Minutes'), None)
                    label = event['eventDate'] + ' ' + event['categoryName']
                    if minutes:
                        label += ' | ' + base + f"/Meetings/GetMeetingFileStream(fileId={minutes},plainText=false)"
                    links.append((url, label))
        if not data['hasMore']:
            return links
        cursor = data['items'][-1]['id']
        if cursor in seen:
            raise ValueError('Repeated CivicClerk cursor')
        seen.add(cursor)


def extract_document(response):
    if response.content.startswith(b'%PDF'):
        return '\n'.join(page.extract_text() or '' for page in PdfReader(BytesIO(response.content)).pages)
    soup = BeautifulSoup(response.content, 'html.parser')
    for tag in soup(['nav', 'script', 'style', 'footer', 'header']):
        tag.decompose()
    return soup.get_text('\n', strip=True)


def cases(text, url, city, label):
    matches = list(CASE.finditer(text))
    rows = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        excerpt = ' '.join(text[match.start():end].split())[:1500]
        rows.append({
            'municipality': city['name'], 'county_id': city['county_id'],
            'case_number': match.group(), 'source_url': url, 'meeting': label,
            'excerpt': excerpt, 'addresses': list(dict.fromkeys(ADDRESS.findall(excerpt[len(match.group()):]))),
            'publication_eligible': False, 'status': 'planning agenda observation; verify decision and permit'
        })
    return rows


def normalized(value):
    return re.sub(r'[^a-z0-9]', '', value.lower())


def run(city, client, feed, year):
    report = {'municipality': city['name'], 'county_id': city['county_id'],
              'permit_access': city['permit_access'], 'permit_source': city['permit_url'],
              'permit_register_status': 'unsearched', 'documents': [], 'cases': [],
              'lead_matches': [], 'publication_eligible': False}
    try:
        response = client.get(city['permit_url'], timeout=25)
        response.raise_for_status()
        page = BeautifulSoup(response.content, 'html.parser')
        report['permit_register_status'] = 'public instructions found; ' + city['permit_access'] + ' requires separate record retrieval'
        report['permit_links'] = [
            urljoin(city['permit_url'], a['href']) for a in page.select('a[href]')
            if re.search(r'guest access|login|registration|permit self service', a.get_text(' ', strip=True) + ' ' + a['href'], re.I)
        ][:20]
    except Exception as exc:
        report['permit_register_status'] = 'source unavailable: ' + str(exc)[:250]
    try:
        response = client.get(city['agenda_url'], timeout=25)
        response.raise_for_status()
        links = agenda_links(response.text, city['agenda_url'], year)
        report['agenda_index_status'] = 'listing found' if links else 'no recent matching documents; coverage incomplete'
    except Exception as exc:
        report['agenda_index_status'] = 'unavailable: ' + str(exc)[:250]
        links = []
    if city.get('civicclerk'):
        report['civicclerk_years'] = {}
        for cycle in (year, year - 1):
            try:
                current_links = civicclerk_links(client, city['civicclerk'], cycle)
                report['civicclerk_years'][cycle] = 'listing retrieved'
                links.extend(current_links)
            except Exception as exc:
                report['civicclerk_years'][cycle] = 'failed: ' + str(exc)[:250]
    for url, label in dict(links).items():
        try:
            response = client.get(url, timeout=35)
            response.raise_for_status()
            text = extract_document(response)
            label, _, minutes_url = label.partition(' | https://')
            records = cases(text, url, city, label)
            for record in records:
                record['minutes_url'] = 'https://' + minutes_url if minutes_url else None
            report['documents'].append({'url': url, 'meeting': label, 'case_count': len(records), 'status': 'read' if text.strip() else 'no extractable text'})
            report['cases'].extend(records)
            for term in city['lead_terms']:
                match = re.search(re.escape(term), text, re.I)
                if match:
                    report['lead_matches'].append({'term': term, 'url': url, 'excerpt': ' '.join(text[max(0, match.start()-180):match.end()+220].split())})
        except Exception as exc:
            report['documents'].append({'url': url, 'status': 'failed', 'error': str(exc)[:250]})
    report['indexed_leads'] = []
    report['index_checks'] = []
    for domain in city.get('search_domains', []):
        for topic in ['planning zoning development permits', *TOPICS, *city['lead_terms']]:
            query = f'site:{domain} "{city["name"]}" {topic}'
            try:
                leads = rss_leads(client, {'id': city['county_id']}, query, 'municipal-index')
                report['indexed_leads'].extend(leads)
                report['index_checks'].append({'query': query, 'status': 'index only', 'count': len(leads)})
            except Exception as exc:
                report['index_checks'].append({'query': query, 'status': 'failed', 'error': str(exc)[:250]})
    for row in report['cases']:
        keys = [normalized(row['case_number'])] + [normalized(a) for a in row['addresses']]
        row['possible_beta_matches'] = [
            p.get('projectId') for p in feed if any(key and key in normalized(str(p.get('projectId','')) + ' ' + p.get('title','')) for key in keys)
        ]
    report['agenda_documents_deferred'] = 0
    return report


def main():
    config = json.loads((ROOT/'config/municipalities.json').read_text())
    feed = json.loads((ROOT/'feeds/beta.json').read_text())['projects']
    now = datetime.now(timezone.utc)
    client = session()
    out = ROOT/'research-output/municipal-discovery'
    out.mkdir(parents=True, exist_ok=True)
    for city in config:
        report = run(city, client, feed, now.year)
        report['planning_review'] = review(report['cases'], json.loads((ROOT/'projects.json').read_text()), city['id'])
        (out/(city['id']+'.json')).write_text(json.dumps(report, indent=2)+'\n')
        print(city['name'], len(report['documents']), 'documents,', len(report['cases']), 'cases,', len(report['lead_matches']), 'lead matches', flush=True)


if __name__ == '__main__':
    main()
