"""그래프 서식 preset.

기본 preset 은 'Elsevier-inspired' — 단일 단 폭에 맞춘 깔끔한 선 그래프를 지향하는
임의의 출발점일 뿐, 특정 저널의 공식 규격을 따른다고 주장하지 않는다.
기본값: Page 200×200 mm, Layer 35/35/100/100 mm, 축 제목 25 pt, 눈금 20 pt, 범례 20 pt (테두리 없음).

Origin 2020 (9.7) 에서 실측으로 동작을 확인한 옵션만 worker 가 적용한다.
UNSUPPORTED 에 적힌 항목은 UI 에 '미지원'으로 표시된다.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

UNIT_TO_INCH = {"mm": 1 / 25.4, "cm": 1 / 2.54, "inch": 1.0, "pt": 1 / 72.0}
LAYER_UNIT_CODE = {"% page": 1, "inch": 2, "cm": 3, "mm": 4, "pt": 6}   # LabTalk layer.unit
SYMBOLS = {"없음": 0, "■ square": 1, "● circle": 2, "▲ up triangle": 3, "▼ down triangle": 4, "◆ diamond": 5}
EXPORT_FORMATS = ["png", "tif", "emf", "pdf"]

PALETTES = {
    # Okabe & Ito 색각 이상 대응 팔레트 (일반 지식)
    "Okabe-Ito (colorblind-safe)": ["#000000", "#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7"],
    "Black / gray": ["#000000", "#555555", "#888888", "#AAAAAA", "#333333", "#777777"],
    "Blue → Red (cycle colormap)": "coolwarm",
    "Viridis (cycle colormap)": "viridis",
    "Plasma (cycle colormap)": "plasma",
}

UNSUPPORTED = {
    "transparent_background": "Origin 2020 expGraph 에서 투명 배경 옵션을 확인하지 못함 (Python 미리보기 PNG 에만 적용)",
    "error_bars": "평균 ± SD 오차 막대는 Origin 그래프에 아직 그리지 않음 (워크북에는 SD 열 포함)",
}

DEFAULT_PRESET = {
    "name": "Elsevier-inspired (기본)",
    "template": "",                 # 비우면 Origin 내장 'line' 템플릿. .otp/.otpu 경로 지정 가능
    "page_width": 200.0, "page_height": 200.0, "page_unit": "mm",
    "layer_left": 35.0, "layer_top": 35.0, "layer_width": 100.0, "layer_height": 100.0, "layer_unit": "mm",
    "font": "Arial",
    "title_on": False, "title_pt": 25.0,
    "axis_title_pt": 25.0, "tick_label_pt": 20.0,
    "legend_on": True, "legend_pt": 20.0, "legend_frame": False, "legend_auto_shrink": True,
    "legend_x": 0.70, "legend_y": 0.25,     # layer 안에서의 상대 위치 (0~1, 범례 중심)
    "legend_text": "",                       # 비우면 자동
    "x_min": None, "x_max": None, "x_major": None,
    "y_min": None, "y_max": None, "y_major": None,
    "minor_ticks": 1,
    "tick_direction": "in",                  # in | out
    "tick_length": 8.0,
    "axis_line_width": 2.0,
    "frame": True,                           # 위/오른쪽 축선 표시
    "grid": False,
    "x_log": False, "y_log": False,
    "line_width": 2.0,
    "symbol": "● circle", "symbol_size": 10.0,
    "palette": "Okabe-Ito (colorblind-safe)",
    "export_formats": [],                    # 이미지 내보내기: 형식별 on/off, 기본은 전부 off (.opju 만 생성)
    "dpi": 300,
    "transparent_background": False,
}


def default_preset() -> dict:
    return copy.deepcopy(DEFAULT_PRESET)


def merged(p: dict | None) -> dict:
    out = default_preset()
    for k, v in (p or {}).items():
        if k in out:
            out[k] = v
    return out


def save_preset(p: dict, path) -> None:
    Path(path).write_text(json.dumps({"eisstudio_preset": 1, **p}, ensure_ascii=False, indent=2), encoding="utf-8")


def load_preset(path) -> dict:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if "eisstudio_preset" not in d:
        raise ValueError("EIS Studio preset 파일이 아닙니다.")
    return merged(d)


def colors_for(n: int, palette: str, values: list[float] | None = None) -> list[str]:
    """n 개 항목의 색(hex). colormap 팔레트는 values(예: cycle 번호) 순위로 배정."""
    spec = PALETTES.get(palette, PALETTES["Okabe-Ito (colorblind-safe)"])
    if isinstance(spec, list):
        return [spec[i % len(spec)] for i in range(n)]
    import matplotlib
    from matplotlib.colors import to_hex
    cmap = matplotlib.colormaps[spec]
    if n == 1:
        return [to_hex(cmap(0.0))]
    if values is not None and len(values) == n:
        order = sorted(range(n), key=lambda i: values[i])
        rank = {idx: r for r, idx in enumerate(order)}
        return [to_hex(cmap(0.05 + 0.9 * rank[i] / (n - 1))) for i in range(n)]
    return [to_hex(cmap(0.05 + 0.9 * i / (n - 1))) for i in range(n)]


def page_inches(p: dict) -> tuple[float, float]:
    k = UNIT_TO_INCH.get(p.get("page_unit", "mm"), 1 / 25.4)
    return p["page_width"] * k, p["page_height"] * k
