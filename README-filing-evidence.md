# Linked development filing pilot

All seven daily county agents now expand follow-up research beyond a single application number. The Duval watchlist includes both Surf Park addresses and the owner/engineer aliases.

The JAXEPICS browser collector is an unscheduled pilot. Hosted runs reached the public frontend but backend requests failed; direct public backend diagnostics returned403 Access Denied. It is NOT enabled in the daily county workflow. When access works, it exports raw public evidence and a phase-specific queue included in the Duval report. No login, CAPTCHA bypass, API key or feed writes.

All seven county agents generate follow-up queries using available exact record IDs, project names, addresses, parcel IDs and configured alternate addresses/entities. Name/address matches remain candidates; only explicit same-county record relationships can support later reviewed joins. Denial of one application does not cancel a distinct active phase. Permit issuance is not a physical construction start. No opening dates or coordinates are inferred.

Current scope: deployed shared query expansion plus a blocked, unscheduled seeded JAXEPICS pilot; not full county-wide permit ingestion. The Surf Park seed is L-26-430051.000 (11525 eTown Parkway); earlier planning address11374 is retained as an alias. SDP-25-119871.000 and CCO-25-119871.001 are separate linked phases. District ERP searches, automated alternate-address discovery, linked-record detail traversal, parcel verification and reviewed app-pin publication remain gaps. Existing capital intake and app feeds remain unchanged.

Run unit suite: `python -m unittest discover -s scripts -p 'test_*.py'`.
Run live pilot: install Playwright1.58.0 and Chromium, then `python scripts/bba_jaxepics.py`.
Public-site failure writes an error artifact and fails the pilot; it is never reported as a successful zero-result search. A successful seeded check is explicitly marked coverageComplete=false.
