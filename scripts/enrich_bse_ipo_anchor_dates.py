#!/usr/bin/env python3
"""Extract explicit first-listing dates from CNINFO IPO anchor PDFs for BSE candidates."""
from __future__ import annotations
import argparse,hashlib,json
from pathlib import Path
try:\n    from .enrich_bse_delisted_candidate_dates import download_pdf,_read_pdf,extract_ipo_date\nexcept ImportError:\n    from enrich_bse_delisted_candidate_dates import download_pdf,_read_pdf,extract_ipo_date

def sha256(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def enrich(anchors_jsonl:Path,output:Path,downloader=download_pdf,pdf_reader=_read_pdf,extractor=extract_ipo_date)->dict:
    output.mkdir(parents=True,exist_ok=True);pdf_dir=output/"raw-pdfs";pdf_dir.mkdir(parents=True,exist_ok=True)
    rows=[];hashes=[];errors=[]
    for line_no,line in enumerate(anchors_jsonl.read_text(encoding="utf-8").splitlines(),1):
        if not line.strip():continue
        anchor=json.loads(line);code=str(anchor.get("code") or "")
        try:
            url=str(anchor.get("document_url") or "")
            if not url.startswith("https://static.cninfo.com.cn/"):raise ValueError("non-CNINFO official PDF URL")
            raw=downloader(url)
            if not raw.startswith(b"%PDF"):raise ValueError("CNINFO anchor document is not a PDF")
            text,pages=pdf_reader(raw);parsed=extractor(text);digest=sha256(raw)
            pdf_path=pdf_dir/f"{code}-{anchor.get('announcement_id','ipo')}.pdf";pdf_path.write_bytes(raw)
            published=anchor.get("source_public_at")
            evidence={
                "published_at":published,"document_id":anchor.get("announcement_id"),
                "document_title":anchor.get("announcement_title"),"source_field":"announcementTime",
                "publisher":"cninfo","url":url,"source_payload_sha256":anchor.get("source_payload_sha256"),
            }
            rows.append({**anchor,**parsed,"source_public_at":published,
                "source_public_at_verified":bool(anchor.get("source_public_at_verified") and published and anchor.get("announcement_id") and anchor.get("source_payload_sha256")),
                "source_publication_evidence":evidence,"source_pdf_sha256":digest,
                "source_pdf_bytes":len(raw),"source_pdf_pages":pages,"source_pdf_path":str(pdf_path.relative_to(output))})
            hashes.append({"code":code,"announcement_id":anchor.get("announcement_id"),"sha256":digest,"path":str(pdf_path.relative_to(output))})
        except Exception as exc:
            errors.append({"line":line_no,"code":code,"error":f"{type(exc).__name__}: {exc}"})
            rows.append({**anchor,"ipoDate":None,"ipoDate_verified":False,
                "source_public_at_verified":False,"pdf_status":"fetch_or_extract_failed"})
    body="".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in sorted(rows,key=lambda x:(x.get("code",""),x.get("announcement_id","")))).encode()
    (output/"bse_ipo_anchor_dates.jsonl").write_bytes(body)
    manifest={"schema":"longxing.bse-ipo-anchor-date-enrichment.v1","source":"CNINFO official IPO anchor PDF",
        "input_rows":len(rows),"rows_with_verified_ipoDate":sum(x.get("ipoDate_verified") is True for x in rows),
        "rows_with_verified_publication":sum(x.get("source_public_at_verified") is True for x in rows),
        "errors":errors,"pdf_hashes":hashes,
        "output_jsonl":{"path":"bse_ipo_anchor_dates.jsonl","rows":len(rows),"sha256":sha256(body)},
        "limitation":"Only explicit IPO/listing-date language in official CNINFO PDFs is accepted; announcement publication time is preserved separately and never substituted for IPO date."}
    (output/"bse_ipo_anchor_dates_manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(manifest,ensure_ascii=False,indent=2));return manifest

def main():
    p=argparse.ArgumentParser();p.add_argument("--anchors-jsonl",required=True);p.add_argument("--output",required=True);a=p.parse_args()
    report=enrich(Path(a.anchors_jsonl),Path(a.output));return 0 if not report["errors"] else 1
if __name__=="__main__":raise SystemExit(main())
