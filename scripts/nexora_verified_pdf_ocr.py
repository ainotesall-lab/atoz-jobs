#!/usr/bin/env python3
"""OCR only exact, already-verified recruitment PDFs. Never approves or publishes jobs."""
import json
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import (
    HTTPRedirectHandler, Request, build_opener, urlopen,
)

BASE = os.environ["SUPABASE_URL"].rstrip("/")
KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
MAX_TASKS = 2
MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 20
MAX_TEXT = 30000
ALLOWED_CATEGORIES = {
    "latest_jobs", "results", "admit_cards", "answer_keys", "admissions", "syllabus"
}
HEADERS = {"apikey": KEY, "Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}

def host(url):
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port:
        raise ValueError("Only clean HTTPS URLs on the registered source host are allowed")
    return p.hostname.lower()

def allowed(url, source_url):
    target, source = host(url), host(source_url)
    return target == source or target.endswith("." + source)

class SameHostRedirect(HTTPRedirectHandler):
    def __init__(self, source_url):
        super().__init__()
        self.source_url = source_url
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl, self.source_url):
            raise HTTPError(newurl, code, "Redirect left the official source host", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def api(method, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(BASE + path, data=data, headers=HEADERS, method=method)
    with urlopen(req, timeout=30) as res:
        raw = res.read()
        return json.loads(raw) if raw else None

def get_tasks():
    query = (
        "/rest/v1/ai_job_tasks?select=id,title,category,status,source_url,"
        "notification_url,extracted_data&status=in.(needs_approval,approved)"
        "&notification_url=not.is.null"
        "&extracted_data->pdf_reader->>status=eq.needs_ocr"
        "&order=created_at.asc&limit=100"
    )
    return api("GET", query) or []

def verified_needs_ocr(task):
    data = task.get("extracted_data") or {}
    attachment = data.get("pdf_attachment") or {}
    reader = data.get("pdf_reader") or {}
    return (
        task.get("category") in ALLOWED_CATEGORIES
        and task.get("status") in ("needs_approval", "approved")
        and (attachment.get("admin_verified") is True or attachment.get("automated_verified") is True)
        and attachment.get("url") == task.get("notification_url")
        and reader.get("status") == "needs_ocr"
        and (data.get("nexora_ocr") or {}).get("status") != "manual_review_required"
        and int((data.get("nexora_ocr") or {}).get("failure_count", 0)) < 3
        and bool(task.get("source_url"))
        and bool(task.get("notification_url"))
        and allowed(task["notification_url"], task["source_url"])
    )

def download_pdf(url, source_url, dest):
    opener = build_opener(SameHostRedirect(source_url))
    req = Request(url, headers={"User-Agent": "NEXORA-OCR/1.0", "Accept": "application/pdf"})
    total = 0
    with opener.open(req, timeout=40) as response, open(dest, "wb") as out:
        if not allowed(response.geturl(), source_url):
            raise ValueError("Final PDF URL left the registered official host")
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BYTES:
                raise ValueError("PDF exceeds the 10 MB safety limit")
            out.write(chunk)
    with open(dest, "rb") as f:
        if b"%PDF-" not in f.read(1024):
            raise ValueError("Downloaded content is not a PDF")
    return total

def run(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120)

def ocr_pdf(pdf_path, work):
    info = run(["pdfinfo", str(pdf_path)]).stdout
    match = re.search(r"^Pages:\s*(\d+)", info, re.M)
    if not match:
        raise ValueError("Could not determine PDF page count")
    pages = int(match.group(1))
    if pages < 1 or pages > MAX_PAGES:
        raise ValueError(f"PDF has {pages} pages; OCR safety limit is {MAX_PAGES}")
    prefix = str(work / "page")
    run(["pdftoppm", "-f", "1", "-l", str(pages), "-r", "150", "-png", str(pdf_path), prefix])
    images = sorted(work.glob("page-*.png"))
    if len(images) != pages:
        raise ValueError("Not all PDF pages could be rendered")
    parts = []
    for index, image in enumerate(images, 1):
        result = run(["tesseract", str(image), "stdout", "-l", "eng", "--psm", "6"])
        parts.append(f"--- PAGE {index} ---\n{result.stdout.strip()}")
    text = "\n\n".join(parts).strip()
    if len(text) < 80:
        raise ValueError("OCR produced too little text; manual review required")
    return pages, text[:MAX_TEXT]

def save_result(task, pages, text, size):
    # Re-read immediately before writing to avoid overwriting a changed task.
    current = api(
        "GET",
        "/rest/v1/ai_job_tasks?select=id,status,notification_url,extracted_data&id=eq."
        + task["id"] + "&limit=1"
    )
    if not current:
        raise RuntimeError("Task disappeared before OCR result could be saved")
    latest = current[0]
    data = latest.get("extracted_data") or {}
    attachment = data.get("pdf_attachment") or {}
    if (
        latest.get("notification_url") != task["notification_url"]
        or latest.get("status") not in ("needs_approval", "approved")
        or (attachment.get("admin_verified") is not True and attachment.get("automated_verified") is not True)
        or attachment.get("url") != task["notification_url"]
        or (data.get("pdf_reader") or {}).get("status") != "needs_ocr"
    ):
        raise RuntimeError("Task or verification changed during OCR; result was not saved")
    data["pdf_reader"] = {
        "status": "completed_ocr",
        "pages": pages,
        "extracted_text": text,
        "extraction_method": "github_actions_poppler_tesseract",
        "ocr_engine": "Tesseract CLI (English)",
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "file_size_bytes": size,
        "message": "OCR extracted from the exact verified official PDF. Admin retains final review and publishing control."
    }
    data["nexora_ocr"] = {
        "status": "completed",
        "failure_count": int((data.get("nexora_ocr") or {}).get("failure_count", 0)),
        "completed_at": datetime.now(timezone.utc).isoformat()
    }
    payload = {"extracted_data": data,
               "verification_notes": "OCR completed from the exact verified official PDF. Check extracted fields against the original before any approval or publishing."}
    api("PATCH", "/rest/v1/ai_job_tasks?id=eq." + task["id"], payload)

def save_failure(task, error):
    current = api(
        "GET",
        "/rest/v1/ai_job_tasks?select=id,status,notification_url,extracted_data&id=eq."
        + task["id"] + "&limit=1"
    )
    if not current:
        return
    latest = current[0]
    data = latest.get("extracted_data") or {}
    attachment = data.get("pdf_attachment") or {}
    if (
        latest.get("notification_url") != task["notification_url"]
        or latest.get("status") not in ("needs_approval", "approved")
        or (attachment.get("admin_verified") is not True and attachment.get("automated_verified") is not True)
        or attachment.get("url") != task["notification_url"]
    ):
        return
    previous = data.get("nexora_ocr") or {}
    failures = int(previous.get("failure_count", 0)) + 1
    data["nexora_ocr"] = {
        "status": "manual_review_required" if failures >= 3 else "retry_pending",
        "failure_count": failures,
        "last_error": str(error)[:500],
        "last_attempt_at": datetime.now(timezone.utc).isoformat()
    }
    api("PATCH", "/rest/v1/ai_job_tasks?id=eq." + task["id"], {"extracted_data": data})


def main():
    tasks = get_tasks()
    candidates = [t for t in tasks if verified_needs_ocr(t)][:MAX_TASKS]
    print(f"Tasks scanned: {len(tasks)}; eligible verified PDFs needing OCR: {len(candidates)}")
    processed = 0
    for task in candidates:
        print("Processing task:", task["id"], "|", (task.get("title") or "")[:120])
        try:
            with tempfile.TemporaryDirectory(prefix="nexora-ocr-") as tmp:
                work = Path(tmp)
                pdf = work / "notice.pdf"
                size = download_pdf(task["notification_url"], task["source_url"], pdf)
                pages, text = ocr_pdf(pdf, work)
                save_result(task, pages, text, size)
                processed += 1
                print(f"OCR saved: {pages} pages, {len(text)} characters")
        except Exception as exc:
            # Retry at most three times; then leave the task for Admin review.
            try:
                save_failure(task, exc)
            except Exception as save_exc:
                print("Could not save OCR retry metadata:", str(save_exc)[:300])
            print("OCR deferred for task", task["id"], ":", str(exc)[:500])
    print(f"Completed OCR tasks: {processed}")

if __name__ == "__main__":
    if not BASE.startswith("https://") or not KEY:
        raise SystemExit("Required GitHub Actions secrets are missing")
    main()
