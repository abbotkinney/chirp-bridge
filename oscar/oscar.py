#!/usr/bin/env python3
"""Oscar: $0-only resource ledger with atomic quota admission. Python stdlib only."""
import argparse, json, os, sqlite3, sys, time, uuid
from pathlib import Path

DB = Path(os.environ.get("OSCAR_DB", "oscar-data/oscar.sqlite3"))
KINDS = {"compute_seconds", "bandwidth_bytes", "api_calls", "storage_bytes", "sandbox_minutes"}

def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=15000")
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("""CREATE TABLE IF NOT EXISTS pools(
      id TEXT PRIMARY KEY, provider TEXT NOT NULL, resource TEXT NOT NULL,
      capacity REAL NOT NULL CHECK(capacity > 0), used REAL NOT NULL DEFAULT 0,
      reserved REAL NOT NULL DEFAULT 0, unit TEXT NOT NULL, period TEXT NOT NULL,
      resets_at INTEGER, verified_at INTEGER, source TEXT NOT NULL,
      free_only INTEGER NOT NULL DEFAULT 1, enabled INTEGER NOT NULL DEFAULT 1,
      UNIQUE(provider,resource))""")
    c.execute("""CREATE TABLE IF NOT EXISTS ledger(
      id TEXT PRIMARY KEY, pool_id TEXT NOT NULL, action TEXT NOT NULL,
      amount REAL NOT NULL CHECK(amount > 0), task TEXT NOT NULL,
      note TEXT NOT NULL, created_at INTEGER NOT NULL)""")
    c.execute("CREATE INDEX IF NOT EXISTS ledger_pool_action ON ledger(pool_id,action)")
    return c

def out(value, code=0):
    print(json.dumps(value, indent=2, sort_keys=True))
    raise SystemExit(code)

def add(a):
    if a.capacity <= 0 or not a.source.strip():
        out({"error":"positive capacity and evidence source required"},2)
    c=db()
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute("""INSERT INTO pools(id,provider,resource,capacity,unit,period,resets_at,verified_at,source)
          VALUES(?,?,?,?,?,?,?,?,?)""",
          (uuid.uuid4().hex[:12],a.provider,a.resource,a.capacity,a.unit,a.period,a.resets_at,int(time.time()),a.source))
        c.commit()
    except sqlite3.IntegrityError as e:
        c.rollback(); out({"error":str(e)},2)
    out({"status":"registered","provider":a.provider,"resource":a.resource,"billing":"$0-only"})

def record(a):
    if a.amount <= 0: out({"error":"amount must be positive"},2)
    c=db()
    try:
        c.execute("BEGIN IMMEDIATE")
        p=c.execute("SELECT * FROM pools WHERE id=? AND enabled=1",(a.pool,)).fetchone()
        if not p: c.rollback(); out({"error":"pool missing or disabled"},2)
        free=p["capacity"]-p["used"]-p["reserved"]
        if a.amount > free:
            c.rollback(); out({"status":"refused","reason":"hard quota ceiling; paid fallback disabled","available":max(0,free)},3)
        c.execute("UPDATE pools SET used=used+? WHERE id=?",(a.amount,a.pool))
        c.execute("INSERT INTO ledger VALUES(?,?,?,?,?,?,?)",(uuid.uuid4().hex,a.pool,"usage",a.amount,a.task,a.note,int(time.time())))
        c.commit()
    except Exception:
        c.rollback(); raise
    out({"status":"recorded","amount":a.amount,"remaining":free-a.amount})

def reserve(a):
    if a.amount <= 0: out({"error":"amount must be positive"},2)
    c=db()
    try:
        c.execute("BEGIN IMMEDIATE")
        p=c.execute("SELECT * FROM pools WHERE id=? AND enabled=1",(a.pool,)).fetchone()
        if not p: c.rollback(); out({"error":"pool missing or disabled"},2)
        free=p["capacity"]-p["used"]-p["reserved"]
        if a.amount > free:
            c.rollback(); out({"status":"refused","reason":"insufficient free capacity; paid fallback disabled","available":max(0,free)},3)
        rid=uuid.uuid4().hex
        c.execute("UPDATE pools SET reserved=reserved+? WHERE id=?",(a.amount,a.pool))
        c.execute("INSERT INTO ledger VALUES(?,?,?,?,?,?,?)",(rid,a.pool,"reserve",a.amount,a.task,"",int(time.time())))
        c.commit()
    except Exception:
        c.rollback(); raise
    out({"status":"reserved","reservation_id":rid,"remaining":free-a.amount})

def settle(a):
    c=db()
    try:
        c.execute("BEGIN IMMEDIATE")
        r=c.execute("SELECT * FROM ledger WHERE id=? AND action='reserve'",(a.reservation,)).fetchone()
        if not r: c.rollback(); out({"error":"reservation not found"},2)
        already=c.execute("SELECT action FROM ledger WHERE note=? AND action IN ('consume','release')",("settled "+a.reservation,)).fetchone()
        if already:
            c.rollback(); out({"status":"refused","reason":"reservation already settled","settled_as":already["action"]},3)
        p=c.execute("SELECT * FROM pools WHERE id=?",(r["pool_id"],)).fetchone()
        if not p or p["reserved"] < r["amount"]:
            c.rollback(); out({"error":"reservation ledger/pool mismatch; manual reconciliation required"},4)
        if a.action=="consume":
            c.execute("UPDATE pools SET reserved=reserved-?,used=used+? WHERE id=?",(r["amount"],r["amount"],r["pool_id"]))
        else:
            c.execute("UPDATE pools SET reserved=reserved-? WHERE id=?",(r["amount"],r["pool_id"]))
        c.execute("INSERT INTO ledger VALUES(?,?,?,?,?,?,?)",(uuid.uuid4().hex,r["pool_id"],a.action,r["amount"],r["task"],"settled "+a.reservation,int(time.time())))
        c.commit()
    except Exception:
        c.rollback(); raise
    out({"status":a.action,"amount":r["amount"],"reservation_id":a.reservation})

def report(a):
    c=db()
    rows=c.execute("SELECT * FROM pools ORDER BY provider,resource").fetchall()
    pools=[]
    for p in rows:
        avail=max(0,p["capacity"]-p["used"]-p["reserved"])
        pools.append({"id":p["id"],"provider":p["provider"],"resource":p["resource"],"capacity":p["capacity"],
          "used":p["used"],"reserved":p["reserved"],"available":avail,
          "utilization_pct":round(100*(p["used"]+p["reserved"])/p["capacity"],2),
          "unit":p["unit"],"period":p["period"],"resets_at":p["resets_at"],
          "verified_at":p["verified_at"],"source":p["source"],"billing":"$0-only","enabled":bool(p["enabled"])})
    out({"program":"Oscar","ethos":"authorized spare capacity only; never bypass limits","pools":pools,"pool_count":len(pools)})

def export_status(a):
    """Write a privacy-minimized, read-only dashboard snapshot."""
    from datetime import datetime, timezone
    c = db()
    rows = c.execute("SELECT resource,unit,period,capacity,used,reserved,enabled,verified_at,resets_at FROM pools ORDER BY resource,unit,period").fetchall()
    groups = {}
    for p in rows:
        key = (p["resource"], p["unit"], p["period"])
        g = groups.setdefault(key, {"resource":p["resource"],"unit":p["unit"],"period":p["period"],
            "capacity":0.0,"used":0.0,"reserved":0.0,"available":0.0,"pool_count":0,
            "enabled_pool_count":0,"latest_verification":None,"next_reset":None})
        g["capacity"] += p["capacity"]
        g["used"] += p["used"]
        g["reserved"] += p["reserved"]
        g["available"] += max(0,p["capacity"]-p["used"]-p["reserved"]) if p["enabled"] else 0
        g["pool_count"] += 1
        g["enabled_pool_count"] += int(bool(p["enabled"]))
        if p["verified_at"] is not None:
            g["latest_verification"] = max(g["latest_verification"] or 0,p["verified_at"])
        if p["resets_at"] is not None:
            g["next_reset"] = min(g["next_reset"] or p["resets_at"],p["resets_at"])
    resources=[]
    for g in groups.values():
        g["utilization_pct"] = round(100*(g["used"]+g["reserved"])/g["capacity"],2) if g["capacity"] else 0
        resources.append(g)
    now=int(time.time())
    payload={"schema_version":1,"generated_at":datetime.fromtimestamp(now,timezone.utc).isoformat(),
        "generated_at_unix":now,"source":"Oscar local ledger snapshot",
        "policy":{"budget_ceiling_usd":0,"paid_fallback":False,"overages_allowed":False},
        "summary":{"pool_count":len(rows),"enabled_pool_count":sum(int(bool(p["enabled"])) for p in rows),
          "resource_group_count":len(resources),"ledger_mode":"local_snapshot"},
        "resources":resources,
        "privacy":{"provider_names_included":False,"pool_ids_included":False,"task_names_included":False,
          "notes_included":False,"evidence_urls_included":False}}
    target=Path(a.output)
    target.parent.mkdir(parents=True,exist_ok=True)
    tmp=target.with_name(target.name+".tmp")
    tmp.write_text(json.dumps(payload,indent=2,sort_keys=True)+"\n",encoding="utf-8")
    tmp.replace(target)
    out({"status":"exported","output":str(target),"pool_count":len(rows),"privacy_minimized":True})

def disable(a):
    c=db(); c.execute("BEGIN IMMEDIATE")
    cur=c.execute("UPDATE pools SET enabled=0 WHERE id=?",(a.pool,)); c.commit()
    if not cur.rowcount: out({"error":"pool not found"},2)
    out({"status":"disabled","pool":a.pool})

def main():
    p=argparse.ArgumentParser(description="Oscar — free-resource joule thief")
    s=p.add_subparsers(dest="cmd",required=True)
    x=s.add_parser("add-pool"); x.add_argument("--provider",required=True); x.add_argument("--resource",required=True,choices=sorted(KINDS)); x.add_argument("--capacity",required=True,type=float); x.add_argument("--unit",required=True); x.add_argument("--period",default="monthly"); x.add_argument("--resets-at",type=int); x.add_argument("--source",required=True); x.set_defaults(fn=add)
    x=s.add_parser("record"); x.add_argument("--pool",required=True); x.add_argument("--amount",required=True,type=float); x.add_argument("--task",default="unspecified"); x.add_argument("--note",default=""); x.set_defaults(fn=record)
    x=s.add_parser("reserve"); x.add_argument("--pool",required=True); x.add_argument("--amount",required=True,type=float); x.add_argument("--task",required=True); x.set_defaults(fn=reserve)
    x=s.add_parser("settle"); x.add_argument("--reservation",required=True); x.add_argument("--action",choices=["consume","release"],required=True); x.set_defaults(fn=settle)
    x=s.add_parser("report"); x.set_defaults(fn=report)\n    x=s.add_parser("export-status"); x.add_argument("--output",default="dashboard/status.json"); x.set_defaults(fn=export_status)
    x=s.add_parser("disable"); x.add_argument("--pool",required=True); x.set_defaults(fn=disable)
    a=p.parse_args(); a.fn(a)

if __name__=="__main__": main()
