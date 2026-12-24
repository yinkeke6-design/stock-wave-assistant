#!/usr/bin/env python3
"""Resumable BaoStock PIT financial collector. SQLite is the durable checkpoint."""
from __future__ import annotations
import argparse,csv,gzip,json,os,socket,sqlite3,tempfile,time
from pathlib import Path
import baostock as bs

TABLES=("profit","growth","operation","balance","cash_flow")
METHODS={"profit":"query_profit_data","growth":"query_growth_data","operation":"query_operation_data","balance":"query_balance_data","cash_flow":"query_cash_flow_data"}
FIELDS=["table","code","pubDate","statDate","payload_json"]

def read_result(rs):
    if rs.error_code!="0": raise RuntimeError(f"{rs.error_code}: {rs.error_msg}")
    fields=list(rs.fields); rows=[]
    while rs.next(): rows.append(dict(zip(fields,rs.get_row_data())))
    return fields,rows

def login():
    rs=bs.login()
    if rs.error_code!="0": raise RuntimeError(f"BaoStock login failed: {rs.error_code} {rs.error_msg}")

def load_codes(linkage_path):
    opener=gzip.open if str(linkage_path).endswith(".gz") else open
    with opener(linkage_path,"rt",encoding="utf-8") as f: report=json.load(f)
    return sorted({str(e["linked_code"]).strip() for e in report.get("edges",[]) if e.get("linked_code")})

def init_checkpoint(path):
    db=sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS requests (request_key TEXT PRIMARY KEY, status TEXT NOT NULL, row_count INTEGER NOT NULL DEFAULT 0, error TEXT, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
    db.execute("CREATE TABLE IF NOT EXISTS rows (request_key TEXT NOT NULL, table_name TEXT NOT NULL, code TEXT NOT NULL, pubDate TEXT NOT NULL, statDate TEXT NOT NULL, payload_json TEXT NOT NULL, UNIQUE(request_key,code,pubDate,statDate,payload_json))")
    db.commit()
    return db

def export_atomic(db,path):
    out=Path(path); out.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=out.name+".",suffix=".tmp",dir=out.parent); os.close(fd)
    try:
        with gzip.open(tmp,"wt",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=FIELDS); w.writeheader()
            cur=db.execute("SELECT table_name,code,pubDate,statDate,payload_json FROM rows ORDER BY code,statDate,table_name,pubDate")
            for row in cur: w.writerow(dict(zip(FIELDS,row)))
        os.replace(tmp,out)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def persist_login_failure(db,output,summary_path,cp,error,shard_index,shard_count,start_year,end_year,assigned_count,universe_count):
    message=str(error)
    with db:
        db.execute("INSERT OR REPLACE INTO requests(request_key,status,row_count,error,updated_at) VALUES(?,?,?,?,CURRENT_TIMESTAMP)",("provider|login","failed",0,message))
    export_atomic(db,output)
    counts=dict(db.execute("SELECT status,COUNT(*) FROM requests GROUP BY status").fetchall())
    summary={"schema_version":2,"source":"BaoStock financial PIT APIs","shard_index":shard_index,"shard_count":shard_count,
             "universe_codes":universe_count,"assigned_codes":assigned_count,"start_year":start_year,"end_year":end_year,
             "tables":list(TABLES),"request_states":counts,"requests_expected":assigned_count*(end_year-start_year+1)*4*len(TABLES),
             "requests_attempted_this_run":0,"requests_skipped_from_checkpoint":0,"rows_written":db.execute("SELECT COUNT(*) FROM rows").fetchone()[0],
             "checkpoint":Path(cp).name,"csv_gzip":Path(output).name,"provider_login_status":"failed","provider_login_error":message,
             "error_samples":[{"request":"provider|login","error":message}],
             "empty_response_semantics":"empty means API returned successfully with zero valid rows; it is not proof that no filing existed.",
             "point_in_time_rule":"Use only pubDate <= event_date; select latest eligible pubDate per code/table/statDate."}
    sp=Path(summary_path); sp.parent.mkdir(parents=True,exist_ok=True)
    sp.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    return summary

def collect(linkage_path,output,summary_path,shard_index=0,shard_count=8,start_year=2007,end_year=2026,delay=0.25,checkpoint=None):
    if shard_count<1 or not 0<=shard_index<shard_count or start_year>end_year: raise ValueError("invalid shard/year range")
    codes=load_codes(linkage_path); assigned=[c for i,c in enumerate(codes) if i%shard_count==shard_index]
    cp=Path(checkpoint or (str(output)+".sqlite")); cp.parent.mkdir(parents=True,exist_ok=True)
    db=init_checkpoint(cp); socket.setdefaulttimeout(30)
    try:
        login()
    except Exception as exc:
        try:
            persist_login_failure(db,output,summary_path,cp,exc,shard_index,shard_count,start_year,end_year,len(assigned),len(codes))
        finally:
            db.close()
        raise SystemExit(f"BaoStock provider login blocked; checkpoint and failure summary saved: {exc}")
    errors=[]; attempted=skipped=0
    try:
        for ci,code in enumerate(assigned,1):
            for year in range(start_year,end_year+1):
                for quarter in range(1,5):
                    for table,method in METHODS.items():
                        key=f"{table}|{code}|{year}|{quarter}"
                        state=db.execute("SELECT status FROM requests WHERE request_key=?",(key,)).fetchone()
                        if state and state[0] in ("success","empty"):
                            skipped+=1; continue
                        attempted+=1; last=None
                        for attempt in range(1,4):
                            try:
                                fields,rows=read_result(getattr(bs,method)(code=code,year=year,quarter=quarter))
                                if not {"code","pubDate","statDate"}.issubset(fields): raise RuntimeError(f"{method} missing PIT fields: {fields}")
                                valid=[r for r in rows if r.get("pubDate") and r.get("statDate")]
                                with db:
                                    db.execute("DELETE FROM rows WHERE request_key=?",(key,))
                                    db.executemany("INSERT OR IGNORE INTO rows VALUES (?,?,?,?,?,?)",[(key,table,code,r["pubDate"],r["statDate"],json.dumps(r,ensure_ascii=False,separators=(",",":"))) for r in valid])
                                    db.execute("INSERT OR REPLACE INTO requests(request_key,status,row_count,error,updated_at) VALUES(?,?,?,?,CURRENT_TIMESTAMP)",(key,"success" if valid else "empty",len(valid),None))
                                break
                            except Exception as exc:
                                last=str(exc)
                                with db: db.execute("INSERT OR REPLACE INTO requests(request_key,status,row_count,error,updated_at) VALUES(?,?,?,?,CURRENT_TIMESTAMP)",(key,"failed",0,last))
                                if attempt<3:
                                    try: bs.logout()
                                    except Exception: pass
                                    time.sleep(attempt*2); login()
                        else:
                            if len(errors)<30: errors.append({"request":key,"error":last})
                        time.sleep(delay)
            if ci%25==0 or ci==len(assigned): print(f"[PROGRESS] shard={shard_index}/{shard_count} codes={ci}/{len(assigned)} attempted={attempted} skipped={skipped}",flush=True)
    finally:
        try: bs.logout()
        except Exception: pass
    export_atomic(db,output)
    counts=dict(db.execute("SELECT status,COUNT(*) FROM requests GROUP BY status").fetchall())
    row_count=db.execute("SELECT COUNT(*) FROM rows").fetchone()[0]; db.close()
    total=len(assigned)*(end_year-start_year+1)*4*len(TABLES)
    summary={"schema_version":2,"source":"BaoStock financial PIT APIs","shard_index":shard_index,"shard_count":shard_count,"universe_codes":len(codes),"assigned_codes":len(assigned),"start_year":start_year,"end_year":end_year,"tables":list(TABLES),"request_states":counts,"requests_expected":total,"requests_attempted_this_run":attempted,"requests_skipped_from_checkpoint":skipped,"rows_written":row_count,"checkpoint":cp.name,"csv_gzip":Path(output).name,"error_samples":errors,"empty_response_semantics":"empty means API returned successfully with zero valid rows; it is not proof that no filing existed.","point_in_time_rule":"Use only pubDate <= event_date; select latest eligible pubDate per code/table/statDate."}
    sp=Path(summary_path); sp.parent.mkdir(parents=True,exist_ok=True); sp.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in summary.items() if k!="error_samples"},ensure_ascii=False,indent=2),flush=True)
    failed=counts.get("failed",0)
    if failed/max(total,1)>0.02: raise SystemExit(f"Financial collection failure rate too high: {failed}/{total}")
    return summary

def main():
    p=argparse.ArgumentParser(); p.add_argument("--linkage",required=True); p.add_argument("--output",required=True); p.add_argument("--summary",required=True)
    p.add_argument("--shard-index",type=int,default=0); p.add_argument("--shard-count",type=int,default=8)
    p.add_argument("--start-year",type=int,default=2007); p.add_argument("--end-year",type=int,default=2026); p.add_argument("--delay",type=float,default=0.25); p.add_argument("--checkpoint")
    a=p.parse_args(); collect(a.linkage,a.output,a.summary,a.shard_index,a.shard_count,a.start_year,a.end_year,a.delay,a.checkpoint)
if __name__=="__main__": main()
