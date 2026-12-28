"""Forward explicitly reviewed status changes after the verified pin is live."""
import argparse
import json
import os
from datetime import datetime
from urllib.request import Request, urlopen


def events(previous, current, reviews):
    before = {row["projectId"]: row for row in previous}
    after = {row["projectId"]: row for row in current}
    for review in reviews:
        pid = review["projectId"]
        old, new = before.get(pid), after.get(pid)
        if not old or not new or old["status"] == new["status"]:
            continue
        if (old["status"], new["status"]) != (review["previousStatus"], review["status"]):
            continue
        matching = next((
            evidence for evidence in new.get("evidenceEvents", [])
            if evidence.get("sourceSHA256") == review["sourceSHA256"]
            and len(review["sourceSHA256"]) == 64
            and evidence.get("sourceURL") == review["sourceURL"]
            and evidence.get("applicationID") == pid
            and evidence.get("checkedAt") == review["checkedAt"]
        ), None)
        if matching is None:
            continue
        checked_at = datetime.fromisoformat(review["checkedAt"].replace("Z", "+00:00"))
        if checked_at.tzinfo is None:
            raise ValueError("Verification time must include its time zone")
        yield {
            "projectID": pid, "previousStatus": old["status"], "status": new["status"],
            "sourceURL": matching["sourceURL"], "verifiedAtMillis": int(checked_at.timestamp() * 1000),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous")
    parser.add_argument("current")
    parser.add_argument("review_manifest")
    args = parser.parse_args()
    inputs = []
    for path in (args.previous, args.current, args.review_manifest):
        with open(path, encoding="utf-8") as stream:
            inputs.append(json.load(stream))
    host = os.environ["BBA_ALERT_HOST"].rstrip("/")
    if not host.startswith("https://"):
        raise ValueError("Configure an HTTPS alerts host")
    headers = {
        "Authorization": "Bearer " + os.environ["BBA_ALERT_PUBLISHER_KEY"],
        "Content-Type": "application/json",
    }
    for event in events(*inputs):
        req = Request(host + "/internal/verified-status", data=json.dumps(event).encode(), headers=headers)
        with urlopen(req, timeout=15) as response:
            if response.status != 204:
                raise RuntimeError("Unexpected response from alerts service")


if __name__ == "__main__":
    main()
