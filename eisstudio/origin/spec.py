"""분석 결과 → 그래프 명세(GraphSpec).

같은 명세를 앱 안의 Matplotlib 미리보기와 Origin worker 가 함께 쓴다 (미리보기에서 본 그대로 Origin 으로 보낸다).
피팅 곡선은 Origin 의 평활화가 아니라 회로 식에서 직접 계산한 값이다.
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from typing import Optional

import numpy as np

from ..analysis import ecm
from ..analysis.validate import analysis_arrays, included_mask
from .preset import colors_for

GRAPH_KINDS = {
    "nyquist": "Nyquist (원본 + 회로 피팅)",
    "bode_mag": "Bode |Z|",
    "bode_phase": "Bode 위상",
    "ecm_resid": "회로 피팅 잔차",
    "kk_resid": "Lin-KK 잔차",
    "drt": "DRT",
    "drt_nyquist": "Nyquist (원본 + DRT 재구성)",
    "drt_resid": "DRT 재구성 잔차",
}
RAW, ECM, DRT = "#000000", "#D55E00", "#0072B2"


@dataclass
class CurveSpec:
    label: str
    x: list
    y: list
    color: str = "#000000"
    mode: str = "line"            # line | symbol | line+symbol
    legend: bool = True
    dash: bool = False
    symbol: str = "circle"        # circle | square | triangle | down_triangle | diamond
    open_symbol: bool = False
    size_scale: float = 1.0
    comment: str = ""             # 워크북 열 주석: 측정값 / 계산값 구분
    x_name: str = ""
    y_name: str = ""
    yerr: Optional[list] = None


@dataclass
class GraphSpec:
    id: str
    kind: str
    title: str
    xlabel: str
    ylabel: str
    curves: list = field(default_factory=list)
    x_range: Optional[tuple] = None   # (min, max, major)
    y_range: Optional[tuple] = None
    x_log: bool = False
    y_log: bool = False
    equal_aspect: bool = False
    legend_pos: Optional[tuple] = None   # 레이어 안 상대 위치 (0~1, 범례 중심). None 이면 preset 값
    notes: list = field(default_factory=list)
    dataset_ids: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def safe_id(text: str, maxlen: int = 40) -> str:
    s = re.sub(r"[^0-9A-Za-z]+", "_", text).strip("_")
    return (s or "g")[:maxlen]


def nice_step(span: float, target: int = 5) -> float:
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    return min((1, 2, 2.5, 5, 10), key=lambda m: abs(m * mag - raw)) * mag


def nice_range(vals, pad: float = 0.05, include_zero: bool = False) -> Optional[tuple]:
    a = np.asarray([v for v in vals if v is not None and np.isfinite(v)], float)
    if a.size == 0:
        return None
    lo, hi = float(a.min()), float(a.max())
    if include_zero:
        lo, hi = min(lo, 0.0), max(hi, 0.0)
    if hi == lo:
        hi, lo = hi + (abs(hi) * 0.05 or 1.0), lo - (abs(lo) * 0.05 or 1.0)
    span = hi - lo
    step = nice_step(span)
    return (round(math.floor((lo - pad * span) / step) * step, 12), round(math.ceil((hi + pad * span) / step) * step, 12),
            round(step, 12))


def log_range(vals) -> Optional[tuple]:
    a = np.asarray([v for v in vals if v is not None and np.isfinite(v) and v > 0], float)
    if a.size == 0:
        return None
    return (10.0 ** math.floor(math.log10(a.min()) + 1e-9), 10.0 ** math.ceil(math.log10(a.max()) - 1e-9), None)


def equal_ranges(xs, ys, y_floor_zero: bool) -> tuple[tuple, tuple]:
    """X, Y 축 길이가 같은 범위 (정사각 레이어에서 1 Ω 의 화면 길이가 같아진다)."""
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    span = max(xs.max() - xs.min(), ys.max() - ys.min(), 1e-12)
    step = nice_step(span * 1.1)
    x0 = math.floor(xs.min() / step) * step
    y0 = 0.0 if y_floor_zero else math.floor(ys.min() / step) * step
    n = max(math.ceil((xs.max() - x0) / step + 0.05), math.ceil((ys.max() - y0) / step + 0.05), 1)
    r = lambda v: round(v, 12)
    return (r(x0), r(x0 + n * step), r(step)), (r(y0), r(y0 + n * step), r(step))


def display_name(st) -> str:
    """범례에 쓰는 이름: '실험 정보 > 시료' 를 적었으면 그것, 아니면 파일 이름."""
    return st.meta.sample.strip() or st.dataset_id


def shown_fit(st):
    """그래프에 표시할 회로 피팅: 사용자가 확정한 회로, 없으면 AICc 가 가장 낮은 후보(‘후보 피팅’ 으로 표기)."""
    if not st.fits:
        return None, False
    if st.selected_circuit and st.selected_circuit in st.fits:
        return st.fits[st.selected_circuit], True
    best = min(st.fits.values(), key=lambda r: (not np.isfinite(r.aicc), r.aicc))
    return best, False


def _phase(z):
    return np.degrees(np.angle(z))


def build_graphs(states: list, settings, preset: dict, kinds: Optional[list] = None) -> list[GraphSpec]:
    states = [s for s in states if s.spectrum is not None]
    if not states:
        return []
    kinds = kinds or list(GRAPH_KINDS)
    groups = [states] if settings.overlay and len(states) > 1 else [[s] for s in states]
    out = []
    for grp in groups:
        multi = len(grp) > 1
        tag = "overlay" if multi else safe_id(grp[0].dataset_id, 22)
        ttl = "Overlay" if multi else grp[0].dataset_id
        cols = colors_for(max(len(grp), 2), preset.get("palette", ""))
        for kind in kinds:
            g = _build(kind, grp, tag, ttl, cols, multi, settings)
            if g is not None and g.curves:
                g.dataset_ids = [s.dataset_id for s in grp]
                g.legend_pos = (0.72, 0.88) if kind.endswith("resid") else (0.35, 0.88)
                if multi and kind in ("nyquist", "drt_nyquist", "bode_mag", "bode_phase"):
                    # 겹치기: 범례는 데이터셋당 한 줄(측정 기호)만. 선·기호의 뜻은 주석으로.
                    for c in g.curves:
                        if c.label.endswith(" · exp."):
                            c.label = c.label[:-len(" · exp.")]
                        else:
                            c.legend = False
                    g.notes.append({"nyquist": "○ 측정, 실선 회로 피팅, △ 측정 주파수에서의 피팅값",
                                    "drt_nyquist": "○ 측정, ◇+선 DRT 재구성"}.get(kind, "○ 측정, 실선 회로 피팅, 점선 DRT 재구성"))
                out.append(g)
    seen = {}
    for g in out:
        seen[g.id] = seen.get(g.id, 0) + 1
        if seen[g.id] > 1:
            g.id = f"{g.id}_{seen[g.id]}"
    return out


def _build(kind, grp, tag, ttl, cols, multi, settings) -> Optional[GraphSpec]:
    pre = lambda s: (display_name(s) + " · ") if multi else ""
    if kind in ("nyquist", "drt_nyquist"):
        is_ecm = kind == "nyquist"
        g = GraphSpec(("Nyq_" if is_ecm else "NyqDRT_") + tag, kind,
                      f"{ttl} — Nyquist ({'circuit fit' if is_ecm else 'DRT reconstruction'})", "Z' (Ω)", "−Z'' (Ω)",
                      equal_aspect=True)
        for i, s in enumerate(grp):
            f, z, rows = analysis_arrays(s.spectrum, s.selection)
            c_raw = cols[i] if multi else RAW
            g.curves.append(CurveSpec(pre(s) + "exp.", z.real.tolist(), (-z.imag).tolist(), c_raw, "symbol", open_symbol=True,
                                      comment=f"{s.dataset_id} | 측정값 | 원본 행 {rows.min()}–{rows.max()} 중 포함 {len(rows)}점",
                                      x_name="Z' exp", y_name=f"-Z'' exp {s.dataset_id}"))
            inc, _ = included_mask(s.spectrum, s.selection)
            if (~inc).any():
                g.notes.append(f"{s.dataset_id}: 사용자 지정으로 {int((~inc).sum())}점 제외(그래프·피팅에서 빠짐, Raw_Data 표에는 남음)")
            if is_ecm:
                r, confirmed = shown_fit(s)
                if r is None:
                    continue
                tagc = "" if confirmed else " [candidate]"
                c_fit = cols[i] if multi else ECM
                fd = ecm.dense_frequencies(*r.f_range)
                zd = ecm.predict(r.circuit, r.x, fd)
                zm = ecm.predict(r.circuit, r.x, f)
                g.curves.append(CurveSpec(pre(s) + f"fit{tagc}", zd.real.tolist(), (-zd.imag).tolist(), c_fit, "line",
                                          comment=f"{s.dataset_id} | 계산값: 회로 {r.circuit} 식을 로그 등간격 {len(fd)}점에서 계산 (측정점 아님)",
                                          x_name="Z' fit dense", y_name=f"-Z'' fit dense {s.dataset_id}"))
                g.curves.append(CurveSpec(pre(s) + "fit @ measured f", zm.real.tolist(), (-zm.imag).tolist(), c_fit, "symbol",
                                          symbol="triangle", open_symbol=True, size_scale=0.8,
                                          comment=f"{s.dataset_id} | 계산값: 회로 {r.circuit} 의 측정 주파수에서의 예측",
                                          x_name="Z' fit", y_name=f"-Z'' fit {s.dataset_id}"))
                g.notes.append(f"{s.dataset_id}: 회로 {r.circuit}" + ("" if confirmed else " — 미확정(후보 피팅)"))
            elif s.drt is not None:
                d = s.drt
                c_fit = cols[i] if multi else DRT
                g.curves.append(CurveSpec(pre(s) + "DRT reconstruction", d.z_rec_re, [-v for v in d.z_rec_im], c_fit, "line+symbol",
                                          symbol="diamond", open_symbol=True, size_scale=0.8,
                                          comment=f"{s.dataset_id} | 계산값: DRT 로부터 측정 주파수에서 재구성 ({d.software})",
                                          x_name="Z' DRT", y_name=f"-Z'' DRT {s.dataset_id}"))
        zoom = settings.nyquist_view != "전체"
        xs = [v for c in g.curves for v in c.x]
        ys = [v for c in g.curves for v in c.y]
        if zoom:
            keep = [(x, y) for x, y in zip(xs, ys) if y >= 0]
            hidden = len(xs) - len(keep)
            if keep:
                xs, ys = [k[0] for k in keep], [k[1] for k in keep]
            if hidden:
                g.notes.append(f"확대 보기: −Z'' < 0 인 점 {hidden}개는 축 범위 밖 (워크북에는 모두 포함)")
        if xs:
            g.x_range, g.y_range = equal_ranges(xs, ys, y_floor_zero=zoom)
        return g
    if kind in ("bode_mag", "bode_phase"):
        mag = kind == "bode_mag"
        g = GraphSpec(("BodeMag_" if mag else "BodePh_") + tag, kind, f"{ttl} — Bode {'|Z|' if mag else 'phase'}",
                      "Frequency (Hz)", "|Z| (Ω)" if mag else "Phase(Z) (°)", x_log=True, y_log=mag)
        val = (lambda z: np.abs(z)) if mag else _phase
        nm = "|Z|" if mag else "phase"
        for i, s in enumerate(grp):
            f, z, rows = analysis_arrays(s.spectrum, s.selection)
            g.curves.append(CurveSpec(pre(s) + "exp.", f.tolist(), val(z).tolist(), cols[i] if multi else RAW, "symbol", open_symbol=True,
                                      comment=f"{s.dataset_id} | 측정값에서 계산 ({nm})", x_name="f", y_name=f"{nm} exp {s.dataset_id}"))
            r, confirmed = shown_fit(s)
            if r is not None:
                fd = ecm.dense_frequencies(*r.f_range)
                g.curves.append(CurveSpec(pre(s) + "circuit fit" + ("" if confirmed else " [candidate]"), fd.tolist(),
                                          val(ecm.predict(r.circuit, r.x, fd)).tolist(), cols[i] if multi else ECM, "line",
                                          comment=f"{s.dataset_id} | 계산값: 회로 {r.circuit}", x_name="f dense", y_name=f"{nm} fit {s.dataset_id}"))
            if s.drt is not None:
                d = s.drt
                zr = np.array(d.z_rec_re) + 1j * np.array(d.z_rec_im)
                g.curves.append(CurveSpec(pre(s) + "DRT reconstruction", d.f, val(zr).tolist(), cols[i] if multi else DRT, "line", dash=True,
                                          comment=f"{s.dataset_id} | 계산값: DRT 재구성", x_name="f", y_name=f"{nm} DRT {s.dataset_id}"))
        g.x_range = log_range([v for c in g.curves for v in c.x])
        ys = [v for c in g.curves for v in c.y]
        g.y_range = log_range(ys) if mag else nice_range(ys, pad=0.08)
        if not mag:
            g.notes.append("위상 = atan2(Im Z, Re Z) [°] — 용량성이면 음수, 유도성이면 양수")
        return g
    if kind in ("ecm_resid", "drt_resid", "kk_resid"):
        names = {"ecm_resid": ("ResECM_", "circuit-fit residuals"), "drt_resid": ("ResDRT_", "DRT-reconstruction residuals"),
                 "kk_resid": ("ResKK_", "Lin-KK residuals")}[kind]
        g = GraphSpec(names[0] + tag, kind, f"{ttl} — {names[1]}", "Frequency (Hz)", "Residual (% of |Z|)", x_log=True)
        for i, s in enumerate(grp):
            f, z, _ = analysis_arrays(s.spectrum, s.selection)
            if kind == "ecm_resid":
                r, _c = shown_fit(s)
                if r is None:
                    continue
                d = (z - ecm.predict(r.circuit, r.x, f)) / np.abs(z) * 100
                fx, re_, im_ = f, d.real, d.imag
            elif kind == "drt_resid":
                if s.drt is None:
                    continue
                fx = np.array(s.drt.f)
                re_, im_ = np.array(s.drt.res_real_pct), np.array(s.drt.res_imag_pct)
            else:
                if s.kk is None:
                    continue
                fx, re_, im_ = np.array(s.kk.f), np.array(s.kk.res_real_pct), np.array(s.kk.res_imag_pct)
            col = cols[i] if multi else None
            g.curves.append(CurveSpec(pre(s) + "Δ real", list(map(float, fx)), list(map(float, re_)), col or "#0072B2", "line+symbol",
                                      symbol="circle", size_scale=0.7, comment=f"{s.dataset_id} | 계산값: (Re Z_측정 − Re Z_모델)/|Z_측정| × 100",
                                      x_name="f", y_name=f"res real {s.dataset_id}"))
            g.curves.append(CurveSpec(pre(s) + "Δ imag", list(map(float, fx)), list(map(float, im_)), col or "#D55E00", "line+symbol",
                                      symbol="triangle", open_symbol=True, size_scale=0.7, dash=multi,
                                      comment=f"{s.dataset_id} | 계산값: (Im Z_측정 − Im Z_모델)/|Z_측정| × 100",
                                      x_name="f", y_name=f"res imag {s.dataset_id}"))
        if not g.curves:
            return None
        g.x_range = log_range([v for c in g.curves for v in c.x])
        g.curves.append(CurveSpec("zero", [g.x_range[0], g.x_range[1]], [0.0, 0.0], "#888888", "line", legend=False,
                                  comment="기준선 (0)", x_name="f", y_name="zero"))
        g.y_range = nice_range([v for c in g.curves for v in c.y], pad=0.1, include_zero=True)
        g.notes.append("잔차 = (측정 − 모델)/|Z_측정| × 100 %. |Z| 로 나누므로 실수부·허수부가 0 에 가까운 점에서도 값이 튀지 않습니다.")
        return g
    if kind == "drt":
        g = GraphSpec("DRT_" + tag, kind, f"{ttl} — DRT", "τ (s)", "γ(ln τ) (Ω)", x_log=True)
        for i, s in enumerate(grp):
            d = s.drt
            if d is None:
                continue
            g.curves.append(CurveSpec(pre(s) + "DRT", d.tau, d.gamma, cols[i] if multi else DRT, "line",
                                      comment=f"{s.dataset_id} | 계산값: {d.software}, λ = {d.lambda_value:.3g}",
                                      x_name="tau", y_name=f"gamma {s.dataset_id}"))
            lo, hi = d.tau_window
            g.notes.append(f"{s.dataset_id}: 측정 주파수에 대응하는 τ 범위 {lo:.3g} – {hi:.3g} s (τ = 1/(2πf)), λ = {d.lambda_value:.3g} ({d.lambda_selection})")
            unstable = [p for p in d.peaks if not p.get("stable", True)]
            if unstable:
                g.notes.append(f"{s.dataset_id}: 불안정/경계 피크 {len(unstable)}개 — 표 참조")
        if not g.curves:
            return None
        g.x_range = log_range([v for c in g.curves for v in c.x])
        r = nice_range([v for c in g.curves for v in c.y], pad=0.08, include_zero=True)
        g.y_range = (0.0, r[1], r[2])            # γ ≥ 0 (비음수 제약)
        return g
    return None
