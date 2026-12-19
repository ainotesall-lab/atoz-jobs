#!/usr/bin/env python3
"""Read-only independent probe of registered official recruitment sources."""
import ipaddress
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse

BASE = os.environ["SUPABASE_URL"].rstrip("/")
KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
LIMIT = 12
TIMEOUT = 8
UA = "NEXORA-SourceHealthProbe/1.0 (+https://github.com/ainotesall-lab/atoz-jobs)"

def valid_url(raw):
    try:
        p = urlparse(raw)
        if p.scheme != "https" or not p.hostname or p.username or p.password:
            return None
        if p.port not in (None, 443):
            return None
        host = p.hostname.lower().rstrip(".")
        try:
            ip = ipaddress.ip_address(host)
            if not ip.is_global:
                return None
        except ValueError:
            if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
                return None
        return p, host
    except Exception:
        return None

class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_host):
        super().__init__()
        self.allowed_host = allowed_host
        self.redirect_target = None
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlparse(newurl)
        host = (target.hostname or "").lower().rstrip(".")
        if target.scheme != "https" or host != self.allowed_host or target.username or target.password:
            self.redirect_target = host or "invalid-target"
            raise urllib.error.HTTPError(newurl, code, "Redirect outside registered official host", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def probe(row):
    raw = row.get("source_url") or ""
    checked = valid_url(raw)
    base = {"source_id": row.get("id"), "source_name": row.get("name"), "source_url": raw}
    if not checked:
        return {**base, "result": "invalid_or_unsafe_url", "checked_at": datetime.now(timezone.utc).isoformat()}
    parsed, host = checked
    registered = (row.get("official_domain") or host).lower().strip().rstrip(".")
    if registered != host:
        return {**base, "result": "registered_domain_mismatch", "registered_domain": registered,
                "checked_at": datetime.now(timezone.utc).isoformat()}
    redirect = SameHostRedirect(host)
    opener = urllib.request.build_opener(redirect)
    req = urllib.request.Request(raw, method="HEAD", headers={"User-Agent": UA, "Accept": "text/html,*/*"})
    start = time.monotonic()
    status, final_url, error = None, raw, None
    try:
        with opener.open(req, timeout=TIMEOUT) as response:
            status, final_url = response.status, response.geturl()
    except urllib.error.HTTPError as exc:
        status = exc.code
        if status in (405, 501):
            try:
                redirect = SameHostRedirect(host)
                opener = urllib.request.build_opener(redirect)
                get_req = urllib.request.Request(raw, headers={"User-Agent": UA, "Accept": "text/html,*/*", "Range": "bytes=0-2047"})
                with opener.open(get_req, timeout=TIMEOUT) as response:
                    status, final_url = response.status, response.geturl()
            except urllib.error.HTTPError as get_exc:
                status, error = get_exc.code, str(get_exc.reason)[:180]
            except Exception as get_exc:
                error = type(get_exc).__name__ + ": " + str(get_exc)[:160]
        else:
            error = str(exc.reason)[:180]
    except Exception as exc:
        error = type(exc).__name__ + ": " + str(exc)[:180]
    elapsed = round((time.monotonic() - start) * 1000)
    final_host = (urlparse(final_url).hostname or "").lower().rstrip(".")
    if redirect.redirect_target:
        result = "unsafe_redirect"
        error = "Redirect blocked; destination host: " + redirect.redirect_target
    elif error and "timed out" in error.lower():
        result = "timeout"
    elif error and ("name or service not known" in error.lower() or "temporary failure in name resolution" in error.lower()):
        result = "dns_error"
    elif error and ("ssl" in error.lower() or "certificate" in error.lower()):
        result = "tls_error"
    elif error:
        result = "connection_error"
    elif status in (401, 403, 429):
        result = "restricted"
    elif status in (404, 410):
        result = "not_found"
    elif status is not None and 200 <= status < 400 and final_host == host:
        result = "reachable"
    elif status is not None and status >= 500:
        result = "server_error"
    else:
        result = "uncertain"
    return {**base, "result": result, "http_status": status, "elapsed_ms": elapsed,
            "final_host": final_host, "error": error,
            "checked_at": datetime.now(timezone.utc).isoformat()}

def request_json(url, method="GET", body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={
        "apikey": KEY, "Authorization": "Bearer " + KEY, "Accept": "application/json",
        "Content-Type": "application/json", "Prefer": "return=representation"
    })
    with urllib.request.urlopen(req, timeout=20) as response:
        raw = response.read(2_000_000)
        return json.loads(raw.decode() or "[]")

def main():
    query = urllib.parse.urlencode({
        "select": "id,name,source_url,official_domain,priority,is_active,monitoring_enabled",
        "is_active": "eq.true", "monitoring_enabled": "eq.true",
        "order": "priority.desc", "limit": str(LIMIT)
    })
    rows = request_json(BASE + "/rest/v1/ai_job_sources?" + query)
    results = [probe(row) for row in rows]
    counts = {}
    for item in results:
        counts[item["result"]] = counts.get(item["result"], 0) + 1
    details = {
        "probe_version": "1.0", "runtime": "github_actions_ubuntu",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "sources_checked": len(results), "counts": counts, "results": results,
        "safety": {"source_records_modified": False, "sources_disabled": False,
                   "jobs_modified": False, "tasks_approved": False, "published": False}
    }
    payload = {"agent_name": "NEXORA Source Health Probe", "action": "independent_source_health_probe", "details": details}
    request_json(BASE + "/rest/v1/ai_activity_logs", method="POST", body=payload)
    print(json.dumps({"sources_checked": len(results), "counts": counts,
                      "activity_log_saved": True, "source_records_modified": False}, indent=2))

if __name__ == "__main__":
    main()
