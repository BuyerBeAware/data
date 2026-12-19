"""Retain county permit leads and prepare evidence-backed review candidates."""
import json
from functools import lru_cache
import re
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

from bba_permit_crosscheck import INSPECTION, check_permit
from bba_permit_search import Client, parsed_date, source_url
from sjc_permits import Client as ExportClient, PARCEL, PermitError, address_key, parse_export, pin_id

ADDRESS = PARCEL.replace("/Parcel/", "/Address_Sites/")
OUT = Path("research-output/permit-search")


def gis(url, params):
    response = requests.get(url, params={"f": "json", **params}, timeout=(12, 35))
    response.raise_for_status()
    payload = response.json()
    if "error" in payload or payload.get("exceededTransferLimit"):
        raise ValueError("Incomplete county GIS response")
    return payload["features"], response.url


@lru_cache(maxsize=1)
def county_rings():
    from bba_county_discovery import session
    from bba_publish_feed import county_boundary, SJC
    return county_boundary(session(), SJC)


def exact_location(row):
    address = row["address"].upper()
    street_number = re.match(r"^\d+", address)
    if not street_number:
        return None
    from bba_address_location import unique_address_point, current_parcels
    from bba_county_discovery import inside
    features, address_url = gis(ADDRESS, {
        "where": "hsnum=" + street_number[0],
        "outFields": "address,siteid,unit,unit_type",
        "returnGeometry": "true", "outSR": 4326,
    })
    point = unique_address_point(address, features)
    if point is None:
        return None
    if not inside((point['longitude'], point['latitude']), county_rings()):
        return None
    parcels, parcel_url = gis(PARCEL, {
        "geometry": f"{point['longitude']},{point['latitude']}", "geometryType": "esriGeometryPoint",
        "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
        "outFields": "pin", "returnGeometry": "false",
    })
    ids = current_parcels(parcels)
    if not ids:
        return None
    return dict(**point, siteID=point['siteIDs'][0], currentParcelIDs=ids,
                permitParcelID=row["parcel_id"], permitParcelMatches=row["parcel_id"] in ids,
                sourceURLs=[address_url, parcel_url], precision="county-address-point")


def private_work(client, row):
    number = row["permit_id"]
    url = INSPECTION + urlencode({"PermitNo": number, "PopUp": 1})
    html, _ = client.read(url)
    page = BeautifulSoup(html, "html.parser")
    grid = page.select_one("#cphBody_GridViewPP")
    if grid is None:
        return None
    if not re.search(r"Permit\s*#\s*" + number + r"\b", page.get_text(" ", strip=True)):
        raise ValueError("Inspection page identity mismatch")
    work = []
    for tr in grid.select("tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.find_all("td", recursive=False)]
        if len(cells) < 5 or cells[4] != "A" or cells[1] not in {"U/SLAB", "SLAB", "FND/FT", "FRAMNG", "LINTEL", "BEAMS", "INSULA"}:
            continue
        match = re.fullmatch(r"(\d+)-\d+", cells[0])
        if not match:
            continue
        permit = match[1]
        if permit != number:
            linked_html, _ = client.read(source_url(permit))
            detail = BeautifulSoup(linked_html, "html.parser")
            parcel = detail.select_one("#cphBody_txtParcelNo")
            parent = detail.select_one("#cphBody_txtMPermitNo")
            addresses = [item.get("value") or item.get_text(" ", strip=True)
                         for item in detail.select("#cphBody_txtPrjAddr, #cphBody_txtAddress")]
            if (not parent or parent.get("value") != number
                    or not parcel or pin_id(parcel.get("value", "")) != row["parcel_id"]
                    or not any(address_key(addr) == address_key(row["address"]) for addr in addresses)):
                continue
        work.append(dict(date=parsed_date(cells[3]), inspectionCode=cells[1],
                         inspectionID=cells[0], sourceURL=url))
    return work


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    queue_file = OUT / "commercial-queue.json"
    queue = json.loads(queue_file.read_text()) if queue_file.exists() else {}
    client = ExportClient()
    today = date.today()
    errors, windows = [], []
    cursor = today - timedelta(days=89)
    while cursor <= today:
        end = min(today, cursor + timedelta(days=29))
        try:
            rows, _ = parse_export(client.export(cursor, end))
            if any(not cursor.isoformat() <= row["issued_date"] <= end.isoformat() for row in rows):
                raise PermitError("Unexpected issue date outside export window")
            for row in rows:
                item = queue.setdefault(row["permit_id"], {})
                item["permit"] = row
            windows.append(dict(start=str(cursor), end=str(end), records=len(rows)))
        except (ValueError, OSError) as exc:
            errors.append(dict(start=str(cursor), end=str(end), reason=str(exc)[:180]))
        cursor = end + timedelta(days=1)

    beta = json.loads(Path("feeds/beta-v2.json").read_text())
    ids = {project["projectId"] for project in beta["projects"]}
    client = Client()
    # Revisit the least recently checked leads first. Hotels and restaurants
    # lead the initial pass, using county use codes.
    pending = sorted(queue.values(), key=lambda item: (
        item.get("checkedAt", ""), item["permit"]["use_code"] not in {"213", "327"},
        item["permit"]["issued_date"], item["permit"]["permit_id"],
    ))
    for item in pending[:20]:
        row = item["permit"]
        try:
            finding = check_permit(client, row["permit_id"], ids, set())
            if finding["inspectionError"] == "Inspection table unavailable":
                observed = private_work(client, row)
                if observed is not None:
                    finding.update(inspectionError=None, approvedWorkInspections=observed)
            location = exact_location(row)
            item.update(finding=finding, location=location)
            item.pop("error", None)
        except (ValueError, OSError, requests.RequestException) as exc:
            item["error"] = str(exc)[:180]
        item["checkedAt"] = today.isoformat()

    queue_file.write_text(json.dumps(queue, indent=2) + "\n")
    candidates = {}
    for item in queue.values():
        location, finding = item.get("location"), item.get("finding")
        if location and finding and not item.get("error") and item["permit"]["status"] == "Open":
            key = finding["commercialApplicationID"] or "SJC-BP-" + finding["permitNumber"]
            entry = candidates.setdefault(key, dict(projectId=key, permits=[], reviewOnly=True,
                                                     publicationAllowed=False))
            entry["permits"].append(dict(permit=item["permit"], evidence=finding, location=location))
    result = dict(reviewOnly=True, publicationAllowed=False, windows=windows, errors=errors,
                  queued=len(queue), pending=sum(not item.get("checkedAt") for item in queue.values()),
                  candidates=list(candidates.values()))
    (OUT / "commercial-pin-candidates.review.json").write_text(json.dumps(result, indent=2) + "\n")
    print(f"Commercial queue: {len(queue)} leads, {len(candidates)} located candidates, {len(errors)} export errors")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
