"""내부 표준 schema.

Spectrum 1개 = 주파수 스윕 1회. 원본 값은 바꾸지 않고, 분석 포함 여부는 included 마스크로만 표시한다.
허수부는 항상 '실제 Im(Z)' 로 보관한다 (원본 열이 -Im(Z) 인지 Im(Z) 인지는 imag_convention 에 기록).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


class ParseError(Exception):
    pass


@dataclass
class Spectrum:
    dataset_id: str
    source_path: str
    parser: str
    original_row: np.ndarray          # 원본 파일의 줄 번호 (1부터, 헤더 포함)
    f: np.ndarray                     # Hz
    z_re: np.ndarray                  # Ohm
    z_im: np.ndarray                  # Ohm, 실제 Im(Z)
    imag_convention: str              # "-Im(Z)" | "Im(Z)"
    headers: list = field(default_factory=list)       # 원본 헤더 문자열
    column_map: dict = field(default_factory=dict)    # 역할 → 원본 헤더
    file_info: dict = field(default_factory=dict)     # encoding, delimiter, header_line, n_rows ...
    notes: list = field(default_factory=list)         # 파서가 남긴 알림 (한국어)
    sweep_index: int = 1
    sweep_count: int = 1

    @property
    def z(self) -> np.ndarray:
        return self.z_re + 1j * self.z_im

    @property
    def n(self) -> int:
        return int(self.f.size)


@dataclass
class Metadata:
    """사용자가 입력하는 실험 정보. 비워 두면 '확인 필요' 로 표시되고, 값을 지어내지 않는다."""
    sample: str = ""
    cell_type: str = ""
    electrode_config: str = ""        # 2전극 / 3전극
    temperature: str = ""
    soc_or_potential: str = ""
    dc_bias: str = ""
    ac_amplitude: str = ""
    stabilization: str = ""
    area_cm2: str = ""
    memo: str = ""

    LABELS = {
        "sample": "시료 (범례 이름으로 사용)", "cell_type": "셀 종류", "electrode_config": "전극 구성 (2/3전극)", "temperature": "온도",
        "soc_or_potential": "SOC 또는 전위", "dc_bias": "DC bias", "ac_amplitude": "AC 진폭",
        "stabilization": "안정화 조건", "area_cm2": "전극 면적 (cm²)", "memo": "메모",
    }

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.LABELS}

    @classmethod
    def from_dict(cls, d: dict) -> "Metadata":
        return cls(**{k: str(d.get(k, "")) for k in cls.LABELS})
