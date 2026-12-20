"""Compare verified permit research against each available app data channel."""
import argparse
import json
import re
from pathlib import Path

from bba_permit_crosscheck import COMM, check_permit, comm_timing_candidates
from bba_permit_search import Client, SearchError, collect
from sjc_permits import address_key


def compare_coverage(report, channels):
    if report.get("reviewOnly") is not True or report.get("countyID") != "FL-12109":
        raise ValueError("Expected a St. Johns permit cross-check review report")

    cases = {}
    for finding in report["permitFindings"]:
        permit_id = f"SJC-BP-{finding['permitNumber']}"
        case_id = finding.get("commercialApplicationID") or permit_id
        cases.setdefault(case_id, {case_id}).add(permit_id)

    project_rows = {
        name: (data["projects"] if isinstance(data, dict) else data)
        for name, data in channels.items()
    }
    timing_by_channel = {
        name: list(comm_timing_candidates({"projects": rows}))
        for name, rows in project_rows.items()
    }
    watched_timing_ids = {
        row["projectId"] for results in timing_by_channel.values() for row in results
    }
    output = {}
    for name, rows in project_rows.items():
        ids = {row.get("projectId") for row in rows}
        output[name] = {
            "recordCount": len(rows),
            "missingExactCases": sorted(case for case, aliases in cases.items() if not aliases & ids),
            "presentExactCases": {
                case: sorted(aliases & ids) for case, aliases in sorted(cases.items()) if aliases & ids
            },
            "undatedCommercialApplications": timing_by_channel[name],
            "timingWatchCasesAbsentFromChannel": sorted(watched_timing_ids - ids),
        }
    return {
        "schemaVersion": 1,
        "countyID": report["countyID"],
        "reviewOnly": True,
        "publicationAllowed": False,
        "permitEvidenceStatus": report["status"],
        "channels": output,
    }


def audit_address_watches(watches, client):
    if len(watches) > 10:
        raise ValueError("Address watch limit is 10 per run")
    findings = []
    for watch in watches:
        project_id, address = watch["projectId"], watch["address"]
        if not (COMM.fullmatch(project_id) or re.fullmatch(r"PREAPP\d{10}", project_id)) or not address_key(address):
            raise ValueError("Expected an exact commercial or pre-application case and site address")
        result = dict(projectId=project_id, address=address, permits=[], errors=[])
        try:
            rows, proof = collect(client, {"address": address})
            result["searchProof"] = proof
            exact_rows = [row for row in rows if address_key(row.get("address", "")) == address_key(address)]
            result["otherExactAddressPermitNumbers"] = []
            for row in exact_rows:
                number = row["permitNumber"]
                if not number.startswith(("0", "1")):
                    result["otherExactAddressPermitNumbers"].append(number)
                    continue
                try:
                    evidence = check_permit(client, number, set(), set())
                    if evidence["commercialApplicationID"] == project_id:
                        result["permits"].append({
                            key: evidence[key] for key in (
                                "permitNumber", "permitIssuedDate", "approvedWorkInspections",
                                "inspectionError", "sourceURLs",
                            )
                        })
                        if evidence["inspectionError"]:
                            result["errors"].append(evidence["inspectionError"])
                    else:
                        result["otherExactAddressPermitNumbers"].append(number)
                except (SearchError, OSError) as exc:
                    result["errors"].append(str(exc)[:180])
        except (SearchError, OSError) as exc:
            result["errors"].append(str(exc)[:180])
        if any(permit["approvedWorkInspections"] for permit in result["permits"]):
            result["finding"] = "linked-permit-with-work-inspections"
        elif result["errors"]:
            result["finding"] = "source-check-incomplete"
        elif result["permits"]:
            result["finding"] = "linked-permit-work-not-verified"
        else:
            result["finding"] = "no-linked-building-permit-found"
        findings.append(result)
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--watch", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--channel", action="append", required=True, metavar="NAME=JSON")
    args = parser.parse_args()
    channels = {}
    for spec in args.channel:
        name, sep, path = spec.partition("=")
        if not sep or not name or not path or name in channels:
            parser.error("Channels require unique NAME=JSON values")
        channels[name] = json.loads(Path(path).read_text())
    result = compare_coverage(json.loads(args.review.read_text()), channels)
    if args.watch:
        result["addressWatches"] = audit_address_watches(json.loads(args.watch.read_text()), Client())
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    return 1 if any(watch["errors"] for watch in result.get("addressWatches", [])) else 0


if __name__ == "__main__":
    raise SystemExit(main())
