"""Read-only pin audit. Link reachability is not evidence of factual accuracy.
Hard schema/identity/coordinate regressions fail; missing/stale/conflicting evidence
creates explicit review tasks. No automatic map moves, merges, removals or work dates.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone, timedelta
import hashlib
import ipaddress
import json
import math
from pathlib import Path
import socket
from urllib.parse import urlsplit
import requests
from bba_county_discovery import inside, request_json, session
from bba_project_quality import gaps

ROOT=Path(__file__).resolve().parents[1]

def https(url):
    try:
        p=urlsplit(url)
        return p.scheme=='https' and bool(p.hostname) and p.username is None and p.password is None and p.port in (None,443)
    except (ValueError,TypeError):return False

def check_link(url):
    if not https(url):return {'status':'blocked_url'}
    host=urlsplit(url).hostname
    try:
        addresses=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):return {'status':'blocked_nonpublic_address'}
        # No redirect following, no credentials. A login page is not a verified source.
        with requests.get(url,timeout=(8,18),allow_redirects=False,stream=True,headers={'User-Agent':'BuyerBeAware/1.0 source quality audit'}) as r:
            data=bytearray()
            
