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
from tests.test_sow import config,initial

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
