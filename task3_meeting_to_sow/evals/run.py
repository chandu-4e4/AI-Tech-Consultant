"""Run from Task 3 with python -m evals.run. Never opens the project database."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Any
import httpx
from fastapi.testclient import TestClient
from pydantic import Field, TypeAdapter
from app.main import create_app
from app.models import Fit, Meeting, Model, Settings

class Case(Model):
    project: str = Field(min_length=1)
    meeting: Meeting
    expected: list[str]=[]
    fits: dict[str,Fit]={}
    sources: dict[str,str]={}
    changes: list[str]=[]
    hours: tuple[int,int]|None=None

def synthetic() -> list[Case]:
    """20 synthetic development probes, never student meeting data."""
    cases:list[Case]=[]
    def add(text:str,**kwargs:Any) -> None:
        m=Meeting.model_validate(dict(meeting_title="SYNTHETIC",meeting_date="2026-01-01",raw_text=text))
        cases.append(Case(project=str(len(cases)),meeting=m,**kwargs))
    for i in range(6):
        target=f"Must track item {i}"
        add("Sam: Hello.\n"*(300+i*125)+"Lee: "+target+"\n"+"Sam: Thanks.\n"*850,expected=[target])
    for i,fit in enumerate(["NATIVE_SETTING","CONFIG_PLUS_MINOR_WORK","CUSTOM_CODE"]*2):
        q="Enable feature "+str(i)
        add(q,fits={q:fit},sources={q:"https://example.invalid/guide"})
    for q,bounds in [("Enable feature 0",(2,4)),("Enable feature 1",(6,9)),("Enable feature 2",(18,22)),("Unknown integration",(8,12))]:
        add(q,hours=bounds)
    for i,(text,change) in enumerate([("Change feature 0 to extended mode","MODIFIED"),("Add notifications","OUT_OF_SCOPE_EXTRA_QUOTE"),
                                       ("Remove feature 2","REMOVED"),("Goal: Improve retention","NEW_IN_SCOPE")]):
        add(text,changes=[change,"UNCHANGED"] if i in (1,3) else [change])
        cases[-1].project=str(i+12)
        cases[-1].meeting.is_followup=True
    return cases

def mock(req:httpx.Request) -> httpx.Response:
    data=json.loads(req.content)
    q=data.get("query") or data["question"]
    source={"chunk_id":"test","article_id":"test","url":"https://example.invalid/guide","title":"SYNTHETIC"}
    text="Unrelated"
    if q.startswith("Enable feature"):
        text=q+[" in settings."," in settings, requires CSS."," requires custom code."][int(q[-1])%3]
    result={"query":q,"hits":[dict(source,content=text)],"question":q,"answered":True,"confidence":"HIGH",
            "model_used":"OFFLINE MOCK MODE","citations":[dict(source,snippet=text,image_captions=[])]}
    return httpx.Response(200,json={"success":True,"data":result},headers={"X-Model-Mode":"OFFLINE MOCK MODE"})

def run(cases:list[Case],cfg:Settings,fixtures:bool=False) -> dict[str,Any]:
    projects:dict[str,str]={}
    results:list[dict[str,Any]]=[]
    if fixtures and not cfg.offline_mock_mode:
        raise ValueError("Synthetic probes require offline mode")
    with TemporaryDirectory() as tmp:
        local=cfg.model_copy(update={"sow_db":Path(tmp)/"eval.db"})
        with TestClient(create_app(local,httpx.MockTransport(mock) if fixtures else None)) as client:
            root="/api/v1/projects"
            for i,case in enumerate(cases):
                start=monotonic()
                if case.project not in projects:
                    projects[case.project]=root+"/"+client.post(root,json={"client_name":"Evaluation","project_title":case.project}).json()["data"]["id"]
                p=projects[case.project]
                res=client.post(p+"/meetings",json=case.meeting.model_dump(mode="json"))
                if res.status_code!=201:
                    raise ValueError(f"Check meeting {i+1}, order, size and duplicates")
                v=p+"/versions/"+client.post(p+"/process").json()["data"]["version_id"]
                elapsed=round((monotonic()-start)*1000)
                scope=client.get(v).json()["data"]["scope"]
                req=scope["requirements"]
                tasks=scope["tasks"]
                def matches(key:str) -> list[dict[str,Any]]:
                    return [r for r in req if key.casefold() in r["quote"].casefold()]
                locked=client.get(v+"/export").status_code==403
                client.post(v+"/approve",json={"reviewer":"isolated-eval","confirm":True}).raise_for_status()
                results.append(dict(case=i+1,ms=elapsed,coverage=[bool(matches(k)) for k in case.expected],
                    fit=[any(r["fit"]==value for r in matches(k)) for k,value in case.fits.items()],
                    citations=[any(ref["url"]==url for r in matches(k) for ref in r["evidence"]) for k,url in case.sources.items()],
                    grounded=[bool(r["evidence"]) for r in req if r["fit"]!="NEEDS_CLARIFICATION"],
                    tasks=[{r["id"] for r in req if r["kind"] in ("FUNCTIONAL","NON_FUNCTIONAL")}=={t["requirement"] for t in tasks}],
                    estimates=[sum(t["likely"] for t in tasks)==scope["likely"] and all(t["minimum"]<=t["likely"]<=t["maximum"] for t in tasks)
                        and (case.hours is None or case.hours[0]<=scope["likely"]<=case.hours[1])],
                    diff=[sorted(case.changes)==sorted(c["kind"] for c in scope["changes"])] if case.changes else [],
                    approval=[locked and client.get(v+"/export").status_code==200]))
            metrics=client.get("/api/v1/metrics").json()["data"]
            scores={}
            for name in ("coverage","fit","citations","grounded","tasks","estimates","diff","approval"):
                checks=[b for row in results for b in row[name]]
                scores[name]=dict(passed=sum(checks),total=len(checks))
            return dict(mode="SYNTHETIC OFFLINE" if fixtures else "OFFLINE MOCK MODE" if cfg.offline_mock_mode else "LIVE",
                models=[cfg.claude_fast_model,cfg.claude_balanced_model],count=len(results),scores=scores,tokens=metrics["tokens"],
                task3_usd=metrics["usd"],usd_per_scope=metrics["usd"]/len(results) if metrics["usd"] is not None and results else None,
                mean_ms=sum(r["ms"] for r in results)/len(results) if results else None,
                review_stages=sum(a["status"]=="REVIEW" for a in metrics["agents"]),results=results)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--file",type=Path,default=Path("evals/meetings.json"))
    parser.add_argument("--synthetic",action="store_true")
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--compare",action="store_true")
    args=parser.parse_args()
    cfg=Settings()
    if args.live and (args.synthetic or cfg.offline_mock_mode or not cfg.anthropic_api_key):
        parser.error("Live evaluation requires explicit live configuration and student data")
    if args.compare and not args.live:
        parser.error("Model comparison requires --live")
    cfg.offline_mock_mode=not args.live
    cases=synthetic() if args.synthetic else TypeAdapter(list[Case]).validate_json(args.file.read_bytes())
    print(json.dumps(run(cases,cfg,args.synthetic)))
    if args.compare:
        cfg.claude_fast_model,cfg.claude_balanced_model=cfg.claude_balanced_model,cfg.claude_fast_model
        print(json.dumps(run(cases,cfg)))
