import hashlib
import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator
from uuid import uuid4
import httpx
from .models import ROOT, Decision, Meeting, Project, Scope, Settings, Trace
from .agents import pipeline, render
from .gateway import Runtime, unsafe

Row=dict[str,Any]

class Problem(Exception):
    def __init__(self,message:str,code:int=409):
        super().__init__(message)
        self.code=code

def uid() -> str:
    return str(uuid4())

def one(db:sqlite3.Connection,sql:str,*args:object) -> Row:
    row=db.execute(sql,args).fetchone()
    if not row:
        raise Problem("Record not found",404)
    return dict(row)

def project(db:sqlite3.Connection,p:str) -> Row:
    row=one(db,"SELECT * FROM projects WHERE id=?",p)
    if row["hourly_rate"] is None and row["currency"]=="USD":
        row["hourly_rate"]=row["hourly_rate_usd"]
    return row

def version(db:sqlite3.Connection,p:str,v:str) -> Row:
    return one(db,"SELECT * FROM sow_versions WHERE project_id=? AND id=?",p,v)

def notes(db:sqlite3.Connection,p:str) -> list[str]:
    return [r[0] for r in db.execute("SELECT feedback_note FROM sow_learnings WHERE project_id=? AND is_active=1 ORDER BY rowid",(p,))]

def save(db:sqlite3.Connection,p:str,m:str,num:int,s:Scope) -> str:
    v=uid()
    db.execute("INSERT INTO sow_versions(id,project_id,transcript_id,version_number,status,sow_document_json) VALUES(?,?,?,?,'REVIEW_PENDING',?)",
               (v,p,m,num,s.model_dump_json()))
    db.execute("UPDATE projects SET owner=NULL,status='REVIEW_PENDING',current_version=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(num,p))
    return v

class Store:
    def __init__(self,cfg:Settings):
        self.cfg=cfg

    @contextmanager
    def tx(self,write:bool=False) -> Iterator[sqlite3.Connection]:
        db=sqlite3.connect(self.cfg.sow_db,timeout=3)
        db.row_factory=sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    def init(self) -> None:
        self.cfg.sow_db.parent.mkdir(exist_ok=True,parents=True)
        with self.tx() as db:
            db.executescript("BEGIN IMMEDIATE;\n"+(ROOT/"app/001.sql").read_text()+"\nCOMMIT;")

        with self.tx(True) as db:
            if "currency" not in {r[1] for r in db.execute("PRAGMA table_info(projects)")}:
                for statement in (ROOT/"app/002.sql").read_text().splitlines():
                    db.execute(statement)

    def add(self,db:sqlite3.Connection,p:str,m:Meeting) -> str:
        info=project(db,p)
        if info["owner"]:
            raise Problem("Processing in progress")
        if len(m.raw_text.encode())>self.cfg.sow_max_bytes:
            raise Problem("Transcript exceeds byte limit",413)
        approved=db.execute("SELECT 1 FROM sow_versions WHERE project_id=? AND status='APPROVED'",(p,)).fetchone()
        if bool(approved)!=m.is_followup:
            raise Problem("Follow-ups require an approved baseline. Use initial meetings before approval.")
        key=uid()
        digest=hashlib.sha256(" ".join(m.raw_text.casefold().split()).encode()).hexdigest()
        n=db.execute("SELECT count(*) FROM transcripts WHERE project_id=?",(p,)).fetchone()[0]+1
        try:
            db.execute("""INSERT INTO transcripts(id,project_id,meeting_number,meeting_title,meeting_date,is_followup,
                       raw_text,metadata,fingerprint,token_estimate) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                       (key,p,n,m.meeting_title,m.meeting_date.isoformat(),m.is_followup,m.raw_text,
                        m.model_dump_json(exclude={"raw_text"}),digest,(len(m.raw_text)+3)//4))
        except sqlite3.IntegrityError:
            raise Problem("Duplicate meeting transcript") from None
        db.execute("UPDATE projects SET status='TRANSCRIPT_UPLOADED',updated_at=CURRENT_TIMESTAMP WHERE id=?",(p,))
        return key

    def create(self,item:Project) -> str:
        p=uid()
        with self.tx(True) as db:
            rate=item.hourly_rate
            if item.currency=="USD":
                rate=rate or item.hourly_rate_usd or self.cfg.sow_hourly_rate
            db.execute("INSERT INTO projects(id,client_name,project_title,hourly_rate_usd,currency,hourly_rate,status) VALUES(?,?,?,?,?,?,'TRANSCRIPT_UPLOADED')",
                       (p,item.client_name,item.project_title,rate if item.currency=="USD" else None,item.currency,rate))
            for m in item.meetings:
                self.add(db,p,m)
        return p

    def list_projects(self) -> list[Row]:
        with self.tx() as db:
            return [dict(r) for r in db.execute("SELECT id,project_title,client_name,current_version,status FROM projects ORDER BY rowid DESC")]

    def detail(self,p:str) -> Row:
        with self.tx() as db:
            obj=project(db,p)
            obj.pop("owner")
            for table in ["transcripts","sow_versions","sow_learnings"]:
                obj[table]=[dict(r) for r in db.execute(f"SELECT * FROM {table} WHERE project_id=? ORDER BY rowid DESC",(p,))]
            for v in obj["sow_versions"]:
                v["scope"]=json.loads(v.pop("sow_document_json"))
                v["decisions"]=[dict(r) for r in db.execute("SELECT * FROM decisions WHERE version_id=?",(v["id"],))]
            obj["agents"]=[json.loads(r[0]) for r in db.execute("SELECT payload FROM llm_telemetry WHERE project_id=? ORDER BY rowid DESC LIMIT 12",(p,))]
            return obj

    async def process(self,p:str,client:httpx.AsyncClient) -> str:
        run=uid()
        with self.tx(True) as db:
            info=project(db,p)
            if info["owner"] and db.execute("SELECT unixepoch()-? < 3600",(info["started"],)).fetchone()[0]:
                raise Problem("Already processing")
            batch=db.execute("SELECT * FROM transcripts WHERE project_id=? AND processed=0 ORDER BY meeting_number",(p,)).fetchall()
            if not batch:
                raise Problem("No pending transcripts")
            prior=db.execute("SELECT version_number,sow_document_json FROM sow_versions WHERE project_id=? AND status='APPROVED' ORDER BY version_number DESC LIMIT 1",(p,)).fetchone()
            base=(prior[0],Scope.model_validate_json(prior[1])) if prior else None
            if not prior:
                batch=db.execute("SELECT * FROM transcripts WHERE project_id=? ORDER BY meeting_number",(p,)).fetchall()
            meetings={r["id"]:Meeting(**json.loads(r["metadata"]),raw_text=r["raw_text"]) for r in batch}
            amendments=notes(db,p)
            db.execute("UPDATE projects SET owner=?,started=unixepoch(),status='PROCESSING' WHERE id=?",(run,p))
        def record(t:Trace) -> None:
            with self.tx(True) as db:
                db.execute("INSERT INTO llm_telemetry(run_id,project_id,agent,payload) VALUES(?,?,?,?) ON CONFLICT(run_id,agent) DO UPDATE SET payload=excluded.payload",
                           (run,p,t.agent,t.model_dump_json()))
        try:
            s,segments=await pipeline(Runtime(self.cfg,client,record),meetings,info["project_title"],
                                      info["client_name"],info["hourly_rate"],base,amendments,info["currency"])
            with self.tx(True) as db:
                if project(db,p)["owner"]!=run:
                    raise Problem("Processing lease expired")
                db.executemany("INSERT OR IGNORE INTO segments VALUES(?,?,?)",[(a.meeting,a.offset,a.model_dump_json()) for a in segments])
                db.execute("UPDATE transcripts SET processed=1 WHERE project_id=?",(p,))
                return save(db,p,batch[-1]["id"],info["current_version"]+1,s)
        except BaseException:
            with self.tx(True) as db:
                db.execute("UPDATE projects SET status='FAILED',owner=NULL WHERE id=? AND owner=?",(p,run))
            raise

    def decide(self,p:str,v:str,action:str,d:Decision) -> str:
        with self.tx(True) as db:
            info=project(db,p)
            row=version(db,p,v)
            if info["current_version"]!=row["version_number"] or info["status"] in {"PROCESSING","TRANSCRIPT_UPLOADED","FAILED"}:
                raise Problem("Review the current version")
            edit=action=="request-changes"
            if action not in {"approve","reject","request-changes"} or (not edit and row["status"]!="REVIEW_PENDING"):
                raise Problem("Invalid review transition")
            if d.executive_summary and (not edit or unsafe(d.executive_summary)):
                raise Problem("Edit the summary using a safe revision",422)
            if action!="approve" and (not d.comments or unsafe(d.comments)):
                raise Problem("Provide a safe correction or rejection reason",422)
            event=uid()
            db.execute("INSERT INTO decisions(id,version_id,action,reviewer,comments) VALUES(?,?,?,?,?)",(event,v,action,d.reviewer,d.comments))
            if action=="approve":
                db.execute("UPDATE sow_versions SET status='APPROVED',approved_by=?,approved_at=CURRENT_TIMESTAMP WHERE id=?",(d.reviewer,v))
                db.execute("UPDATE projects SET status='APPROVED',updated_at=CURRENT_TIMESTAMP WHERE id=?",(p,))
            else:
                if row["status"]!="APPROVED":
                    db.execute("UPDATE sow_versions SET status='CHANGES_REQUESTED' WHERE id=?",(v,))
                if edit:
                    db.execute("INSERT INTO sow_learnings(id,project_id,source_event_id,feedback_note,rule_category) VALUES(?,?,?,?,?)",
                               (uid(),p,event,d.comments,d.category))
                    return self.revise(db,info,row,d.executive_summary)
                db.execute("UPDATE projects SET status='CHANGES_REQUESTED' WHERE id=?",(p,))
            return v

    def revise(self,db:sqlite3.Connection,info:Row,row:Row,summary:str='') -> str:
        s=Scope.model_validate_json(row["sow_document_json"])
        if summary:
            s.summary=summary
        s.notes=notes(db,info["id"])
        s.proposal=render(s,info["project_title"],info["client_name"])
        return save(db,info["id"],row["transcript_id"],row["version_number"]+1,s)

    def undo(self,key:str) -> str:
        with self.tx(True) as db:
            p=one(db,"SELECT project_id FROM sow_learnings WHERE id=? AND is_active=1",key)["project_id"]
            info=project(db,p)
            if info["status"] not in {"APPROVED","REVIEW_PENDING","CHANGES_REQUESTED"}:
                raise Problem("Finish processing first")
            db.execute("UPDATE sow_learnings SET is_active=0 WHERE id=?",(key,))
            return self.revise(db,info,one(db,"SELECT * FROM sow_versions WHERE project_id=? AND version_number=?",p,info["current_version"]))
