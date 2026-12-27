"""프로젝트 저장/복원 (JSON).

저장: 데이터셋별 원본 경로·fingerprint·실험 정보·분석 범위·선택한 회로, 전역 분석 설정, Origin preset.
분석 결과 자체는 저장하지 않고 열 때 원본에서 다시 계산한다 (원본이 바뀌면 fingerprint 로 알린다).
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..analysis.validate import Selection
from ..origin.preset import default_preset, merged
from ..schema import Metadata, Spectrum

PROJECT_VERSION = 1
APP_ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]


def fingerprint(path) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    return {"size": p.stat().st_size, "sha256": h}


@dataclass
class Settings:
    """전역 분석 설정 (기본값은 모두 화면에 보이고 바꿀 수 있다)."""
    # Lin-KK
    kk_auto_M: bool = True              # True: μ 기준으로 M 자동 결정, False: kk_max_M 을 그대로 사용
    kk_c: float = 0.85
    kk_max_M: int = 50
    kk_fit_type: str = "complex"
    kk_add_cap: bool = True
    # 등가회로
    circuits: list = field(default_factory=list)        # 후보 회로 문자열
    weighting: str = "modulus"
    n_starts: int = 24
    seed: int = 0
    # DRT
    drt_rbf: str = "Gaussian"
    drt_data_used: str = "Combined Re-Im Data"
    drt_induct: int = 1                 # 0: L 없이, 1: L 포함, 2: 유도성 점 제외
    drt_der: str = "1st order"
    drt_lambda_mode: str = "GCV"        # custom | GCV | mGCV | rGCV | LC | re-im
    drt_lambda: float = 1e-3
    drt_shape_control: str = "FWHM Coefficient"
    drt_coeff: float = 0.5
    drt_sensitivity: bool = True
    # 그래프
    nyquist_view: str = "−Im(Z) ≥ 0 구간 확대"          # 전체 | −Im(Z) ≥ 0 구간 확대
    overlay: bool = True

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        s = cls()
        for k, v in (d or {}).items():
            if hasattr(s, k):
                setattr(s, k, v)
        return s


@dataclass
class DatasetState:
    dataset_id: str
    source_path: str
    sweep_index: int = 1
    meta: Metadata = field(default_factory=Metadata)
    selection: Selection = field(default_factory=Selection)
    selected_circuit: str = ""
    fingerprint: dict = field(default_factory=dict)
    checked: bool = True
    # 실행 중 상태 (저장 안 함)
    spectrum: Optional[Spectrum] = None
    validation: Optional[dict] = None
    kk: object = None
    fits: dict = field(default_factory=dict)       # 회로 문자열 → FitResult
    drt: object = None
    error: str = ""
    source_changed: bool = False
    stale: set = field(default_factory=set)        # {"kk", "ecm", "drt"} 중 설정 변경으로 오래된 것

    def to_dict(self) -> dict:
        return {"dataset_id": self.dataset_id, "source_path": self.source_path, "sweep_index": self.sweep_index,
                "meta": self.meta.to_dict(), "selection": self.selection.to_dict(),
                "selected_circuit": self.selected_circuit, "fingerprint": self.fingerprint, "checked": self.checked}

    @classmethod
    def from_dict(cls, d: dict) -> "DatasetState":
        return cls(dataset_id=d.get("dataset_id", ""), source_path=d.get("source_path", ""),
                   sweep_index=int(d.get("sweep_index", 1)), meta=Metadata.from_dict(d.get("meta", {})),
                   selection=Selection.from_dict(d.get("selection", {})), selected_circuit=d.get("selected_circuit", ""),
                   fingerprint=d.get("fingerprint", {}), checked=d.get("checked", True))


@dataclass
class Project:
    datasets: list = field(default_factory=list)
    settings: Settings = field(default_factory=Settings)
    preset: dict = field(default_factory=default_preset)
    export_images: list = field(default_factory=list)
    path: Optional[str] = None
    dirty: bool = False

    def out_dir(self) -> Path:
        base = Path(self.path).parent / (Path(self.path).stem + "_outputs") if self.path else APP_ROOT / "outputs" / "untitled"
        return base

    def save(self, path) -> None:
        d = {"eisstudio_project": PROJECT_VERSION, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "datasets": [x.to_dict() for x in self.datasets], "settings": self.settings.to_dict(),
             "preset": self.preset, "export_images": self.export_images}
        tmp = Path(str(path) + ".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        self.path, self.dirty = str(path), False

    @classmethod
    def load(cls, path) -> "Project":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if "eisstudio_project" not in d:
            raise ValueError("EIS Studio 프로젝트 파일이 아닙니다.")
        return cls(datasets=[DatasetState.from_dict(x) for x in d.get("datasets", [])],
                   settings=Settings.from_dict(d.get("settings", {})), preset=merged(d.get("preset")),
                   export_images=d.get("export_images", []), path=str(path))
