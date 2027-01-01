"""Collect public procurement leads without inferring firm roles or map locations."""

import argparse
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
from bba_local_notices import PRESS, notice_documents, local_items, agenda_links, document_signals
from bba_planning_review import EARLY_TOPICS, categories
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from pypdf.errors import DependencyError, PyPdfError

from bba_infrastructure_lifecycle import SOURCES, award_rows, download
from bba_long_range_sources import pdf_text

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = {
    "board_record": r"\b(?:regular meeting|meeting agenda|meeting minutes|agenda packet|ordinance and resolution index)\b",
    "consultant_selection": r"\b(?:selection results|final selections?|shortlist(?:ed|ing)?)\b",
    "committee_record": r"\bJPAC (?:agenda|package|minutes)\b",
    "meeting_attendance": r"sign.in|attendance sheet|attendee list",
    "responses": r"bid tabulation|bid opening|proposal register",
    "recommended_selection": r"intent to award|intended award|rank order|recommendation of award|request to award|award recommendation",
    "award": r"notice of award|award notice|awarded to|approval of award",
    "contract": r"executed contract|notice to proceed",
    "solicitation": r"accepting (?:bids|proposals)|lease and operate|concession(?:aire| stand| agreement)|pre[- ]proposal|advertisement for bid|invitation to bid|\bbid no\.|request for (?:qualifications|proposals)|\b(?:RFQ|RFP|ITB)\b",
}


def board_documents(url, soup):
    """Use the clerk's dated minutes links in newest-first index order."""
    base = urlsplit(url)
    if base.hostname != "stjohnsclerk.com" or base.path != "/board-records/agendas/":
        return []
    links = {}
    for anchor in soup.select("a[href]"):
        target = urljoin(url, anchor["href"])
        document = urlsplit(target)
        if document.scheme == "https" and document.hostname == base.hostname and re.fullmatch(
            r"/wp-content/uploads/20[0-9]{2}/[0-9]{2}/[0-9]{6}mrbcc\.pdf", document.path, re.I
        ):
            links.setdefault(target, None)
    return list(links)[:3]


def early_leads(items, now=None):
    """Queue site leads only. Procurement stages never prove work or an award."""
    now = now or datetime.now(timezone.utc)
    found = {}
    for title, due in items:
        title = " ".join(title.split())
        if title == "RFP, RFQ and Bid Lists Document" or not 12 <= len(title) <= 600 or re.search(
            r"\b(withdrawn|denied|cancell?ed|expired|closed|awarded|terminated|rejected)\b", title, re.I
        ):
            continue
        if not due and not (re.search(EVIDENCE["solicitation"], title, re.I)
                            or re.search(r"\b(pre[- ]bid|operator sought|lease opportunity)\b", title, re.I)):
            continue
        if due:
            try:
                end = datetime.strptime(due, "%m-%d-%Y %I:%M %p").replace(tzinfo=ZoneInfo("America/New_York"))
            except ValueError:
                continue
            if end <= now:
                continue
        found[title] = dict(title=title, response_due_local=due, categoryHints=categories(title),
                            stageHint="Pre-Planning", publicationAllowed=False)
    return list(found.values())


INDEX = "https://www.floridabids.org/data/bids.json"
EASTERN = ZoneInfo("America/New_York")


def indexed_bids(county, data, now):
    """Secondary index of public portals. Keep source failures visible and require primary review."""
    matches = [s for s in data["meta"]["sources"] if s.get("county") == county]
    coverage = [{"agency": s.get("agency"), "status": s.get("status")} for s in matches]
    items = []
    for row in data["bids"]:
        if row.get("county") != county or row.get("status") not in ("Open", "Active"):
            continue
        due = row.get("due") or ""
        title = row.get("title") or ""
        if not due or re.search(r"\b(withdrawn|denied|cancell?ed|expired|closed|awarded)\b", title, re.I):
            continue
        try:
            cutoff = datetime.fromisoformat(due.replace("Z", "+00:00"))
        except ValueError:
            continue
        if len(due) == 10:
            if cutoff.date() < now.astimezone(EASTERN).date():
                continue
        elif (cutoff if cutoff.tzinfo else cutoff.replace(tzinfo=EASTERN)) <= now:
            continue
        url = row.get("bid_url") or ""
        if not url.startswith("https://"):
            continue
        items.append(dict(title=title, source=url, reference=row.get("number"), due=due,
                          categoryHints=categories(title), publicationAllowed=False))
    return dict(source=INDEX, updated=data["meta"].get("updated_iso"), coverage=coverage,
                status="review" if items else "no_extractable_leads", notices=items)


def index_review(county):
    try:
        raw, _ = download(INDEX)
        return indexed_bids(county, json.loads(raw), datetime.now(timezone.utc))
    except (requests.RequestException, ValueError, KeyError, TypeError, TimeoutError) as exc:
        return dict(source=INDEX, status="source_unavailable", error=type(exc).__name__)


def early_news(county):
    from bba_county_discovery import rss_leads
    results = []
    with requests.Session() as session:
        for topic in EARLY_TOPICS:
            query = f'"{county} County" Florida {topic} when:45d'
            try:
                rows = rss_leads(session, {"id": county}, query, "news")
                results.extend(r for r in rows if early_leads([(r["title"], None)]))
            except (requests.RequestException, ET.ParseError, ValueError) as exc:
                results.append(dict(query=query, status="source_unavailable", error=type(exc).__name__))
    return results


def scan(url, html, firms):
    soup = BeautifulSoup(html, "html.parser")
    for element in soup.select("script, style, nav, header, footer"):
        element.decompose()

    rows = []
    for row in soup.select("tr:has(td.number):has(td.title)"):
        rows.append({
            "reference": row.select_one(".number").get_text(" ", strip=True),
            "title": row.select_one(".title").get_text(" ", strip=True),
            "response_due_local": row.select_one(".duedate").get_text(" ", strip=True)
            if row.select_one(".duedate") else None,
        })

    links = {}
    for anchor in soup.select("a[href]"):
        title = anchor.get_text(" ", strip=True)
        target = urljoin(url, anchor["href"])
        if urlsplit(target).scheme != "https" or not title:
            continue
        types = [stage for stage, pattern in EVIDENCE.items() if re.search(pattern, title, re.I)]
        if types:
            links[target, title] = {"title": title, "url": target, "document_types": types}

    early = early_leads(
        [(r["title"], r["response_due_local"]) for r in rows] +
        [(node.get_text(" ", strip=True), None) for node in soup.select(
            "article p, p, li, h1, h2, h3, a[href], tr:not(:has(td.number))"
        ) if not node.find_parent("tr")])
    board_links = board_documents(url, soup) + agenda_links(url, soup)
    local = local_items(url, soup, datetime.now(EASTERN))
    dated_awards = award_rows(soup)
    visible_text = " ".join(soup.stripped_strings)
    mentions = firm_mentions(visible_text, firms)
    document_terms = evidence_types(visible_text)
    parsed_url = urlsplit(url)
    if parsed_url.path.startswith(("/events/", "/agendapublic/")) or (
        parsed_url.hostname == "clay.primegov.com" and parsed_url.path == "/Portal/Meeting"
    ):
        # An item on a meeting agenda is evidence for review. It can be tabled,
        # rejected or amended, so text cues alone never verify an award.
        board_cues = review_lines(
            element.get_text(" ", strip=True) for element in soup.select("p, li, h2, h3, td")
        )
    else:
        board_cues = []
    return {
        "source": url,
        "status": "leads_found" if local or early or rows or links or mentions or dated_awards or board_cues or board_links else "no_extractable_leads",
        "local_projects_for_review": local,
        "solicitation_rows": rows,
        "pre_planning_for_review": early,
        "dated_award_rows": dated_awards,
        "evidence_links": list(links.values()),
        "firm_mentions_for_review": mentions,
        "board_items_for_review": board_cues,
        "board_document_urls": board_links,
        "document_type_cues": document_terms,
    }


def evidence_types(text):
    return [stage for stage, pattern in EVIDENCE.items() if re.search(pattern, text, re.I)]


def firm_mentions(text, firms):
    return [firm for firm in firms if re.search(rf"(?<!\w){re.escape(firm)}(?!\w)", text, re.I)]


def review_lines(lines):
    stages = {"responses", "recommended_selection", "consultant_selection", "award", "contract", "solicitation"}
    items = {}
    for line in lines:
        normalized = " ".join(line.split())
        if not 30 <= len(normalized) <= 240:
            continue
        cues = stages.intersection(evidence_types(normalized))
        if cues:
            items[normalized] = {"item": normalized, "document_type_cues": sorted(cues)}
        if len(items) >= 60:
            break
    return list(items.values())


def scan_pdf(url, raw, firms):
    text, pages = pdf_text(raw)
    items = review_lines(text.splitlines())
    mentions = firm_mentions(text, firms)
    return {
        "source": url,
        "status": "leads_found" if items or mentions else "no_extractable_leads",
        "pages": pages,
        "board_items_for_review": items,
        "pre_planning_for_review": early_leads((line, None) for line in text.splitlines()),
        "firm_mentions_for_review": mentions,
    }


PUTNAM = "https://apps.putnam-fl.com/bocc/callForBidsViewer/"


def putnam_bardin(firms):
    """Use the public bid viewer's document-list action for the exact RFQ."""
    try:
        response = requests.post(
            urljoin(PUTNAM, "main.php?request=AJAXCALLS&type=ViewBids"),
            data={"BidID": "355", "BidNum": "27-03"}, timeout=(8, 20),
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.content, "html.parser")
        heading = soup.select_one(".modal-title")
        if not heading or heading.get_text(strip=True) != "Bid Documents for Bid 27-03":
            return {"status": "document_list_unverified"}
        documents = []
        for row in soup.select("tr:has(#DMSDocID):has(#documentName)"):
            identifier = row.select_one("#DMSDocID").get_text(strip=True)
            title = row.select_one("#documentName").get_text(strip=True)
            label = title.replace("_", " ")
            documents.append({
                "title": title,
                "document_id": identifier,
                "document_types": [stage for stage, pattern in EVIDENCE.items()
                                   if re.search(pattern, label, re.I)],
            })
        return {
            "status": "checked",
            "documents": documents,
            "verified_firm_evidence": [{
                "firm": "LJA Engineering",
                "role": "meeting_attendance",
                "source": "https://apps.putnam-fl.com/imagetmp/613282.pdf",
                "verification": "Previously checked against public sign-in sheet",
            }] if any(firm.casefold() == "lja engineering" for firm in firms)
                and any(doc["document_id"] == "613282" for doc in documents) else [],
        }
    except requests.RequestException as error:
        return {"status": "document_list_unavailable", "error": type(error).__name__}


FLAGLER_PORTAL = "https://flaglercofl.portal.civicclerk.com/"
FLAGLER_EVENTS = "https://flaglercofl.api.civicclerk.com/v1/Events"


def flagler_board_index():
    response = requests.get(FLAGLER_EVENTS, params={
        "$orderby": "eventDate desc",
        "$filter": "categoryName eq 'Board of County Commissioners' and isPublished eq 'Published'",
        "$top": 6,
    }, timeout=(8, 20))
    response.raise_for_status()
    events = []
    for event in response.json()["value"]:
        documents = [
            {"title": item["name"], "kind": item["type"]}
            for item in event.get("publishedFiles", []) or []
            if item.get("name") and item.get("type") in {"Agenda", "Agenda Packet", "Minutes"}
        ]
        if documents:
            events.append({
                "title": event["eventName"],
                "date": event["eventDate"],
                "url": urljoin(FLAGLER_PORTAL, f"event/{event['id']}"),
                "published_documents": documents,
            })
    return {"source": FLAGLER_PORTAL, "resolved_api": response.url,
            "status": "leads_found" if events else "no_extractable_leads", "board_document_index": events}


CLAY_PORTAL = "https://clay.primegov.com/public/portal?fromiframe=true"
CLAY_ARCHIVE = "https://clay.primegov.com/api/v2/PublicPortal/ListArchivedMeetings"


def clay_board_archive(firms):
    now = datetime.now(timezone.utc)
    meetings = []
    for year in ([now.year, now.year - 1] if now.month == 1 else [now.year]):
        response = requests.get(CLAY_ARCHIVE, params={"year": year}, timeout=(8, 20))
        response.raise_for_status()
        rows = response.json()
        if not isinstance(rows, list):
            raise ValueError("unexpected Clay archive response")
        meetings.extend(
            row for row in rows if isinstance(row, dict)
            and str(row.get("title", "")).startswith("Board of County Commissioners")
            and row.get("documentList")
        )

    meetings.sort(key=lambda row: row.get("dateTime") or "", reverse=True)
    reviews = []
    for meeting in meetings[:4]:
        documents = []
        for document in meeting["documentList"]:
            template_id = document.get("templateId")
            if not isinstance(template_id, int) or document.get("publishStatus") != 1:
                continue
            kind = document.get("templateName")
            output_type = document.get("compileOutputType")
            if kind in {"HTML Packet", "HTML Agenda"} and output_type == 3:
                path = f"/Portal/Meeting?meetingTemplateId={template_id}"
            elif kind == "Minutes" and output_type == 1:
                path = f"/Public/CompiledDocument?meetingTemplateId={template_id}&compileOutputType=1"
            else:
                continue
            documents.append({"kind": kind, **collect(urljoin(CLAY_PORTAL, path), firms)})
        if documents:
            reviews.append({"title": meeting["title"], "date": meeting.get("dateTime"),
                            "documents": documents})
    return {"source": CLAY_PORTAL, "status": "leads_found" if reviews else "no_extractable_leads",
            "board_document_reviews": reviews}


BAKER_LEGALS = "https://bakercountypress.com/category/legals/"


def baker_notice_index(firms):
    raw, resolved = download(BAKER_LEGALS)
    soup = BeautifulSoup(raw, "html.parser")
    urls = {}
    for anchor in soup.select("a[href]"):
        url = urlsplit(urljoin(resolved, anchor["href"]))
        if url.scheme == "https" and url.hostname == "bakercountypress.com" and re.fullmatch(
            r"/20[0-9]{2}/[0-9]{2}/[0-9-]+-public-notices/", url.path
        ):
            urls.setdefault(url._replace(query="", fragment="").geturl(), None)
    issues = []
    for url in list(urls)[:3]:
        try:
            body, source = download(url)
            article = BeautifulSoup(body, "html.parser").select_one("article .entry-content, .entry-content")
            if article is None:
                issues.append({"source": source, "status": "no_extractable_leads"})
                continue
            text = " ".join(article.stripped_strings)
            items = review_lines(p.get_text(" ", strip=True) for p in article.select("p, h2, h3"))
            issues.append({"source": source, "status": "leads_found" if items else "no_extractable_leads",
                           "notice_items_for_review": items, "firm_mentions_for_review": firm_mentions(text, firms)})
        except (requests.RequestException, ValueError) as error:
            issues.append({"source": url, "status": "source_unavailable", "error": type(error).__name__})
    return {"source": resolved, "status": "leads_found" if urls else "no_extractable_leads",
            "notice_issues_for_review": issues}


def local_download(url):
    if urlsplit(url).hostname not in ("bakercountypress.com", "www.flaglercounty.gov"):
        return download(url)
    with requests.get(url, timeout=(8, 20), stream=True) as response:
        response.raise_for_status()
        data = bytearray()
        for block in response.iter_content(65536):
            data.extend(block)
            if len(data) > 12_000_000:
                raise ValueError("local notice over size limit")
        return bytes(data), response.url


def collect(url, firms):
    try:
        if url == PRESS:
            raw, _ = local_download(url)
            links = notice_documents(json.loads(raw), datetime.now(EASTERN))
            return dict(source=url, status="leads_found" if links else "no_extractable_leads",
                        document_reviews=[collect(link, firms) for link in links])
        if url == BAKER_LEGALS:
            return baker_notice_index(firms)
        if url == CLAY_PORTAL:
            return clay_board_archive(firms)
        if url == FLAGLER_PORTAL:
            return flagler_board_index()
        raw, resolved = local_download(url)
        if raw.startswith(b"%PDF") and urlsplit(url).hostname in ("bakercountypress.com", "www.cityofmacclenny.com"):
            text, pages = pdf_text(raw)
            signals = document_signals(text)
            return dict(source=resolved, pages=pages, status="leads_found" if signals["topics"] else "manual_review",
                        planning_for_review=signals, firm_mentions_for_review=firm_mentions(text, firms))
        result = scan_pdf(resolved, raw, firms) if raw.startswith(b"%PDF") else scan(resolved, raw, firms)
        if links := result.get("board_document_urls"):
            result["board_document_reviews"] = [collect(link, firms) for link in links]
        if url == PUTNAM:
            result["bardin_27_03"] = putnam_bardin(firms)
        return result
    except (requests.RequestException, ValueError, TimeoutError, KeyError, PyPdfError, DependencyError) as error:
        return {"source": url, "status": "source_unavailable", "error": type(error).__name__}


def main():
    sources = json.loads((ROOT / "config/procurement-sources.json").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--county", choices=sources, required=True)
    parser.add_argument("--firm", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = {
        "county": args.county,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "review_only": True,
        "bid_index_for_review": index_review(args.county),
        "pre_planning_news_for_review": early_news(args.county),
        "sources": [collect(url, args.firm) for url in sources[args.county]],
    }
    regional_award_sources = dict.fromkeys(
        url for counties, stage, url in SOURCES
        if args.county in counties and stage == "award"
    )
    report["regional_award_sources_requiring_county_match"] = [
        collect(url, args.firm) for url in regional_award_sources
    ]
    report["state_consultant_sources_requiring_project_match"] = [
        collect("https://www.fdot.gov/procurement/advertisements.shtm", args.firm)
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    for source in report["sources"]:
        if source["status"] != "leads_found":
            print(f"::warning::{args.county}: {source['status']} at {source['source']}")


if __name__ == "__main__":
    main()
