"""Verified issuer beneficiary evidence extractor (zero hardcoded stock maps, strict PIT)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import ssl
import subprocess
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .data_standard import (
    DEFAULT_CACHE_DIR,
    code_to_digits,
    http_request_cached,
    norm_code,
    parse_date,
    safe_float,
)


def _find_order_context_hits(text: str, keywords: List[str]) -> List[Dict[str, Any]]:
    """Return order evidence only when a policy/product keyword and contract term co-occur locally."""
    if not text or not keywords:
        return []
    order_terms = ("中标", "签订合同", "合同金额", "采购合同", "销售合同", "订单金额", "订单增加", "收到中标通知")
    # Keep commas inside a sentence (e.g. product + contract details), but do not
    # bridge separate sentences or paragraphs.
    sentences = [part.strip() for part in re.split(r"[。！？!?；;\n]+", str(text)) if part.strip()]
    hits: List[Dict[str, Any]] = []
    for sentence in sentences:
        keyword_hits = [kw for kw in keywords if kw and kw in sentence]
        term_hits = [term for term in order_terms if term in sentence]
        risk_context = ("尚未形成订单", "未形成订单", "尚未签订", "未签订合同", "不构成订单", "不构成合同", "无法保证", "风险提示", "重大不确定性", "存在不确定性", "不代表公司", "意向性协议")
        if any(term in sentence for term in risk_context):
            continue
        if keyword_hits and term_hits:
            contract_terms = [term for term in term_hits if term != "订单增加"]
            hits.append({
                "context": sentence[:360],
                "keyword_hits": keyword_hits,
                "order_term_hits": "、".join(term_hits),
                # "订单增加" is an operating trend disclosed by management,
                # not evidence of a newly signed customer contract or award.
                "evidence_type": "CUSTOMER_CONTRACT_OR_AWARD" if contract_terms else "ORDER_ACTIVITY_TREND",
            })
    return hits


def _find_business_context_hits(text: str, keywords: List[str]) -> List[Dict[str, Any]]:
    """Require issuer product/business anchors in the same sentence as a topic keyword."""
    if not text or not keywords:
        return []
    anchors = ("主营业务", "主要产品", "核心产品", "产品收入", "业务收入", "分产品", "主要从事", "产能", "营业收入")
    exclusions = ("风险提示", "风险因素", "尚未形成", "未形成订单", "不构成", "不涉及", "无法保证", "存在不确定性", "行业背景", "市场空间")
    sentences = [part.strip() for part in re.split(r"[。！？!?；;\n]+", str(text)) if part.strip()]
    hits: List[Dict[str, Any]] = []
    for sentence in sentences:
        kw_hits = [kw for kw in keywords if kw and kw in sentence]
        anchor_hits = [anchor for anchor in anchors if anchor in sentence]
        if kw_hits and anchor_hits and not any(term in sentence for term in exclusions):
            hits.append({"context": sentence[:360], "keyword_hits": kw_hits, "business_anchor_hits": list(anchor_hits)})
    return hits


def _periodic_report_rank(title: str) -> int:
    """Prefer actual financial statements over prospectuses for PIT financial inspection."""
    if any(term in title for term in ("年度报告", "半年度报告", "季度报告")):
        return 0
    if any(term in title for term in ("募集说明书", "招股说明书")):
        return 2
    return 1


def _select_cninfo_fulltext_candidates(
    candidate_anns: List[Dict[str, Any]], max_fulltext_pdfs: int = 12
) -> List[Dict[str, Any]]:
    """Select one keyword filing plus several newest periodic reports for issuer-specific PIT review."""
    limit = max(1, int(max_fulltext_pdfs))
    keyword_filings = [x for x in candidate_anns if not x.get("is_periodic") and x.get("url")]
    periodic_filings = [x for x in candidate_anns if x.get("is_periodic") and x.get("url")]
    # The API is newest-first. Keep several material corporate-action filings
    # in addition to keyword hits, while preserving the periodic-report slots.
    event_filings = [x for x in keyword_filings if x.get("is_material_event")]
    non_event_keyword_filings = [x for x in keyword_filings if not x.get("is_material_event")]
    event_filings.sort(key=lambda x: x.get("published_date", ""), reverse=True)
    periodic_filings.sort(
        key=lambda x: (
            _periodic_report_rank(x.get("title", "")),
            1 if "摘要" in str(x.get("title") or "") else 0,
        )
    )
    selected: List[Dict[str, Any]] = []
    seen_urls = set()
    priority_filings = event_filings[:4] + non_event_keyword_filings[:1]
    for item in priority_filings + periodic_filings:
        url = item.get("url")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def _find_financial_metric_contexts(text: str) -> List[Dict[str, Any]]:
    """Select auditable filing-table contexts, retaining units and raw numeric tokens."""
    if not text:
        return []
    cleaned = re.sub(r"\s+", " ", str(text)).strip()
    labels = (
        "营业收入", "营业总收入", "营业成本", "归属于上市公司股东的净利润",
        "扣除非经常性损益后的净利润", "扣除非经常性损益后的净利",
        "归属于上市公司股东的净利", "经营活动产生的现金流量净额",
        "资产总额", "总资产", "负债合计", "总负债",
        "流动资产合计", "流动负债合计", "加权平均净资产收益率",
        "基本每股收益", "存货", "应收账款",
    )
    unit_re = re.compile(r"单位\s*[:：]\s*(?:人民币)?\s*(百万元|千元|万元|亿元|元)")
    number_re = re.compile(r"\(?-?\d[\d,]*(?:\.\d+)?\)?%?")
    headings = (
        "合并资产负债表", "母公司资产负债表",
        "合并利润表", "母公司利润表",
        "合并现金流量表", "母公司现金流量表",
        "主要会计数据和财务指标", "主要会计数据", "主要财务指标",
    )
    contexts: List[Dict[str, Any]] = []
    for label in labels:
        best = None
        # Chinese financial labels are commonly concatenated directly after
        # headings/row labels. A CJK negative lookbehind silently drops valid
        # labels such as "年初至报告期末归属于上市公司股东的净利润".
        # Use an ASCII boundary, then explicitly reject known suffix collisions.
        label_pattern = r"(?<![A-Za-z0-9])" + r"\s*".join(re.escape(ch) for ch in label)
        for match in re.finditer(label_pattern, cleaned):
            idx = match.start()
            immediate_prefix = cleaned[max(0, idx - 6):idx]
            if label == "营业收入" and immediate_prefix.endswith("总"):
                continue
            if label == "负债合计" and immediate_prefix.endswith("流动"):
                continue
            prefix = cleaned[max(0, idx - 2200):idx]
            snippet = cleaned[max(0, idx - 180):min(len(cleaned), match.end() + 380)]
            tail = cleaned[match.end():min(len(cleaned), match.end() + 260)]
            numbers = number_re.findall(tail)
            section_hits = [(prefix.rfind(h), h) for h in headings if h in prefix]
            latest_section_pos = max((pos for pos, _ in section_hits), default=-1)
            # PDF text extraction may place the unit line immediately before a
            # section heading (e.g. "单位：元" then "主要会计数据").
            # Keep the nearest preceding unit instead of discarding it merely
            # because a heading follows it.
            unit_matches = list(unit_re.finditer(prefix))
            nearest_unit = unit_matches[-1] if unit_matches else None
            unit_hint = nearest_unit.group(1) if nearest_unit else None
            unit_hint_distance_chars = (idx - (max(0, idx - 2200) + nearest_unit.end())) if nearest_unit else None
            section_hint = max(section_hits, default=(-1, None))[1]
            # A unit found far above the current label may belong to another
            # table. Keep the raw hint for audit, but only authorize conversion
            # when it is close to this row and a recognizable table section exists.
            # Flattened text has no reliable table boundary or cell geometry.
            # A nearby consolidated heading is useful context, but cannot prove
            # that this unit belongs to this exact row. Preserve it as a candidate
            # and require a structured/layout-aware parser before conversion.
            unit_hint_verified = False
            unit_hint_verification_status = (
                "UNVERIFIED_FLAT_TEXT_NO_TABLE_BOUNDARY" if unit_hint else "MISSING_UNIT_HINT"
            )
            score = 0
            if any(x in snippet for x in ("本报告期", "本期数", "本期金额", "本报告期末")):
                score += 3
            if any(x in snippet for x in ("上年同期", "上年度末", "上年末")):
                score += 3
            if unit_hint:
                score += 2
            if len(numbers) >= 2:
                score += 1
            if section_hint:
                score += 2
            if section_hint == "合并资产负债表":
                score += 2
            elif section_hint == "母公司资产负债表":
                score -= 1
            if label in ("存货", "应收账款") and "流动资产合计" in cleaned[idx:idx + 900]:
                score += 5
            if label in ("资产总额", "总资产", "负债合计", "总负债",
                         "流动资产合计", "流动负债合计", "存货", "应收账款") \
                    and any(x in prefix[-1800:] for x in ("资产负债表", "资产负债")):
                score += 2
            if label in ("营业收入", "营业总收入", "营业成本",
                         "归属于上市公司股东的净利润",
                         "经营活动产生的现金流量净额") \
                    and any(x in prefix[-1800:] for x in ("利润表", "主要会计数据")):
                score += 2
            if any(x in snippet for x in ("风险提示", "无法保证", "尚未形成订单")):
                score -= 3
            candidate = {
                "label": label,
                "context": snippet,
                "unit_hint": unit_hint,
                "unit_hint_distance_chars": unit_hint_distance_chars,
                "unit_hint_verified": unit_hint_verified,
                "unit_hint_verification_status": unit_hint_verification_status,
                "section_hint": section_hint,
                # Flattened PDF text has no reliable x/y cell coordinates.
                # Numeric order therefore remains unverified even when two
                # period labels occur nearby in the extracted text.
                "numeric_column_mapping_verified": False,
                "numeric_column_mapping_status": "UNVERIFIED_PDF_TEXT_ORDER",
                "context_score": score,
                "numeric_tokens_after_label": numbers[:12],
                "has_parent_company_columns": (
                    bool(re.search(r"合并\s*母公司\s*合并\s*母公司", cleaned[max(0, idx - 3500):idx]))
                    or (
                        "合并资产负债表" in cleaned[max(0, idx - 900):min(len(cleaned), match.end() + 300)]
                        and "母公司资产负债表" in cleaned[max(0, idx - 900):min(len(cleaned), match.end() + 300)]
                    )
                ),
            }
            if best is None or score > best["context_score"]:
                best = candidate
        if best is not None:
            contexts.append(best)
    return contexts


def _select_best_pdf_text(candidates: List[tuple[str, str]]) -> tuple[str, str]:
    """Prefer the extraction that preserves the most financial statement labels, then CJK text."""
    if not candidates:
        raise ValueError("No PDF text candidates supplied")
    labels = (
        "营业收入", "营业总收入", "营业成本", "归属于上市公司股东的净利润",
        "加权平均净资产收益率", "经营活动产生的现金流量净额",
        "存货", "应收账款", "流动资产合计", "流动负债合计", "负债合计",
    )
    def quality(item: tuple[str, str]) -> tuple[int, int, int]:
        _, text = item
        compact = re.sub(r"\s+", "", text)
        label_hits = sum(1 for label in labels if label in compact)
        cjk_count = len(re.findall(r"[\u4e00-\u9fff]", text))
        return label_hits, cjk_count, len(text)
    return max(candidates, key=quality)


def _clean_pdf_text(raw_text: str) -> str:
    """Normalize extracted PDF lines without damaging Chinese text or page markers."""
    gs_noise = (
        "attempting to load the font using its name.",
        "Output may be incorrect.",
        "The page may be incomplete.",
        "can't process embedded font stream",
    )
    lines = []
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("****") or re.match(r"^Page\s+\d+$", line):
            continue
        if any(noise in line for noise in gs_noise):
            continue
        lines.append(line)
    return re.sub(r"\s+", " ", " ".join(lines)).strip()


def _count_cjk_chars(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def _extract_report_period(text: str) -> Optional[str]:
    match = re.search(
        r"(20\d{2}\s*年(?:度|第一季度|半年度|第三季度|第[一二三]季度)?)",
        text[:800],
    )
    return match.group(1) if match else None


def _lookup_cninfo_org(digits: str, cache_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    body, meta = http_request_cached(
        "https://www.cninfo.com.cn/new/information/topSearch/query",
        method="POST",
        post_data={"keyWord": digits, "maxNum": 5},
        cache_dir=cache_dir,
    )
    if not body or meta.get("status") != 200:
        return None
    try:
        items = json.loads(body)
        for item in items if isinstance(items, list) else []:
            if str(item.get("code") or "").strip() == digits:
                return item
    except Exception:
        return None
    return None


def _extract_cninfo_pdf_excerpt(
    pdf_url: str,
    keywords: List[str],
    *,
    cache_dir: Optional[Path] = None,
    max_pdf_bytes: int = 4_500_000,
    timeout: int = 20,
) -> Dict[str, Any]:
    """Extract original CNINFO PDF text using Poppler, MuPDF and Ghostscript, selecting the richest result."""
    cdir = cache_dir or (DEFAULT_CACHE_DIR / "http")
    cdir.mkdir(parents=True, exist_ok=True)
    # Version the cache so previously incomplete Ghostscript-only extractions are retried.
    key = hashlib.sha256(f"pdf_txt_v3:{pdf_url}".encode("utf-8")).hexdigest()[:24]
    txt_cache = cdir / f"pdf_{key}.txt"
    meta_cache = cdir / f"pdf_{key}.meta.json"

    raw_text: Optional[str] = None
    pdf_bytes_len: Optional[int] = None
    backend = "unknown"

    if txt_cache.exists() and meta_cache.exists():
        try:
            meta = json.loads(meta_cache.read_text(encoding="utf-8"))
            raw_text = txt_cache.read_text(encoding="utf-8")
            pdf_bytes_len = meta.get("pdf_bytes")
            backend = meta.get("backend", backend)
        except Exception:
            raw_text = None

    if raw_text is None:
        pdftotext_bin = shutil.which("pdftotext")
        mutool_bin = shutil.which("mutool")
        gs_bin = shutil.which("gs")
        if not pdftotext_bin and not mutool_bin and not gs_bin:
            return {
                "text_extraction_status": "NO_PDF_TEXT_BACKEND",
                "backend": None,
                "body_keyword_hits": [],
                "body_excerpt": None,
                "financial_metric_contexts": [],
            }
        try:
            ctx = ssl.create_default_context()
            req = urllib.request.Request(
                pdf_url,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
            )
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw_pdf = resp.read(max_pdf_bytes + 1)
            if len(raw_pdf) > max_pdf_bytes:
                return {
                    "text_extraction_status": "SKIPPED_LARGE_PDF",
                    "backend": None,
                    "pdf_bytes": len(raw_pdf),
                    "body_keyword_hits": [],
                    "body_excerpt": None,
                }
            pdf_bytes_len = len(raw_pdf)
            candidates: List[tuple[str, str]] = []
            if pdftotext_bin:
                try:
                    proc = subprocess.run(
                        [pdftotext_bin, "-layout", "-enc", "UTF-8", "-", "-"],
                        input=raw_pdf, capture_output=True, timeout=timeout,
                    )
                    if proc.returncode == 0 and proc.stdout:
                        candidates.append(("pdftotext_layout", proc.stdout.decode("utf-8", errors="ignore")))
                except Exception:
                    pass
            if mutool_bin:
                tmp_pdf = cdir / f"pdf_{key}.source.pdf"
                try:
                    tmp_pdf.write_bytes(raw_pdf)
                    proc = subprocess.run(
                        [mutool_bin, "draw", "-q", "-F", "txt", "-o", "-", str(tmp_pdf)],
                        capture_output=True, timeout=timeout,
                    )
                    if proc.returncode == 0 and proc.stdout:
                        candidates.append(("mupdf_text", proc.stdout.decode("utf-8", errors="ignore")))
                except Exception:
                    pass
                finally:
                    try:
                        tmp_pdf.unlink(missing_ok=True)
                    except Exception:
                        pass
            if gs_bin:
                try:
                    proc = subprocess.run(
                        [gs_bin, "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=txtwrite", "-sOutputFile=-", "-"],
                        input=raw_pdf, capture_output=True, timeout=timeout,
                    )
                    if proc.stdout:
                        candidates.append(("ghostscript_txtwrite", proc.stdout.decode("utf-8", errors="ignore")))
                except Exception:
                    pass
            if not candidates:
                raise RuntimeError("Both pdftotext and Ghostscript failed to extract PDF text")
            backend, raw_text = _select_best_pdf_text(candidates)
            txt_cache.write_text(raw_text, encoding="utf-8")
            meta_cache.write_text(
                json.dumps({"pdf_url": pdf_url, "pdf_bytes": pdf_bytes_len, "backend": backend,
                            "candidate_backends": [x[0] for x in candidates]}),
                encoding="utf-8",
            )
        except Exception as exc:
            return {
                "text_extraction_status": "DOWNLOAD_OR_PARSE_ERROR",
                "backend": backend,
                "error": str(exc)[:200],
                "body_keyword_hits": [],
                "body_excerpt": None,
            }

    cleaned = _clean_pdf_text(raw_text)
    cjk_count = _count_cjk_chars(cleaned)
    if cjk_count < 80 or len(set(re.findall(r"[\u4e00-\u9fff]", cleaned))) < 25:
        return {
            "text_extraction_status": "FONT_OR_SCAN_UNREADABLE",
            "backend": backend,
            "pdf_bytes": pdf_bytes_len,
            "cjk_chars_extracted": cjk_count,
            "body_keyword_hits": [],
            "body_excerpt": None,
        }

    body_kw_hits = [kw for kw in keywords if kw in cleaned]
    order_terms = ("中标", "签订合同", "合同金额", "采购合同", "销售合同", "框架协议", "订单金额", "订单增加", "收到中标通知")
    body_order_term_hits = [term for term in order_terms if term in cleaned]
    body_order_context_hits = _find_order_context_hits(cleaned, keywords)
    body_business_context_hits = _find_business_context_hits(cleaned, keywords)
    financial_metric_contexts = _find_financial_metric_contexts(cleaned)
    biz_anchors = ["主营业务", "主要产品", "营业收入", "项目", "合同", "研发", "产能"]
    search_terms = body_kw_hits + [t for t in biz_anchors if t in cleaned]
    excerpt = cleaned[:450]
    for term in search_terms:
        idx = cleaned.find(term)
        if idx >= 0:
            start = max(0, idx - 80)
            excerpt = cleaned[start : start + 420]
            break

    # Use the shared period parser so the returned metadata has one explicit,
    # locally-bound value (avoids stale variable-name regressions in this path).
    extracted_report_period = _extract_report_period(cleaned)
    return {
        "text_extraction_status": "EXTRACTED_TEXT",
        "backend": backend,
        "pdf_bytes": pdf_bytes_len,
        "cjk_chars_extracted": cjk_count,
        "extracted_report_period": extracted_report_period,
        "body_keyword_hits": body_kw_hits,
        "body_order_term_hits": body_order_term_hits,
        "body_order_context_hits": body_order_context_hits,
        "body_business_context_hits": body_business_context_hits,
        "financial_metric_contexts": financial_metric_contexts,
        "body_excerpt": excerpt,
    }

def _fetch_cninfo_announcements_pit(
    code: str,
    asof: date,
    lookback_days: int = 450,
    max_pages: int = 4,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    digits = code_to_digits(code)
    org = _lookup_cninfo_org(digits, cache_dir=cache_dir)
    if not org or not org.get("orgId"):
        return {"status": "NOT_AVAILABLE", "reason": f"No Cninfo orgId found for {digits}", "announcements": []}

    org_id = str(org["orgId"])
    start_d = (asof - timedelta(days=lookback_days)).isoformat()
    se_date = f"{start_d}~{asof.isoformat()}"
    column = "szse" if code.startswith("sz.") else ("bse" if code.startswith("bj.") else "sse")

    seen_ids = set()
    collected: List[Dict[str, Any]] = []
    future_blocked = 0

    for page in range(1, max_pages + 1):
        body, meta = http_request_cached(
            "https://www.cninfo.com.cn/new/hisAnnouncement/query",
            method="POST",
            post_data={
                "stock": f"{digits},{org_id}",
                "tabName": "fulltext",
                "pageSize": 30,
                "pageNum": page,
                "column": column,
                "category": "",
                "seDate": se_date,
                "isHLtitle": "false",
            },
            cache_dir=cache_dir,
        )
        if not body or meta.get("status") != 200:
            break
        try:
            payload = json.loads(body)
        except Exception:
            break
        anns = payload.get("announcements") or []
        if not anns:
            break
        for a in anns:
            aid = str(a.get("announcementId") or "")
            if aid and aid in seen_ids:
                continue
            if aid:
                seen_ids.add(aid)
            ts_ms = a.get("announcementTime")
            pub_d = None
            if ts_ms:
                pub_d = datetime.fromtimestamp(float(ts_ms) / 1000.0, timezone(timedelta(hours=8))).date()
            adj_url = str(a.get("adjunctUrl") or "").strip()
            m_url_d = re.search(r"(\d{4}-\d{2}-\d{2})", adj_url)
            url_d = parse_date(m_url_d.group(1)) if m_url_d else None
            effective_pub = max(d for d in (pub_d, url_d) if d is not None) if (pub_d or url_d) else None
            if not effective_pub or effective_pub > asof:
                future_blocked += 1
                continue
            collected.append({
                "announcementId": aid,
                "title": re.sub(r"<[^>]+>", "", str(a.get("announcementTitle") or "")).strip(),
                "published_date": effective_pub.isoformat(),
                "url": f"https://static.cninfo.com.cn/{adj_url.lstrip('/')}" if adj_url else None,
                "source": "cninfo_hisAnnouncement",
            })
        if len(seen_ids) >= int(payload.get("totalAnnouncement") or 0):
            break

    return {
        "status": "AVAILABLE" if collected else "NOT_AVAILABLE",
        "orgId": org_id,
        "zwjc": org.get("zwjc"),
        "count": len(collected),
        "future_blocked": future_blocked,
        "announcements": sorted(collected, key=lambda x: x["published_date"], reverse=True),
    }


def _fetch_eastmoney_business_pit(
    code: str,
    asof: date,
    max_disclosed_report_date: Optional[date] = None,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    ex = "SH" if code.startswith("sh.") else ("SZ" if code.startswith("sz.") else "BJ")
    em_code = f"{ex}{code_to_digits(code)}"
    url = f"https://emweb.securities.eastmoney.com/PC_HSF10/BusinessAnalysis/PageAjax?code={em_code}"
    body, meta = http_request_cached(url, cache_dir=cache_dir)
    if not body or meta.get("status") != 200:
        return {"status": "NOT_AVAILABLE", "reason": meta.get("error") or "http_failed", "segments": []}
    try:
        data = json.loads(body)
    except Exception:
        return {"status": "NOT_AVAILABLE", "reason": "invalid_json", "segments": []}

    raw_rows = data.get("zygcfx") or []
    pit_rows = []
    future_blocked = 0
    for r in raw_rows:
        rd = parse_date(r.get("REPORT_DATE"))
        if not rd:
            continue
        cutoff_rd = max_disclosed_report_date if max_disclosed_report_date else asof
        if rd > cutoff_rd:
            future_blocked += 1
            continue
        pit_rows.append((rd, r))

    if not pit_rows:
        return {
            "status": "NOT_AVAILABLE",
            "reason": f"No Eastmoney zygcfx rows with REPORT_DATE <= {asof.isoformat()}",
            "future_blocked": future_blocked,
            "segments": [],
        }

    latest_rd = max(rd for rd, _ in pit_rows)
    latest_rows = [r for rd, r in pit_rows if rd == latest_rd]
    product_segments = []
    for r in latest_rows:
        mbi_ratio = safe_float(r.get("MBI_RATIO"))
        gr = safe_float(r.get("GROSS_RATES"))
        product_segments.append({
            "mainop_type": r.get("MAINOP_TYPE"),
            "item_name": r.get("ITEM_NAME"),
            "revenue": safe_float(r.get("MAIN_BUSINESS_INCOME")),
            "revenue_ratio_pct": round(mbi_ratio * 100, 2) if mbi_ratio is not None and mbi_ratio <= 1.5 else mbi_ratio,
            "gross_margin_pct": round(gr * 100, 2) if gr is not None and abs(gr) <= 1.5 else gr,
        })
    return {
        # REPORT_DATE is not publication time, and this endpoint exposes no
        # NOTICE_DATE or immutable historical versions. Keep for audit only.
        "status": "PIT_UNVERIFIED",
        "report_date": latest_rd.isoformat(),
        "lag_days": (asof - latest_rd).days,
        "pit_notice_caveat": "Eastmoney zygcfx provides REPORT_DATE without NOTICE_DATE or immutable historical versions; retained for audit only, excluded from strict PIT beneficiary scoring.",
        "future_blocked": future_blocked,
        "segments": product_segments,
        "source_url": url,
    }


def _fetch_sina_ipo_business_scope(code: str, asof: date, cache_dir: Optional[Path] = None) -> Dict[str, Any]:
    digits = code_to_digits(code)
    url = f"https://vip.stock.finance.sina.com.cn/corp/go.php/vCI_CorpInfo/stockid/{digits}.phtml"
    body, meta = http_request_cached(url, cache_dir=cache_dir, encoding="gbk")
    if not body or meta.get("status") != 200:
        return {"status": "NOT_AVAILABLE", "reason": meta.get("error")}
    ipo_m = re.search(r"上市日期.*?(\d{4}-\d{2}-\d{2})", body, re.S)
    ipo_d = parse_date(ipo_m.group(1)) if ipo_m else None
    if not ipo_d or ipo_d > asof:
        return {"status": "NOT_AVAILABLE", "reason": "ipoDate missing or after asof_date"}
    biz_m = re.search(r"主营业务：</td>\s*<td[^>]*>(.*?)</td>", body, re.S)
    biz_text = re.sub(r"<[^>]+>", " ", biz_m.group(1)).strip() if biz_m else ""
    biz_text = re.sub(r"\s+", " ", biz_text)
    if not biz_text:
        return {"status": "NOT_AVAILABLE", "reason": "no_main_business_field"}
    return {
        "status": "AVAILABLE",
        "ipo_date": ipo_d.isoformat(),
        "main_business_summary": biz_text,
        "source_url": url,
        "caveat": "Sina CorpInfo main business summary reflects current/registered main business profile without historical edit timestamps; use only as secondary context alongside dated Cninfo filings.",
    }


def _classify_beneficiary_evidence(
    *,
    has_structured_match: bool,
    matched_revenue_pct: float,
    has_order_or_project_match: bool,
    has_order_activity_match: bool = False,
    has_periodic_report_pit: bool = False,
    has_periodic_report_body_match: bool,
    has_filing_kw_match: bool,
    has_fulltext_body_match: bool,
    has_profile_kw_match: bool,
) -> tuple[str, str]:
    """Classify issuer benefit without treating announcement titles as proof."""
    if has_structured_match and matched_revenue_pct >= 20.0:
        return "DIRECT_BUSINESS", "A_VERIFIED"
    if has_order_or_project_match:
        return "DISCLOSED_ORDER", "B_AUTHORITATIVE"
    if has_order_activity_match:
        return "ORDER_ACTIVITY_DISCLOSED", "B_BUSINESS_ACTIVITY"
    # A filing title is only a retrieval hint. Direct-business evidence needs
    # structured PIT revenue data or an actual keyword hit in a dated report body.
    if has_structured_match or has_periodic_report_body_match:
        return "DIRECT_BUSINESS", "B_AUTHORITATIVE"
    if has_filing_kw_match or has_fulltext_body_match:
        return "PRODUCT_TECH_RELATED", "C_PARTIAL"
    if has_profile_kw_match:
        return "CONCEPT_ONLY", "C_PARTIAL"
    return "UNVERIFIED", "NOT_AVAILABLE"


def trace_beneficiary_evidence(
    code: str,
    asof_date: str,
    policy_keywords: Optional[List[str]] = None,
    *,
    max_disclosed_report_date: Optional[str] = None,
    inspect_fulltext: bool = True,
    max_fulltext_pdfs: int = 12,
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Trace genuine PIT beneficiary evidence from Cninfo filings (with real PDF text extraction) + Eastmoney zygcfx."""
    normed = norm_code(code)
    asof = parse_date(asof_date)
    if not normed or not asof:
        return {
            "code": code,
            "asof_date": asof_date,
            "beneficiary_status": "UNVERIFIED",
            "confidence_level": "NOT_AVAILABLE",
            "reason": "invalid_stock_code_or_date",
            "evidence_records": [],
        }

    keywords = [k.strip() for k in (policy_keywords or []) if str(k).strip()]
    cninfo = _fetch_cninfo_announcements_pit(normed, asof, cache_dir=cache_dir)
    max_rd = parse_date(max_disclosed_report_date) if max_disclosed_report_date else None
    em_biz = _fetch_eastmoney_business_pit(normed, asof, max_disclosed_report_date=max_rd, cache_dir=cache_dir)
    sina_biz = _fetch_sina_ipo_business_scope(normed, asof, cache_dir=cache_dir)

    evidence_records: List[Dict[str, Any]] = []
    matched_revenue_pct = 0.0
    has_structured_match = False
    has_order_or_project_match = False
    has_order_activity_match = False
    has_periodic_report_pit = False
    has_periodic_report_body_match = False
    has_filing_kw_match = False
    has_fulltext_body_match = False
    has_profile_kw_match = False

    # 1. Check structured PIT revenue breakdown (zygcfx)
    if em_biz.get("status") == "AVAILABLE":
        for seg in em_biz.get("segments", []):
            iname = str(seg.get("item_name") or "")
            if keywords and any(kw in iname for kw in keywords):
                has_structured_match = True
                ratio = safe_float(seg.get("revenue_ratio_pct")) or 0.0
                if str(seg.get("mainop_type")) in ("1", "2", "产品", "行业", "按产品分类", "按行业分类"):
                    matched_revenue_pct = max(matched_revenue_pct, ratio)
                evidence_records.append({
                    "source": "eastmoney_zygcfx_pit",
                    "evidence_grade": "A_STRUCTURED_REVENUE_PIT",
                    "report_date": em_biz.get("report_date"),
                    "published_date": em_biz.get("report_date"),
                    "title": f"主营构成({seg.get('mainop_type')}): {iname} 营收占比 {ratio:.2f}%",
                    "revenue_ratio_pct": ratio,
                    "url": em_biz.get("source_url"),
                })

    # 2. Check Cninfo historical announcements/reports strictly <= asof AND inspect PDF body text
    periodic_kws = ("年度报告", "半年度报告", "季度报告", "募集说明书", "招股说明书")
    order_kws = ("合同", "订单", "中标", "投资", "扩产", "项目")
    candidate_anns: List[Dict[str, Any]] = []

    for ann in cninfo.get("announcements", []):
        title = ann.get("title", "")
        is_periodic = any(pk in title for pk in periodic_kws)
        kw_hits = [kw for kw in keywords if kw in title]
        # A title is a retrieval hint, never proof of an awarded order.
        is_order = False
        if is_periodic:
            has_periodic_report_pit = True
            candidate_anns.append({
                "source": "cninfo_hisAnnouncement",
                "evidence_grade": "B_FILING_ANNOUNCEMENT_PIT",
                "published_date": ann["published_date"],
                "title": title,
                "is_periodic": True,
                "url": ann["url"],
            })
        else:
            # Retrieve material financing, investment and cooperation notices
            # even when their title does not contain the policy keyword. These
            # are timeline evidence candidates, not proof of customer orders.
            event_terms = (
                "非公开发行", "定向增发", "发行股票", "募集资金", "配套融资",
                "重大合同", "战略合作", "合资", "增资", "收购", "资产重组",
                "项目投资", "扩产", "产能", "中标", "订单", "框架协议",
            )
            event_hits = [term for term in event_terms if term in title]
            if kw_hits:
                has_filing_kw_match = True
            if kw_hits or event_hits:
                candidate_anns.append({
                    "source": "cninfo_hisAnnouncement",
                    "evidence_grade": "B_FILING_ANNOUNCEMENT_PIT",
                    "published_date": ann["published_date"],
                    "title": title,
                    "is_periodic": False,
                    "matched_keywords": kw_hits,
                    "matched_event_terms": event_hits,
                    "is_material_event": bool(event_hits),
                    "url": ann["url"],
                })

    candidate_announcement_count = len(candidate_anns)
    candidate_periodic_report_count = sum(1 for x in candidate_anns if x.get("is_periodic"))
    candidate_keyword_filing_count = sum(1 for x in candidate_anns if not x.get("is_periodic"))

    # Extract actual PDF text from the selected PIT filings.
    inspected_fulltext = 0
    extracted_ok = 0
    inspected_titles: List[str] = []
    all_body_hits: List[str] = []
    if inspect_fulltext and candidate_anns:
        # Inspect one topic-specific filing plus multiple latest periodic reports.
        # This avoids letting a single unreadable PDF hide the issuer's earlier annual/quarterly evidence.
        to_inspect = _select_cninfo_fulltext_candidates(candidate_anns, max_fulltext_pdfs)
        to_inspect_urls = {x["url"] for x in to_inspect if x.get("url")}
        for rec in candidate_anns:
            url = rec.get("url")
            if url and url in to_inspect_urls and inspected_fulltext < max(1, int(max_fulltext_pdfs)):
                inspected_fulltext += 1
                inspected_titles.append(str(rec.get("title") or ""))
                pdf_info = _extract_cninfo_pdf_excerpt(url, keywords, cache_dir=cache_dir)
                rec["text_extraction_status"] = pdf_info.get("text_extraction_status")
                rec["text_extraction_backend"] = pdf_info.get("backend")
                metric_contexts = pdf_info.get("financial_metric_contexts") or []
                if rec.get("is_periodic") and metric_contexts:
                    rec["financial_metric_contexts"] = metric_contexts
                if pdf_info.get("extracted_report_period"):
                    rec["extracted_report_period"] = pdf_info["extracted_report_period"]
                if pdf_info.get("text_extraction_status") == "EXTRACTED_TEXT":
                    extracted_ok += 1
                    rec["body_excerpt"] = pdf_info.get("body_excerpt")
                    bhits = pdf_info.get("body_keyword_hits") or []
                    rec["body_keyword_hits"] = bhits
                    if bhits:
                        has_fulltext_body_match = True
                        if rec.get("is_periodic"):
                            business_hits = pdf_info.get("body_business_context_hits") or []
                            if business_hits:
                                has_periodic_report_body_match = True
                                rec["business_context_hits"] = business_hits
                                rec["evidence_grade"] = "B_FILING_BUSINESS_CONTEXT_PIT"
                            else:
                                rec["evidence_grade"] = "C_FILING_KEYWORD_CONTEXT_PIT"
                        else:
                            rec["evidence_grade"] = "C_FILING_KEYWORD_CONTEXT_PIT"
                        for k in bhits:
                            if k not in all_body_hits:
                                all_body_hits.append(k)
                    # Require actual PIT document-body evidence before labeling an order.
                    body = str(pdf_info.get("body_excerpt") or "")
                    # Do not combine unrelated keyword and contract hits from different sentences.
                    order_context_hits = pdf_info.get("body_order_context_hits")
                    if order_context_hits is None:
                        order_context_hits = _find_order_context_hits(body, keywords)
                    if order_context_hits:
                        contract_hits = [hit for hit in order_context_hits
                                         if hit.get("evidence_type") == "CUSTOMER_CONTRACT_OR_AWARD"]
                        activity_hits = [hit for hit in order_context_hits
                                         if hit.get("evidence_type") == "ORDER_ACTIVITY_TREND"]
                        if contract_hits:
                            has_order_or_project_match = True
                        if activity_hits:
                            has_order_activity_match = True
                        rec["order_body_verified"] = bool(contract_hits)
                        rec["order_activity_body_verified"] = bool(activity_hits)
                        rec["order_body_context_hits"] = order_context_hits
                        rec["order_body_term_hits"] = sorted({
                            term for hit in order_context_hits
                            for term in str(hit.get("order_term_hits") or "").split("、") if term
                        })
            rec.pop("is_periodic", None)
            evidence_records.append(rec)
    else:
        for rec in candidate_anns:
            rec.pop("is_periodic", None)
            evidence_records.append(rec)

    # 3. Secondary check against Sina profile when structured zygcfx lacks coverage on asof
    if sina_biz.get("status") == "AVAILABLE":
        mb = sina_biz.get("main_business_summary", "")
        sina_hits = [kw for kw in keywords if kw in mb]
        if sina_hits:
            has_profile_kw_match = True
            evidence_records.append({
                "source": "sina_vCI_CorpInfo",
                "evidence_grade": "C_PROFILE_STATIC_CONTEXT",
                "published_date": sina_biz.get("ipo_date"),
                "title": f"主营业务摘要匹配{sina_hits}: {mb[:120]}",
                "url": sina_biz.get("source_url"),
                "caveat": sina_biz.get("caveat"),
            })

    # A filing title is only a retrieval hint, never proof of direct business benefit.
    b_status, conf = _classify_beneficiary_evidence(
        has_structured_match=has_structured_match,
        matched_revenue_pct=matched_revenue_pct,
        has_order_or_project_match=has_order_or_project_match,
        has_order_activity_match=has_order_activity_match,
        has_periodic_report_pit=has_periodic_report_pit,
        has_periodic_report_body_match=has_periodic_report_body_match,
        has_filing_kw_match=has_filing_kw_match,
        has_fulltext_body_match=has_fulltext_body_match,
        has_profile_kw_match=has_profile_kw_match,
    )

    return {
        "code": normed,
        "company_name": cninfo.get("zwjc"),
        "asof_date": asof.isoformat(),
        "beneficiary_status": b_status,
        "confidence_level": conf,
        "matched_revenue_ratio_pct": round(matched_revenue_pct, 2) if has_structured_match else None,
        "cninfo_announcements_pit_count": cninfo.get("count", 0),
        "content_extraction_summary": {
            "announcements_inspected_fulltext": inspected_fulltext,
            "fulltext_pdf_limit": max(1, int(max_fulltext_pdfs)),
            "candidate_announcement_count": candidate_announcement_count,
            "candidate_periodic_report_count": candidate_periodic_report_count,
            "candidate_keyword_filing_count": candidate_keyword_filing_count,
            "inspected_titles": inspected_titles,
            "fulltext_extracted_count": extracted_ok,
            "financial_metric_contexts_count": sum(len(x.get("financial_metric_contexts") or []) for x in evidence_records),
            "body_keyword_hits": all_body_hits,
            "extractor_backends_available": [name for name, binary in (("pdftotext_layout", shutil.which("pdftotext")), ("mupdf_text", shutil.which("mutool")), ("ghostscript_txtwrite", shutil.which("gs"))) if binary],
            "extractor_backends_used": sorted({x.get("text_extraction_backend") for x in evidence_records if x.get("text_extraction_backend")}),
        },
        "eastmoney_zygcfx_status": em_biz.get("status"),
        "eastmoney_zygcfx_report_date": em_biz.get("report_date"),
        "eastmoney_zygcfx_gap_reason": None if em_biz.get("status") == "AVAILABLE" else em_biz.get("reason"),
        "evidence_records": evidence_records[:12],
    }
