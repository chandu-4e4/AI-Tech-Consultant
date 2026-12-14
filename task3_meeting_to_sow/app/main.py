from contextlib import asynccontextmanager
from html import escape
import json
from typing import Any, AsyncIterator, Literal
from fastapi import BackgroundTasks, FastAPI, Request, UploadFile, File, Form
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
import httpx
from pydantic import ValidationError

from .models import ROOT, Decision, Meeting, Project, Settings
from .store import Problem, Row, Store, project, version

templates=Jinja2Templates(directory=str(ROOT/"app/templates"))
Action=Literal["approve","reject","request-changes"]

def ok(data:object) -> Row:
    return {"success":True,"message":"OK","data":data,"error":None}

def failure(message:str,status:int) -> JSONResponse:
    return JSONResponse({"success":False,"data":None,"message":message,"error":{
        "code":"APPROVAL_REQUIRED" if status==403 else "INVALID_STATE" if status==409 else "REQUEST_FAILED",
        "details":message}},status_code=status)

async def read_upload(file:UploadFile,limit:int) -> str:
    if not (file.filename or "").lower().endswith((".txt",".md",".markdown")):
        raise Problem("Choose a TXT or Markdown transcript",422)
    content=await file.read(limit+1)
    if len(content)>limit:
        raise Problem("File too large",413)
    try:
        return content.decode("utf-8-sig")
    except UnicodeError:
        raise Problem("Use UTF-8 text",422) from None

def create_app(cfg:Settings,transport:httpx.AsyncBaseTransport|None=None) -> FastAPI:
    store=Store(cfg)
    @asynccontextmanager
    async def lifespan(_:FastAPI) -> AsyncIterator[None]:
        store.init()
        yield
    api=FastAPI(title="Meeting to Scope of Work",lifespan=lifespan)
    prefix="/api/v1"
    projects=prefix+"/projects"
    path=projects+"/{p}"
    versions=path+"/versions/{v}"

    @api.middleware("http")
    async def guard(request:Request,call_next:Any) -> Any:
        if request.method=="POST":
            if request.headers.get("origin",str(request.base_url).rstrip("/"))!=str(request.base_url).rstrip("/"):
                return failure("Cross-origin write blocked",400)
            if int(request.headers.get("content-length","0"))>cfg.sow_max_bytes*12+65536:
                return failure("Request too large",413)
        response=await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["Cache-Control"]="no-store"
        return response

    def error(request:Request,message:str,code:int) -> JSONResponse | HTMLResponse:
        if request.url.path.startswith("/api/") or "text/html" not in request.headers.get("accept",""):
            return failure(message,code)
        return HTMLResponse('<meta charset="utf-8"><main style="font:18px system-ui;margin:8%"><h1>Check your submission</h1><p>'+
                            escape(message)+'</p>Go back to edit, or <a href="/">open projects</a>.</main>',status_code=code)

    @api.exception_handler(Problem)
    async def problem(request:Request,e:Problem) -> JSONResponse | HTMLResponse:
        return error(request,str(e),e.code)

    @api.exception_handler(RequestValidationError)
    @api.exception_handler(ValidationError)
    async def invalid(request:Request,e:RequestValidationError|ValidationError) -> JSONResponse | HTMLResponse:
        issue=e.errors()[0]
        return error(request,"Check "+".".join(map(str,issue["loc"]))+" — "+issue["msg"],422)

    async def process(p:str) -> str:
        async with httpx.AsyncClient(transport=transport) as client:
            return await store.process(p,client)

    @api.get(prefix+"/health")
    async def health() -> Row:
        online=False
        try:
            async with httpx.AsyncClient(transport=transport,timeout=1) as client:
                res=await client.get(cfg.task1_base_url.rstrip("/")+"/api/v1/health")
                online=res.is_success and res.json()["data"]["service"]=="task1_knowledge_brain"
        except (httpx.HTTPError,KeyError,ValueError,TypeError):
            pass
        return ok(dict(service="task3_meeting_to_sow",status="healthy",knowledge_brain=online,offline_mock_mode=cfg.offline_mock_mode))

    @api.get(projects)
    async def listing() -> Row:
        return ok(store.list_projects())

    @api.post(projects,status_code=201)
    async def create(item:Project) -> Row:
        p=store.create(item)
        return ok(dict(id=p,version_id=await process(p) if item.meetings else None))

    @api.get(path)
    async def details(p:str) -> Row:
        return ok(store.detail(p))

    @api.post(path+"/meetings",status_code=201)
    async def meeting(p:str,item:Meeting) -> Row:
        with store.tx(True) as db:
            return ok(dict(id=store.add(db,p,item)))

    @api.post(path+"/upload",status_code=201)
    async def upload(p:str,meeting_title:str=Form(),meeting_date:str=Form(),is_followup:bool=Form(False),file:UploadFile=File()) -> Row:
        return await meeting(p,Meeting.model_validate(dict(meeting_title=meeting_title,meeting_date=meeting_date,
                             is_followup=is_followup,raw_text=await read_upload(file,cfg.sow_max_bytes))))

    @api.post(path+"/process")
    async def execute(p:str) -> Row:
        return ok(dict(version_id=await process(p)))

    @api.post(path+"/followup")
    async def followup(p:str,item:Meeting) -> Row:
        await meeting(p,item.model_copy(update={"is_followup":True}))
        return await execute(p)

    @api.get(path+"/versions")
    async def history(p:str) -> Row:
        return ok(store.detail(p)["sow_versions"])

    @api.get(versions+"/export",response_class=HTMLResponse)
    async def export(p:str,v:str,request:Request) -> HTMLResponse:
        with store.tx() as db:
            row=version(db,p,v)
            if row["status"]!="APPROVED":
                raise Problem("Human approval required",403)
            return templates.TemplateResponse(request,"export.html",{"scope":json.loads(row["sow_document_json"])},
                headers={"Content-Disposition":'attachment; filename="proposal-v'+str(row["version_number"])+'.html"',
                         "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'"})

    @api.get(versions)
    async def proposal(p:str,v:str) -> Row:
        with store.tx() as db:
            row=version(db,p,v)
            row["scope"]=json.loads(row.pop("sow_document_json"))
            return ok(row)

    @api.get(versions+"/{section}")
    async def section(p:str,v:str,section:Literal["requirements","estimates","proposal","comparison"]) -> Row:
        scope=(await proposal(p,v))["data"]["scope"]
        return ok(scope[{"comparison":"changes","estimates":"tasks"}.get(section,section)])

    @api.post(versions+"/{action}")
    async def decide(p:str,v:str,action:Action,item:Decision) -> Row:
        return ok(dict(version_id=store.decide(p,v,action,item)))

    @api.post(prefix+"/learnings/{key}/undo")
    async def undo(key:str) -> Row:
        return ok(dict(version_id=store.undo(key)))

    @api.get(prefix+"/metrics")
    async def metrics() -> Row:
        with store.tx() as db:
            rows=[dict(project_id=r[0],run_id=r[1],**json.loads(r[2])) for r in db.execute("SELECT project_id,run_id,payload FROM llm_telemetry")]
            return ok(dict(agents=rows,usd=None if any(r["usd"] is None for r in rows) else sum(r["usd"] for r in rows),
                           tokens=sum(r["input_tokens"]+r["output_tokens"] for r in rows)))

    @api.get("/",response_class=HTMLResponse)
    @api.get("/projects/{p}",response_class=HTMLResponse)
    async def dashboard(request:Request,p:str="",refresh:bool=False) -> HTMLResponse:
        return templates.TemplateResponse(request,"index.html",{"projects":store.list_projects(),
            "p":store.detail(p) if p else None,"offline":cfg.offline_mock_mode,"refresh":refresh})

    @api.post("/create",include_in_schema=False)
    async def new(request:Request) -> RedirectResponse:
        fields:Row=dict(await request.form())
        if not fields.get("hourly_rate"):
            fields.pop("hourly_rate",None)
        if not fields.get("hourly_rate_usd"):
            fields.pop("hourly_rate_usd",None)
        return RedirectResponse("/projects/"+store.create(Project.model_validate(fields)),303)

    @api.post("/projects/{p}/meeting",include_in_schema=False)
    async def add(p:str,request:Request,file:UploadFile|None=File(None)) -> RedirectResponse:
        fields:Row=dict(await request.form())
        fields.pop("file",None)
        if file and file.filename:
            if str(fields.get("raw_text","")).strip():
                raise Problem("Choose file or pasted text",422)
            fields["raw_text"]=await read_upload(file,cfg.sow_max_bytes)
        await meeting(p,Meeting.model_validate(fields))
        return RedirectResponse("/projects/"+p,303)

    @api.post("/projects/{p}/process",include_in_schema=False)
    async def launch(p:str,background:BackgroundTasks) -> RedirectResponse:
        async def job() -> None:
            try:
                await process(p)
            except Problem:
                return
        with store.tx() as db:
            project(db,p)
        background.add_task(job)
        return RedirectResponse("/projects/"+p+"?refresh=true",303)

    @api.post("/projects/{p}/review/{v}",include_in_schema=False)
    async def review(p:str,v:str,request:Request) -> RedirectResponse:
        fields:Row=dict(await request.form())
        action=str(fields.pop("action"))
        fields["confirm"]=fields.get("confirm")=="yes"
        store.decide(p,v,action,Decision.model_validate(fields))
        return RedirectResponse("/projects/"+p,303)

    @api.post("/projects/{p}/undo/{key}",include_in_schema=False)
    async def reverse(p:str,key:str) -> RedirectResponse:
        store.undo(key)
        return RedirectResponse("/projects/"+p,303)
    return api

app=create_app(Settings())
