"""Single-command launcher and health monitor for the AI Tech Consultant services."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class ServiceSpec:
    """Configuration for a managed service process."""

    key: str
    name: str
    cwd: Path
    health_url: str
    command: list[str]
    ready_marker: Path


def _venv_python() -> str:
    win_py = ROOT_DIR / ".venv" / "Scripts" / "python.exe"
    if win_py.exists():
        return str(win_py)
    unix_py = ROOT_DIR / ".venv" / "bin" / "python"
    if unix_py.exists():
        return str(unix_py)
    return sys.executable


def _npm_command() -> str:
    return "npm.cmd" if os.name == "nt" else "npm"


def build_services() -> list[ServiceSpec]:
    """Return service specs matching spec.md port contracts."""
    py = _venv_python()
    npm = _npm_command()
    return [
        ServiceSpec(
            key="task1",
            name="Task 1 — Knowledge Brain",
            cwd=ROOT_DIR / "task1_knowledge_brain",
            health_url=os.getenv("TASK1_BASE_URL", "http://localhost:8001").rstrip("/")
            + "/api/v1/health",
            command=[py, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"],
            ready_marker=ROOT_DIR / "task1_knowledge_brain" / "app" / "main.py",
        ),
        ServiceSpec(
            key="task2",
            name="Task 2 — Inbox Agent",
            cwd=ROOT_DIR / "task2_inbox_agent",
            health_url=os.getenv("TASK2_BASE_URL", "http://localhost:3002").rstrip("/")
            + "/api/v1/health",
            command=[npm, "run", "dev"],
            ready_marker=ROOT_DIR / "task2_inbox_agent" / "package.json",
        ),
        ServiceSpec(
            key="task3",
            name="Task 3 — Meeting to SOW",
            cwd=ROOT_DIR / "task3_meeting_to_sow",
            health_url=os.getenv("TASK3_BASE_URL", "http://localhost:8003").rstrip("/")
            + "/api/v1/health",
            command=[py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8003"],
            ready_marker=ROOT_DIR / "task3_meeting_to_sow" / "app" / "main.py",
        ),
    ]


def check_health(url: str, timeout: float = 2.0) -> bool:
    """Poll a service health endpoint and return True on HTTP 200."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def already_running(svc: ServiceSpec) -> bool:
    """Reuse a local instance only when its API confirms the service identity."""
    expected = {"task1": "task1_knowledge_brain", "task2": "task2_inbox_agent", "task3": "task3_meeting_to_sow"}
    if svc.key not in expected:
        return False
    try:
        with urllib.request.urlopen(svc.health_url, timeout=2) as response:
            envelope = json.load(response)
            return bool(
                isinstance(envelope, dict) and envelope.get("success") is True
                and isinstance(envelope.get("data"), dict)
                and envelope["data"].get("service") == expected[svc.key]
            )
    except (ValueError, OSError):
        return False


def wait_for_health(services: list[ServiceSpec], timeout_seconds: float = 30.0) -> dict[str, bool]:
    """Wait until all launched services report healthy or timeout expires."""
    deadline = time.monotonic() + timeout_seconds
    status: dict[str, bool] = {svc.key: False for svc in services}
    while time.monotonic() < deadline:
        for svc in services:
            if not status[svc.key]:
                status[svc.key] = check_health(svc.health_url)
        if all(status.values()):
            break
        time.sleep(0.5)
    return status


def main() -> int:
    """Launch implemented services and monitor health."""
    parser = argparse.ArgumentParser(description="Run AI Tech Consultant services.")
    parser.add_argument(
        "--only",
        choices=["task1", "task2", "task3"],
        help="Run a single service instead of all implemented services.",
    )
    parser.add_argument(
        "--health-only",
        action="store_true",
        help="Check health endpoints without spawning processes.",
    )
    args = parser.parse_args()

    all_services = build_services()
    selected = [s for s in all_services if args.only is None or s.key == args.only]

    if args.health_only:
        exit_code = 0
        for svc in selected:
            if not svc.ready_marker.exists():
                print(f"[SKIP] {svc.name}: not implemented yet")
                continue
            healthy = check_health(svc.health_url)
            label = "OK" if healthy else "DOWN"
            print(f"[{label}] {svc.name} -> {svc.health_url}")
            if not healthy:
                exit_code = 1
        return exit_code

    active_specs = [s for s in selected if s.ready_marker.exists()]
    skipped_specs = [s for s in selected if not s.ready_marker.exists()]

    for svc in skipped_specs:
        print(f"[INFO] Skipping {svc.name} (not yet initialized in current phase)")

    if not active_specs:
        print("[ERROR] No implemented services found to launch.")
        return 1

    for svc in active_specs:
        if svc.key == "task2" and not (svc.cwd / "node_modules" / "next" / "package.json").exists():
            print(f"[ERROR] Run {_npm_command()} ci in {svc.cwd} before launching Task 2.")
            return 1

    procs: list[tuple[ServiceSpec, subprocess.Popen[bytes]]] = []
    try:
        for svc in active_specs:
            if already_running(svc):
                print(f"[REUSE] {svc.name} at {svc.health_url}")
                continue
            print(f"[START] {svc.name} in {svc.cwd}")
            proc = subprocess.Popen(svc.command, cwd=str(svc.cwd))
            procs.append((svc, proc))

        if not procs:
            return 0
        health = wait_for_health(active_specs, timeout_seconds=60.0)
        for svc in active_specs:
            state = "READY" if health[svc.key] else "UNHEALTHY"
            print(f"[{state}] {svc.name}: {svc.health_url}")

        print("Press Ctrl+C to stop all services.")
        while True:
            for svc, proc in procs:
                ret = proc.poll()
                if ret is not None:
                    print(f"[EXIT] {svc.name} exited with code {ret}")
                    return ret if ret != 0 else 0
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n[STOP] Shutting down services...")
        return 0
    finally:
        for svc, proc in procs:
            if proc.poll() is None:
                if os.name == "nt" and svc.key == "task2":
                    # npm.cmd starts a child Next server. Stop only our process tree.
                    subprocess.run(["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"], check=False)
                elif os.name == "nt":
                    proc.terminate()
                else:
                    proc.send_signal(signal.SIGTERM)
        for _, proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
