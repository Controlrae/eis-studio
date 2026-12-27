"""Origin worker 실행기 — 프로세스 격리, timeout, 취소, 로그.

GUI 에서는 QThread 안에서 run_job() 을 호출하고 on_event 로 진행 상황을 받는다.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

ROOT = Path(__file__).resolve().parents[2]
CREATE_NO_WINDOW = 0x08000000


def _kill(pid: Optional[int]) -> None:
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=CREATE_NO_WINDOW)


def embedded_origin_pids() -> set[int]:
    """COM 자동화로 뜬 Origin(-Embedding) 프로세스 PID. 사용자가 직접 연 Origin 창은 포함되지 않는다."""
    try:
        cmd = ("Get-CimInstance Win32_Process -Filter \"Name='Origin64.exe'\" | "
               "Where-Object { $_.CommandLine -match '-Embedding' } | ForEach-Object { $_.ProcessId }")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                             timeout=30, creationflags=CREATE_NO_WINDOW).stdout
        return {int(x) for x in out.split() if x.strip().isdigit()}
    except Exception:
        return set()


def run_job(job: dict, timeout_s: float = 300.0, on_event: Optional[Callable[[dict], None]] = None,
            cancel: Optional[threading.Event] = None) -> dict:
    """job 을 worker 프로세스로 실행. 반환 dict 에는 ok, exit_code, timed_out, cancelled, log 가 들어간다."""
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    job_path = out_dir / "job.json"
    job_path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    res_path = out_dir / "result.json"
    if res_path.exists():
        res_path.unlink()
    log_path = out_dir / "origin_log.txt"
    before = embedded_origin_pids()
    if getattr(sys, "frozen", False):       # 단독 실행형: 같은 exe 를 worker 모드로 실행
        cmd, cwd = [sys.executable, "--origin-worker", str(job_path)], str(Path(sys.executable).parent)
    else:
        cmd, cwd = [sys.executable, "-X", "utf8", "-m", "eisstudio.origin.worker", str(job_path)], str(ROOT)
    proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", creationflags=CREATE_NO_WINDOW)
    state = {"origin_pid": None}
    lines: list[str] = []

    def reader():
        for line in proc.stdout:
            line = line.rstrip("\n")
            lines.append(line)
            try:
                ev = json.loads(line)
            except ValueError:
                ev = {"event": "raw", "msg": line}
            if ev.get("event") == "origin_started":
                state["origin_pid"] = ev.get("pid")
            if on_event:
                try:
                    on_event(ev)
                except Exception:
                    pass

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    t0 = time.time()
    timed_out = cancelled = False
    while proc.poll() is None:
        if cancel is not None and cancel.is_set():
            cancelled = True
            break
        if time.time() - t0 > timeout_s:
            timed_out = True
            break
        time.sleep(0.1)
    if timed_out or cancelled:
        _kill(proc.pid)
        _kill(state["origin_pid"])      # 이 작업이 띄운 Origin instance 만 종료
        # Origin 이 뜨는 도중에 중단되면 PID 보고 전일 수 있다 → 작업 시작 뒤 새로 생긴 자동화 instance 정리
        time.sleep(1.0)
        for pid in embedded_origin_pids() - before:
            _kill(pid)
        proc.wait(timeout=10)
    th.join(timeout=5)
    result: dict = {}
    if res_path.exists():
        try:
            result = json.loads(res_path.read_text(encoding="utf-8"))
        except ValueError:
            result = {}
    result.update(exit_code=proc.returncode, timed_out=timed_out, cancelled=cancelled,
                  elapsed_s=round(time.time() - t0, 1), log_file=str(log_path))
    if timed_out:
        result.update(ok=False, error=f"제한 시간 {timeout_s:.0f}s 초과 — Origin 작업을 중단했습니다.")
    elif cancelled:
        result.update(ok=False, error="사용자가 취소했습니다.")
    elif proc.returncode != 0 and not result.get("error"):
        result.update(ok=False, error=f"worker 비정상 종료 (exit code {proc.returncode})")
    result.setdefault("ok", False)
    log_path.write_text("\n".join(lines) + f"\n# exit_code={proc.returncode} timed_out={timed_out} cancelled={cancelled} "
                        f"elapsed={result['elapsed_s']}s\n", encoding="utf-8")
    return result


def smoke_job(out_dir) -> dict:
    """최소 smoke test 용 job (작은 X/Y 1개)."""
    xs = [i * 0.1 for i in range(50)]
    return {"out_dir": str(out_dir), "project_name": "smoke.opju", "per_graph_projects": False,
            "preset": {"export_formats": ["png"]},
            "graphs": [{"id": "Smoke", "kind": "voltage", "title": "Smoke test", "xlabel": "X", "ylabel": "Y",
                        "curves": [{"label": "y = x²", "x": xs, "y": [x * x for x in xs], "color": "#0072B2", "mode": "line"}],
                        "x_range": [0, 5, 1], "y_range": [0, 25, 5], "notes": [], "cell_ids": []}]}
