"""Real HTTP against an isolated, offline Task 1 process with a synthetic document."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import httpx
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.models import ROOT
from tests.test_sow import OFF,config,initial


@pytest.mark.parametrize("outcome",["verified","unsupported","mismatched"])
def test_bounded_original_query_fallback(tmp_path:Path,outcome:str) -> None:
    quote="We need to enable search filters."
    calls:list[tuple[str,str]]=[]
    src={"article_id":"a","chunk_id":"b","url":"https://example.invalid/filters","title":"Search Filters"}
    snippet="Enable search filters in directory settings."

    def brain(request:httpx.Request) -> httpx.Response:
        import json

        args=json.loads(request.content)
        path=request.url.path.rsplit("/",1)[-1]
        q=args["query"] if path=="search" else args["question"]
        calls.append((path,q))
        if path=="search":
            data={"query":q,"hits":[dict(src,content=" \n"+snippet)]}
        else:
            assert args["auto_escalate"] is False
            citation=dict(src,snippet=snippet,image_captions=[])
            if outcome=="mismatched":
                citation["chunk_id"]="other"
            data={"question":q,"answered":outcome!="unsupported","model_used":OFF,
                  "confidence":"HIGH" if q==quote else "MEDIUM","citations":[citation]}
        return httpx.Response(200,json={"success":True,"data":data},headers={"X-Model-Mode":OFF})

    with TestClient(create_app(config(tmp_path),httpx.MockTransport(brain))) as client:
        _,version=initial(client,"Alex: "+quote)
        requirement=client.get(version+"/requirements").json()["data"][0]
        assert calls==[("search","enable search filters."),("ask","enable search filters."),
                       ("search",quote),("ask",quote)]
        assert requirement["fit"]==("NATIVE_SETTING" if outcome=="verified" else "NEEDS_CLARIFICATION")
        assert bool(requirement["evidence"])==(outcome=="verified")
        assert client.get(version+"/export").status_code==403

def test_task1_http(tmp_path:Path,monkeypatch:pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SSLKEYLOGFILE",raising=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    cfg=config(tmp_path)
    cfg.task1_base_url=f"http://127.0.0.1:{port}"
    env=dict(os.environ,DB_PATH=str(tmp_path/"isolated.db"),IMAGES_DIR=str(tmp_path/"images"),
             DAILY_SYNC_ENABLED="false",ANTHROPIC_API_KEY="",OFFLINE_MOCK_MODE="true")
    process=subprocess.Popen([sys.executable,"-B","-m","uvicorn","app.main:app","--host","127.0.0.1","--port",str(port)],
                             cwd=ROOT.parent/"task1_knowledge_brain",env=env)
    try:
        with httpx.Client(base_url=cfg.task1_base_url,timeout=5) as api:
            for _ in range(16):
                assert process.poll() is None
                try:
                    health=api.get("/api/v1/health",timeout=1)
                    assert health.headers["X-Model-Mode"]=="OFFLINE MOCK MODE"
                    break
                except (httpx.ConnectError,httpx.ConnectTimeout):
                    time.sleep(.15)
            else:
                raise TimeoutError
            assert (tmp_path/"isolated.db").exists()
            url="https://example.invalid/directory"
            api.post("/api/v1/documents",json={"title":"Synthetic settings","url":url,
                     "content":"Enable search filters in directory settings."}).raise_for_status()
            with TestClient(create_app(cfg)) as c:
                _,v=initial(c)
                req=c.get(v+"/requirements").json()["data"][0]
                assert req["fit"]=="NATIVE_SETTING"
                assert req["evidence"][0]["url"]==url
    finally:
        process.terminate()
        process.wait(timeout=10)
