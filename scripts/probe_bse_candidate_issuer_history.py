#!/usr/bin/env python3
"""Verify CNINFO-discovered BSE delisting candidates against BSE issuer notices.

The endpoint is queried per issuer code. A result is evidence for that issuer,
not proof that the BSE historical issuer universe is complete.
"""
from __future__ import annotations
import argparse, hashlib, json, os, time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import urlencode
import requests

BASE = "https://www.bse.cn"
LANDING = BASE + "/disclosure/announcement.html"
ENDPOINT = BASE + "/disclosureInfoController/companyAnnouncement.do"
PAGE_SIZE = 20
MAX_PAGES = 1000
NEED_FIELDS = (
    "companyCd", "companyName", "disclosureTitle", "disclosurePostTitle",
    "destFilePath", "publishDate", "xxfcbj", "fileExt", "xxzrlx",
)
LAYERS = (("2",), ("0", "1", "2"), ("1",), ("0",), ())

def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def parse_jsonp(raw: str) -> dict:
    text = raw.strip().removesuffix(";")
    if "(" in text and text.endswith(")"):
        text = text[text.find("(") + 1:-1]
    payload = json.loads(text)
    if isinstance(payload, list) and payload and isinstance(payload[0], dict):
        payload = payload[0]
    if not isinstance(payload, dict):
        raise ValueError(f"BSE company announcement response is not an object: {raw[:300]!r}")
    return payload

def extract_rows(payload: dict) -> tuple[list[dict], int | None]:
    info = payload.get("listInfo")
    if isinstance(info, dict):
        rows = info.get("content")
        total = info.get("totalElements")
        if not isinstance(rows, list):
            raise ValueError("BSE companyAnnouncement listInfo.content is not a list")
        return [r for r in rows if isinstance(r, dict)], int(total) if total is not None else None
    data = payload.get("data")
    if isinstance(data, dict):
        rows = data.get("content")
        total = data.get("totalElements")
        if isinstance(rows, list):
            flattened = []
            for block in rows:
                if isinstance(block, dict):
                    disclosures = block.get("disclosures")
                    if isinstance(disclosures, list):
                        flattened.extend(x for x in disclosures if isinstance(x, dict))
                    else:
                        flattened.append(block)
            return flattened, int(total) if total is not None else None
    raise ValueError(f"BSE companyAnnouncement response lacks listInfo/data content: {list(payload)[:20]}")

def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
        "Referer": LANDING,
        "Origin": BASE,
        "Accept": "text/javascript, application/javascript, application/ecmascript, */*; q=0.01",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "X-Requested-With": "XMLHttpRequest",
    })
    landing = session.get(LANDING, timeout=20)
    landing.raise_for_status()
    return session

def fetch_page(session: requests.Session, code: str, page: int, layer: tuple[str, ...], start_date: str, end_date: str) -> bytes:
    form = [
        ("page", str(page)), ("pageNum", str(page)), ("pageSize", str(PAGE_SIZE)),
        ("companyCd", code), ("isNewThree", "1"),
        ("startTime", start_date), ("endTime", end_date),
        ("keyword", ""), ("sortfield", "xxssdq"), ("sorttype", "asc"),
    ]
    for value in layer:
        form.append(("xxfcbj[]", value))
    for field in NEED_FIELDS:
        form.append(("needFields[]", field))
    callback = f"jQueryLongxing{int(time.time()*1000)}{page}"
    response = session.post(
        ENDPOINT, params={"callback": callback}, data=form, timeout=25,
        allow_redirects=False,
    )
    if response.status_code in (301, 302, 307, 308):
        raise RuntimeError(f"BSE companyAnnouncement redirected HTTP {response.status_code}")
    response.raise_for_status()
    return response.content

def collect(output: Path, candidate_codes: list, page_fetcher=None) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    raw_dir = output / "bse-company-notice-pages"
    raw_dir.mkdir(parents=True, exist_ok=True)
    candidate_rows = []
    seen_codes = set()
    for item in candidate_codes:
        row = item if isinstance(item, dict) else {"code": str(item)}
        code = str(row.get("code") or "")
        if code.isdigit() and len(code) == 6 and code not in seen_codes:
            seen_codes.add(code)
            candidate_rows.append({"code": code, "source_public_at": row.get("source_public_at")})
    codes = [row["code"] for row in candidate_rows]
    candidate_set_sha256 = sha256(json.dumps(candidate_rows, ensure_ascii=False, sort_keys=True).encode())
    checkpoint_path = output / "checkpoint.json"
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8")) if checkpoint_path.exists() else {}
    if checkpoint.get("candidate_set_sha256") and checkpoint["candidate_set_sha256"] != candidate_set_sha256:
        raise ValueError("candidate issuer set changed; refusing stale checkpoint")
    completed_codes = set(checkpoint.get("completed_codes", []))
    results = list(checkpoint.get("candidate_results", []))
    evidence_rows = list(checkpoint.get("evidence_rows", []))
    errors = list(checkpoint.get("errors", []))
    all_code_pages = list(checkpoint.get("page_payloads", []))
    for code in list(completed_codes):
        pages = [x for x in all_code_pages if x.get("code") == code]
        integrity_ok = bool(pages) and all(
            (output / str(x.get("path") or "__missing__")).is_file()
            and sha256((output / str(x.get("path") or "__missing__")).read_bytes()) == x.get("sha256")
            for x in pages
        )
        if not integrity_ok:
            completed_codes.discard(code)
    for code in codes:
        if code not in completed_codes:
            results = [x for x in results if x.get("code") != code]
            evidence_rows = [x for x in evidence_rows if x.get("code") != code]
            errors = [x for x in errors if x.get("code") != code]
            all_code_pages = [x for x in all_code_pages if x.get("code") != code]

    def persist_checkpoint():
        state = {
            "schema": "longxing.bse-candidate-issuer-history-checkpoint.v1",
            "candidate_set_sha256": candidate_set_sha256,
            "expected_codes": codes,
            "completed_codes": sorted(completed_codes),
            "candidate_results": results,
            "evidence_rows": evidence_rows,
            "errors": errors,
            "page_payloads": all_code_pages,
        }
        raw = (json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2) + "\\n").encode()
        tmp = checkpoint_path.with_suffix(".json.tmp")
        tmp.write_bytes(raw)
        with tmp.open("rb") as stream:
            os.fsync(stream.fileno())
        tmp.replace(checkpoint_path)

    for candidate in candidate_rows:
        code = candidate["code"]
        if code in completed_codes:
            continue
        publication = candidate.get("source_public_at")
        try:
            local_day = datetime.fromisoformat(str(publication).replace("Z", "+00:00")).astimezone(ZoneInfo("Asia/Shanghai")).date() if publication else None
        except ValueError:
            local_day = None
        start_date = (local_day - timedelta(days=7)).isoformat() if local_day else "2000-01-01"
        end_date = (local_day + timedelta(days=7)).isoformat() if local_day else datetime.now().date().isoformat()
        found = False
        selected_layer = None
        code_pages = []
        error_count_before = len(errors)
        for layer in LAYERS:
            try:
                session = _session() if page_fetcher is None else None
                page = 0
                fetched = 0
                expected_total = None
                short_page = False
                seen = set()
                while page < MAX_PAGES:
                    raw = page_fetcher(code, page, layer) if page_fetcher else fetch_page(session, code, page, layer, start_date, end_date)
                    payload = parse_jsonp(raw.decode("utf-8", "replace"))
                    rows, total = extract_rows(payload)
                    if expected_total is None:
                        expected_total = total
                    elif total is not None and expected_total is not None and total != expected_total:
                        raise RuntimeError(f"{code} totalElements changed {expected_total}->{total}")
                    raw_path = raw_dir / f"{code}-layer-{''.join(layer) or 'all'}-page-{page:04d}.json"
                    raw_path.write_bytes(raw)
                    signature = tuple(
                        f"{r.get('companyCd')}|{r.get('publishDate')}|{r.get('disclosureTitle')}|{r.get('destFilePath')}"
                        for r in rows
                    )
                    if signature and signature in seen:
                        raise RuntimeError(f"{code} repeated page signature at page {page}")
                    if signature:
                        seen.add(signature)
                    code_pages.append({
                        "code": code, "start_date": start_date, "end_date": end_date, "layer": list(layer), "page": page,
                        "rows": len(rows), "sha256": sha256(raw),
                        "path": str(raw_path.relative_to(output)),
                    })
                    fetched += len(rows)
                    for row in rows:
                        title = str(row.get("disclosureTitle") or row.get("disclosurePostTitle") or "")
                        if any(term in title for term in ("终止上市", "摘牌", "退市")):
                            published = str(row.get("publishDate") or "")
                            evidence_rows.append({
                                "code": code,
                                "company_name": str(row.get("companyName") or ""),
                                "title": title,
                                "publish_date": published,
                                "source_publication_date_observed": bool(published),
                                "source_public_at_verified": False,
                                "source_url": BASE + str(row.get("destFilePath") or ""),
                                "source_field": "publishDate",
                                "source_payload_sha256": sha256(raw),
                                "source_site": "BSE",
                                "layer": list(layer),
                            })
                    if total is not None and (page + 1) * PAGE_SIZE >= total:
                        short_page = True
                        break
                    if len(rows) < PAGE_SIZE:
                        short_page = True
                        break
                    page += 1
                    time.sleep(0.15)
                if page >= MAX_PAGES:
                    raise RuntimeError(f"{code} exceeded MAX_PAGES={MAX_PAGES}")
                complete = short_page or (expected_total is not None and fetched >= expected_total)
                results.append({
                    "code": code, "start_date": start_date, "end_date": end_date, "layer": list(layer), "reported_total": expected_total,
                    "rows_fetched": fetched, "pages_fetched": page + 1,
                    "pagination_complete": complete,
                })
                if fetched:
                    found = True
                    selected_layer = list(layer)
                    break
            except Exception as exc:
                errors.append({"code": code, "layer": list(layer), "error": f"{type(exc).__name__}: {exc}"})
            finally:
                if page_fetcher is None and 'session' in locals() and session is not None:
                    session.close()
        if not found:
            results.append({"code": code, "status": "not_found_or_source_filter_unmatched"})
        else:
            results[-1]["status"] = "records_found"
            results[-1]["selected_layer"] = selected_layer
        all_code_pages.extend(code_pages)
        if not any(x.get("code") == code for x in errors[error_count_before:]):
            completed_codes.add(code)
        persist_checkpoint()
    jsonl = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in evidence_rows).encode()
    (output / "bse_candidate_issuer_notices.jsonl").write_bytes(jsonl)
    manifest = {
        "schema": "longxing.bse-candidate-issuer-notices.v1",
        "source": "Beijing Stock Exchange official companyAnnouncement endpoint",
        "source_url": ENDPOINT, "source_authenticity_verified": True,
        "candidate_codes": codes, "candidate_results": results, "errors": errors,
        "evidence_rows": len(evidence_rows),
        "candidate_codes_with_official_notice": sorted({r["code"] for r in evidence_rows}),
        "candidate_codes_not_confirmed": sorted(set(codes) - {r["code"] for r in evidence_rows}),
        "pagination_complete": bool(results) and all(r.get("pagination_complete", r.get("status") == "not_found_or_source_filter_unmatched") for r in results if "code" in r) and not errors,
        "historical_identity_complete": False,
        "ipo_out_dates_verified": False,
        "page_payloads": all_code_pages,
        "checkpoint": {
            "path": "checkpoint.json",
            "completed_codes": len(completed_codes),
            "expected_codes": len(codes),
            "sha256": sha256(checkpoint_path.read_bytes()) if checkpoint_path.exists() else None,
        },
        "evidence_jsonl": {"path": "bse_candidate_issuer_notices.jsonl", "rows": len(evidence_rows), "sha256": sha256(jsonl)},
        "limitation": "Per-candidate official issuer notice search only. An empty result does not prove no delisting; publication date is not the effective delisting date; historical BSE issuer universe and per-session reconciliation remain unproven.",
    }
    (output / "bse_candidate_issuer_notices_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return manifest

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--candidate-code", action="append", default=[])
    parser.add_argument("--candidate-file")
    args = parser.parse_args()
    codes = [{"code": code} for code in args.candidate_code]
    if args.candidate_file:
        for line in Path(args.candidate_file).read_text(encoding="utf-8").splitlines():
            if line.strip():
                codes.append(json.loads(line))
    report = collect(Path(args.output), codes)
    return 0 if not report["errors"] and report["pagination_complete"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
