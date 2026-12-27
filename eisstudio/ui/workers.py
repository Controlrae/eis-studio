"""백그라운드 작업 (GUI 응답성 유지). UI 갱신은 signal 로 메인 스레드에서만 한다."""
from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QObject, QThread, Signal

from .. import parsers
from ..analysis import ecm, kk
from ..analysis.validate import analysis_arrays
from ..origin.runner import run_job


class LoadWorker(QThread):
    file_done = Signal(str, object, str)          # path, [Spectrum]|None, error
    finished_all = Signal()

    def __init__(self, paths: list, parent: QObject | None = None):
        super().__init__(parent)
        self.paths = list(paths)

    def run(self):
        for p in self.paths:
            try:
                self.file_done.emit(p, parsers.load(p), "")
            except Exception as e:
                self.file_done.emit(p, None, str(e))
        self.finished_all.emit()


class AnalysisWorker(QThread):
    """데이터셋별로 선택된 단계(kk / ecm / drt)를 차례로 실행. 한 단계가 실패해도 나머지는 계속한다."""
    step_done = Signal(str, str, object, str)     # dataset_id, step, result, error
    progress = Signal(int, int, str)
    finished_all = Signal(bool)                   # cancelled

    def __init__(self, states: list, steps: list, settings, parent: QObject | None = None):
        super().__init__(parent)
        # 스레드에서 쓸 값만 복사
        self.jobs = [(s.dataset_id, *analysis_arrays(s.spectrum, s.selection)[:2]) for s in states if s.spectrum is not None]
        self.steps = list(steps)
        self.cfg = settings.to_dict()
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        c = self.cfg
        todo = []
        for did, f, z in self.jobs:
            for st in self.steps:
                if st == "ecm":
                    todo += [(did, f, z, "ecm", cs) for cs in c["circuits"]]
                else:
                    todo.append((did, f, z, st, None))
        for i, (did, f, z, st, arg) in enumerate(todo):
            if self._cancel.is_set():
                break
            self.progress.emit(i, len(todo), f"{did} · {st}" + (f" · {arg}" if arg else ""))
            try:
                if f.size < 5:
                    raise ValueError(f"분석에 쓸 점이 {f.size}개뿐입니다.")
                if st == "kk":
                    res = kk.run_linkk(f, z, c["kk_c"] if c["kk_auto_M"] else None, c["kk_max_M"], c["kk_fit_type"], c["kk_add_cap"])
                elif st == "ecm":
                    res = ecm.fit(arg, f, z, c["weighting"], c["n_starts"], c["seed"], cancel=self._cancel.is_set)
                    if self._cancel.is_set():
                        break
                else:
                    from ..analysis import drt
                    res = drt.run_drt(f, z, c, cancel=self._cancel.is_set)
                self.step_done.emit(did, st, res, "")
            except Exception as e:
                self.step_done.emit(did, st if st != "ecm" else f"ecm:{arg}", None, f"{e}\n{traceback.format_exc(limit=4)}")
        self.progress.emit(len(todo), len(todo), "")
        self.finished_all.emit(self._cancel.is_set())


class OriginWorker(QThread):
    event = Signal(dict)
    finished_job = Signal(dict)

    def __init__(self, job: dict, timeout_s: float = 300.0, parent: QObject | None = None):
        super().__init__(parent)
        self.job = job
        self.timeout_s = timeout_s
        self._cancel = threading.Event()

    def cancel(self):
        self._cancel.set()

    def run(self):
        try:
            result = run_job(self.job, self.timeout_s, on_event=self.event.emit, cancel=self._cancel)
        except Exception as e:
            result = {"ok": False, "error": f"실행 실패: {e}", "exit_code": None}
        self.finished_job.emit(result)
