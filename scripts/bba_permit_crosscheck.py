"""Review-only cross-check for St. Johns commercial permits and mapped applicants."""
import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlencode

from bs4 import BeautifulSoup
from bba_permit_search import Client, ROOT, SearchError, detail, parsed_date, source_url

COUNTY = "https://webapp.sjcfl.us"
CLEARANCE = COUNTY + "/WATSWebX/Clrsht/ClrshtStatus.aspx?"
INSPECTION = COUNTY + "/WATSWebX/Permit/Inspection.aspx?"
COMM = re.compile(r"COMM-?(\d{10})\b", re.I)
CR210_PERMIT = "12608859"
WORK_CODES = {"FND/FT", "SLAB", "LINTEL", "BEAMS", "FRAMNG", "INSULA", "P LNTL", "P R SH"}

def norm_address(value):
    return re.sub(r"[^A-Z0-9]+", " ", (value or "").upper()).strip()

def clearance_link(html, clearance, permit, address):
    soup = BeautifulSoup(html, "html.parser")
    def field(name):
        node = soup.find(id="cphBody_" + name)
        return node.get_text(" ", strip=True) if node else ""
    if field("HyperLinkClrsht") != clearance or field("HyperLinkPermit") != permit:
        raise SearchError("Clearance permit or case identity mismatch")
    if not norm_address(address) or not (
        norm_address(field("LabelAddress")) + " "
    ).startswith(norm_address(address) + " "):
        raise SearchError("Clearance address does not match permit")
    match = COMM.match(field("LabelDevelopment"))
    return "COMM" + match[1] if match else None

def work_observations(html, permit):
    soup = BeautifulSoup(html, "html.parser")
    table = soup.select_one("#cphBody_gvInspection")
    if not re.search(r"\bPermit\s*#\s*" + re.escape(permit) + r"\b", soup.get_text(" ", strip=True)):
        raise SearchError("Inspection permit identity mismatch")
    if table is None:
        raise SearchError("Inspection table unavailable")
    observations = set()
    for row in table.select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in row.find_all("td", recursive=False)]
        if len(cells) < 7 or not cells[0].startswith(permit + "-"):
            continue
        code = cells[1].rstrip(".")
        if code in WORK_CODES and cells[6] == "Approv" and cells[5]:
            observations.add((parsed_date(cells[5]), code))
    return [dict(date=day, inspectionCode=code) for day, code in sorted(observations)]

def check_permit(client, number, map_ids, research_ids):
    permit_url = source_url(number)
    html, _ = client.read(permit_url)
    permit = detail(html, number)
    if not permit["permitIssuedDate"] or not norm_address(permit["address"]):
        raise SearchError("Permit issue date or site address unavailable")
    clearance = permit["clearanceSheet"]
    application = None
    sources = [permit_url]
    if clearance:
        if not re.fullmatch(r"C\d{4}-\d{6}(?:\*\d{3})?", clearance):
            raise SearchError("Unrecognized clearance ID")
        clearance_url = CLEARANCE + urlencode({"Clrsht": clearance})
        page, _ = client.read(clearance_url)
        application = clearance_link(page, clearance, number, permit["address"])
        sources.append(clearance_url)
    inspection_url = INSPECTION + urlencode({"PermitNo": number, "PopUp": "1"})
    inspection_error = None
    try:
        page, _ = client.read(inspection_url)
        observations = work_observations(page, number)
        sources.append(inspection_url)
    except (ValueError, OSError) as exc:
        observations = []
        inspection_error = str(exc)[:180]
    exact_ids = {f"SJC-BP-{number}"}
    if application:
        exact_ids.add(application)
    map_matches = sorted(exact_ids & map_ids)
    research_matches = sorted(exact_ids & research_ids)
    if not map_matches:
        finding = "issued-permit-missing-from-map-feed"
    else:
        finding = "exact-map-feed-match"
    return dict(
        permitNumber=number, commercialApplicationID=application, clearanceSheet=clearance or None,
        title=permit["title"], address=permit["address"], permitIssuedDate=permit["permitIssuedDate"],
        finding=finding, mapMatches=map_matches, researchMatches=research_matches,
        approvedWorkInspections=observations, inspectionError=inspection_error, sourceURLs=sources,
        followup="Verify exact parcel and current phase before any map change",
        publicationAllowed=False,
    )

def comm_timing_candidates(feed):
    for p in feed["projects"]:
        match = COMM.fullmatch(p.get("projectId", ""))
        if not match or p.get("countyID", "FL-12109") != "FL-12109":
            continue
        # Deliberately narrow to the source's unverified application rows. Calendar
        # dates on the planning docket are not evidence of physical work.
        if p.get("status") != "Application listed; decision not provided":
            continue
        if any(re.search(r"\b20\d{2}\b", str(p.get(key, "")))
               for key in ("plannedYear", "projectedStartDate", "projectedCompletionDate")):
            continue
        if p.get("projectHorizon") not in (None, "", "unknown"):
            continue
        yield dict(
            projectId=p["projectId"], title=p.get("title"), finding="map-feed-present-timing-unverified",
            sourceURLs=[COUNTY + "/CSubmitalWeb/Record?" + urlencode({
                "ApplNum": match[1], "ApplType": "COMM",
            })],
            followup="Check exact commercial docket and linked building permits for work evidence",
            publicationAllowed=False,
        )

def audit(intake, feed, client, limit=20):
    map_ids = {p["projectId"] for p in feed["projects"] if p.get("projectId")}
    research_ids = {p["projectId"] for p in feed.get("researchProjects", []) if p.get("projectId")}
    candidates = sorted({r["permitNumber"] for r in intake["records"]
                         if r.get("developmentLead") and r["permitNumber"].startswith("1")})
    permits = list(dict.fromkeys([CR210_PERMIT, *candidates[:limit]]))
    records, errors = [], []
    for number in permits:
        try:
            row = check_permit(client, number, map_ids, research_ids)
            records.append(row)
            if row["inspectionError"]:
                errors.append(dict(permitNumber=number, reason=row["inspectionError"]))
        except (ValueError, OSError) as exc:
            errors.append(dict(permitNumber=number, reason=str(exc)[:180]))
    groups = {}
    for row in records:
        key = row["commercialApplicationID"] or "SJC-BP-" + row["permitNumber"]
        groups.setdefault(key, []).append(row)
    missing_projects = [
        dict(projectId=key, permitNumbers=[row["permitNumber"] for row in linked])
        for key, linked in groups.items() if not any(row["mapMatches"] for row in linked)
    ]
    return dict(
        schemaVersion=1, countyID="FL-12109", status="partial" if errors or intake["status"] != "completed" else "completed",
        feedRevision=feed.get("revision"), permitCandidates=len(candidates),
        recentCandidatesOutsideCheckLimit=len(set(candidates) - set(permits)), permitsChecked=len(records),
        permitFindings=records, missingMapProjects=missing_projects, undatedCommercialApplications=list(comm_timing_candidates(feed)),
        errors=errors, reviewOnly=True, publicationAllowed=False,
    )

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "research-output/permit-search")
    parser.add_argument("--feed", type=Path, default=ROOT / "feeds/beta-v2.json")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    if not 0 <= args.limit <= 30:
        parser.error("Limit must be between 0 and 30")
    intake = json.loads((args.out / "permit-search.review.json").read_text())
    report = audit(intake, json.loads(args.feed.read_text()), Client(), args.limit)
    (args.out / "permit-crosscheck.review.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("status", "permitCandidates", "permitsChecked", "errors")}))
    return 0 if report["status"] == "completed" else 1

if __name__ == "__main__":
    raise SystemExit(main())
