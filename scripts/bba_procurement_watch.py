"""Collect public procurement leads without inferring firm roles or map locations."""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from bba_infrastructure_lifecycle import SOURCES, award_rows, download

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = {
    "committee_record": r"\bJPAC (?:agenda|package|minutes)\b",
    "meeting_attendance": r"sign.in|attendance sheet|attendee list",
    "responses": r"bid tabulation|bid opening|proposal register",
    "recommended_selection": r"intent to award|intended award|rank order|recommendation of award|request to award",
    "award": r"notice of award|award notice|awarded to",
    "contract": r"executed contract|notice to proceed",
    "solicitation": r"invitation to bid|request for (?:qualifications|proposals)|\b(?:RFQ|RFP|ITB)\b",
}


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

    dated_awards = award_rows(soup)
    visible_text = " ".join(soup.stripped_strings)
    mentions = [firm for firm in firms if re.search(rf"(?<!\w){re.escape(firm)}(?!\w)", visible_text, re.I)]
    return {
        "source": url,
        "status": "leads_found" if rows or links or mentions or dated_awards else "no_extractable_leads",
        "solicitation_rows": rows,
        "dated_award_rows": dated_awards,
        "evidence_links": list(links.values()),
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


def collect(url, firms):
    try:
        raw, resolved = download(url)
        result = scan(resolved, raw, firms)
        if url == PUTNAM:
            result["bardin_27_03"] = putnam_bardin(firms)
        return result
    except (requests.RequestException, ValueError) as error:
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
        "sources": [collect(url, args.firm) for url in sources[args.county]],
    }
    regional_award_sources = dict.fromkeys(
        url for counties, stage, url in SOURCES
        if args.county in counties and stage == "award"
    )
    report["regional_award_sources_requiring_county_match"] = [
        collect(url, args.firm) for url in regional_award_sources
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    for source in report["sources"]:
        if source["status"] != "leads_found":
            print(f"::warning::{args.county}: {source['status']} at {source['source']}")


if __name__ == "__main__":
    main()
