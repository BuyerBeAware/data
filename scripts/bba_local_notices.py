"""Supplement portal searches with municipal records and published legal notices."""
from datetime import datetime, timedelta
import re
from urllib.parse import urljoin, urlsplit

from bba_planning_review import categories

PRESS = "https://bakercountypress.com/wp-json/wp/v2/media?mime_type=application/pdf&per_page=100&_fields=date,source_url"
TOPIC = re.compile(r"manufacturing facility|groundbreaking|redevelopment|new facility|improvements?|renovation|expansion|upgrades?|construction|trail|boat ramp|design|project|dredging|repairs?|rezoning|public hearing|development order|special use|variance|land use|subdivision|bid opening|invitation to bid", re.I)


def notice_documents(data, now):
    cutoff = (now - timedelta(days=65)).date().isoformat()
    links = {}
    for item in data:
        url = item.get("source_url", "")
        parts = urlsplit(url)
        if item.get("date", "")[:10] < cutoff or not re.fullmatch(
            r"https://bakercountypress\.com/wp-content/uploads/20\d\d/\d\d/[\w.-]+\.pdf", url, re.I
        ):
            continue
        if re.search(r"rez|lua|zoning|ordinance|special.use|subdivision|variance|land.use|hearing|annex|rf[pq]|[_-]bid|/bid|itb|solicitation|propos|lease|concession|project|construction|planning", parts.path, re.I):
            links[url] = None
    return list(links)[:16]


def local_items(url, soup, now):
    host = urlsplit(url).hostname
    items = {}
    if host == "www.palmcoast.gov" and urlsplit(url).path == "/procurement":
        for label in soup.find_all("strong", string=re.compile("^Due:")):
            container = label.find_parent("div")
            if not container or not container.parent or not container.parent.parent:
                continue
            card = container.parent.parent
            text = " ".join(card.stripped_strings)
            match = re.fullmatch(r"(.+?) Issued: .*? Due: (\d+/\d+/\d{4} \d+:\d+ [AP]M) Details", text)
            if match:
                try:
                    due = datetime.strptime(match[2], "%m/%d/%Y %I:%M %p")
                except ValueError:
                    continue
                if due > now.replace(tzinfo=None):
                    items[match[1]] = dict(title=match[1], dueEastern=match[2], source=url)
    for a in soup.select("a[href]"):
        link = urlsplit(urljoin(url, a["href"]))
        if link.scheme != "https" or link.netloc != host or link.fragment:
            continue
        title = a.get_text(" ", strip=True)
        if host == "www.palmcoast.gov" and re.fullmatch(r"/+pcprogress/[^/]+/[^/]+", link.path):
            title = link.path.split("/")[-1].replace("-", " ")
        elif host == "www.thecountyinsider.com" and re.fullmatch(r"/home/[^/]+", link.path) and TOPIC.search(title):
            pass
        elif host == "www.flaglercounty.gov" and link.path.startswith("/News-articles/") and TOPIC.search(title):
            title = title.split(" Published on ", 1)[0]
        else:
            continue
        items[link.geturl()] = dict(title=title, source=link.geturl())
    if host == "www.flaglercounty.gov" and "/Find-a-Park/" in url:
        if TOPIC.search(soup.get_text(" ", strip=True)):
            items[url] = dict(title=soup.title.get_text(strip=True) if soup.title else "Park update", source=url)
    return [dict(item, categoryHints=categories(item["title"]), publicationAllowed=False)
            for item in items.values()]


def agenda_links(url, soup):
    if urlsplit(url).hostname != "www.cityofmacclenny.com":
        return []
    links = (urljoin(url, a["href"]) for a in soup.select("a[href]"))
    return list(dict.fromkeys(link for link in links if re.fullmatch(
        r"https://www.cityofmacclenny.com/AgendaCenter/ViewFile/(?:Agenda|Minutes)/_\d+-\d+", link)))[:4]


def document_signals(text):
    return dict(topics=sorted({m.group().lower() for m in TOPIC.finditer(text)}),
                ordinances=sorted(set(re.findall(r"(?i)ordinance\s+(?:no\.?\s*)?\d{2,4}-\d+", text))),
                parcels=sorted(set(re.findall(r"\b\d{2}-\dS-\d{2}-\d{4}-\d{4}-\d{4}\b", text))),
                categoryHints=categories(text), publicationAllowed=False)
