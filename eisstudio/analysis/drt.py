"""DRT (완화시간 분포) — pyDRTtools 의 simple_run (Tikhonov/ridge 정규화 + RBF 이산화) 을 그대로 호출한다.

pyDRTtools 0.2 소스(runs.py, basics.py)에서 직접 확인한 정의:
    Z(ω) = R∞ + jωL + ∫ γ(ln τ)/(1 + jωτ) d ln τ ,  ω = 2πf          (γ 단위: Ω)
    γ(ln τ) = Σ_m x_m · φ(ε·(ln τ − ln τ_m)),  배치점 τ_m = 1/f_m  (※ 1/(2πf) 가 아님)
    미지수 (L, R∞, x_m) 전부에 ≥ 0 제약 (cvxopt 이차계획법)  → γ ≥ 0, L ≥ 0, R∞ ≥ 0
    λ 선택 기준 함수: parameter_selection.compute_GCV / mGCV / rGCV / LC / re_im_cv,  탐색 범위 [1e-7, 1]
    출력 τ 격자: 측정 τ 범위 양쪽으로 0.5 decade 확장, 점 수 = 10 × 주파수 개수

pyDRTtools 0.2 에서 실제로 확인한 문제와 이 앱의 처리:
  · 내장 λ 자동 선택(basics.optimal_lambda, SLSQP)은 examples/ 의 합성 데이터에서 GCV·mGCV·rGCV 의 경우 '시작값 그대로' 를
    돌려주고(시작값 1e-5, 1e-3, 1e-1), LC·re-im 은 시작값에 따라 결과가 달라진다. 그래서 기준 함수는 pyDRTtools 것을 그대로 쓰고,
    최솟값 탐색만 이 앱이 한다: log λ 격자(36점) 훑기 → 가장 낮은 점 주변에서 bounded 1차원 최소화.
    찾은 λ 를 cv_type='custom' 으로 simple_run 에 넘긴다.
  · k-fold 기준(compute_kf_cv)은 TypeError 로 실행되지 않는다 → 제공하지 않는다.
  · data_used='Re Data' 분기는 오타(entry.lambda_lambda)로 실행되지 않는다 → 제공하지 않는다.

이 앱이 덧붙이는 것(=pyDRTtools 밖, 앱 자체 정의)은 위 λ 탐색, 피크 표, 안정성 표시이며 아래 상수로 기준을 밝힌다.
"""
from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import sys
import types
from dataclasses import dataclass, field

import numpy as np

PEAK_PROMINENCE_REL = 0.05     # 피크로 셀 최소 prominence: γ 최댓값의 5 %
STABLE_TOL_DECADE = 0.30       # λ 를 ÷10, ×10 했을 때 피크 위치가 이 안(log10 τ)에 남아 있으면 '안정'
OVERLAP_VALLEY_REL = 0.50      # 이웃 피크 사이 골이 낮은 쪽 피크 높이의 50 % 보다 높으면 '겹침'
LAMBDA_BOUNDS = (1e-7, 1.0)    # pyDRTtools optimal_lambda 의 탐색 범위

MODEL_TEXT = "Z(ω) = R∞ + jωL + ∫ γ(ln τ)/(1 + jωτ) d ln τ,  ω = 2πf,  γ 단위 Ω"


def load_pydrt():
    """pyDRTtools 계산 모듈만 불러온다.

    pyDRTtools/__init__.py 는 자체 GUI(PyQt5)까지 import 하므로, 패키지 초기화를 건너뛰고
    runs / basics 만 읽는다 (계산 코드는 수정하지 않는다).
    """
    if "pyDRTtools.runs" not in sys.modules:
        if "pyDRTtools" not in sys.modules:
            spec = importlib.util.find_spec("pyDRTtools")
            if spec is None:
                raise RuntimeError("pyDRTtools 가 설치되어 있지 않습니다.")
            pkg = types.ModuleType("pyDRTtools")
            pkg.__path__ = list(spec.submodule_search_locations)
            pkg.__spec__ = spec
            sys.modules["pyDRTtools"] = pkg
        with contextlib.redirect_stdout(io.StringIO()):
            importlib.import_module("pyDRTtools.runs")
        from cvxopt import solvers
        solvers.options["show_progress"] = False
    return sys.modules["pyDRTtools.runs"]


def software_text() -> str:
    from importlib.metadata import version
    return f"pyDRTtools {version('pyDRTtools')} (runs.simple_run, cvxopt {version('cvxopt')})"


@dataclass
class DrtResult:
    software: str
    model_text: str
    settings: dict
    lambda_value: float
    lambda_selection: str
    f: list
    z_meas_re: list
    z_meas_im: list
    tau: list
    gamma: list
    R_inf: float
    L: float
    z_rec_re: list
    z_rec_im: list
    res_real_pct: list
    res_imag_pct: list
    tau_window: tuple
    r_pol_total: float
    peaks: list = field(default_factory=list)
    sensitivity: list = field(default_factory=list)
    flags: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def _solve(f, z, cfg, cv_type, reg_param):
    runs = load_pydrt()
    entry = runs.EIS_object(f.copy(), z.real.copy(), z.imag.copy())
    with contextlib.redirect_stdout(io.StringIO()):
        runs.simple_run(entry, rbf_type=cfg["drt_rbf"], data_used=cfg["drt_data_used"], induct_used=int(cfg["drt_induct"]),
                        der_used=cfg["drt_der"], cv_type=cv_type, reg_param=float(reg_param),
                        shape_control=cfg["drt_shape_control"], coeff=float(cfg["drt_coeff"]))
    lam = float(np.ravel(entry.lambda_value)[0])
    return entry, lam, np.asarray(entry.out_tau_vec, float), np.asarray(entry.gamma, float).ravel()


CRITERIA = {"GCV": "compute_GCV", "mGCV": "compute_mGCV", "rGCV": "compute_rGCV", "LC": "compute_LC", "re-im": "compute_re_im_cv"}
N_LAMBDA_GRID = 36


def select_lambda(entry, cfg: dict, mode: str) -> tuple[float, list]:
    """pyDRTtools 의 기준 함수를 [1e-7, 1] 에서 최소화. 반환: (λ, [(λ, 기준값) 격자 훑기 결과])."""
    from scipy.optimize import minimize_scalar
    param = sys.modules["pyDRTtools.parameter_selection"]
    fn = getattr(param, CRITERIA[mode])
    args = (entry.A_re, entry.A_im, entry.b_re, entry.b_im, entry.M, cfg["drt_data_used"], int(cfg["drt_induct"]))

    def crit(log_lam: float) -> float:
        with contextlib.redirect_stdout(io.StringIO()):
            return float(np.ravel(fn(np.array([log_lam]), *args))[0])

    grid = np.linspace(np.log(LAMBDA_BOUNDS[0]), np.log(LAMBDA_BOUNDS[1]), N_LAMBDA_GRID)
    vals = np.array([crit(g) for g in grid])
    if not np.isfinite(vals).any():
        raise RuntimeError(f"λ 선택 기준({mode}) 값이 계산되지 않았습니다.")
    i = int(np.nanargmin(vals))
    lo, hi = grid[max(i - 1, 0)], grid[min(i + 1, len(grid) - 1)]
    res = minimize_scalar(crit, bounds=(lo, hi), method="bounded", options={"xatol": 1e-3})
    best = res.x if np.isfinite(res.fun) and res.fun <= vals[i] else grid[i]
    return float(np.exp(best)), [(float(np.exp(g)), float(v)) for g, v in zip(grid, vals)]


def find_peaks(tau: np.ndarray, gamma: np.ndarray) -> list[dict]:
    """피크 위치·높이·적분 구간·면적. 높이(γ 극댓값)와 면적(∫γ dlnτ)은 서로 다른 양이다."""
    from scipy.signal import find_peaks as sp_find
    gmax = float(gamma.max()) if gamma.size else 0.0
    if gmax <= 0:
        return []
    idx, _ = sp_find(gamma, prominence=PEAK_PROMINENCE_REL * gmax)
    ln_tau = np.log(tau)
    peaks = []
    for j, i in enumerate(idx):
        lo_lim = idx[j - 1] if j > 0 else 0
        hi_lim = idx[j + 1] if j + 1 < len(idx) else len(tau) - 1
        a = lo_lim + int(np.argmin(gamma[lo_lim:i + 1]))
        b = i + int(np.argmin(gamma[i:hi_lim + 1]))
        area = float(np.trapezoid(gamma[a:b + 1], ln_tau[a:b + 1]))
        notes = []
        for edge, other in ((a, idx[j - 1] if j > 0 else None), (b, idx[j + 1] if j + 1 < len(idx) else None)):
            if other is not None and gamma[edge] > OVERLAP_VALLEY_REL * min(gamma[i], gamma[other]):
                notes.append("이웃 피크와 겹침 — 면적은 경계 위치에 따라 달라지는 참고값")
                break
        peaks.append({"tau_peak_s": float(tau[i]), "f_peak_Hz": float(1 / (2 * np.pi * tau[i])), "height_Ohm": float(gamma[i]),
                      "int_tau_low_s": float(tau[a]), "int_tau_high_s": float(tau[b]), "area_Ohm": area,
                      "stability": "민감도 미계산", "note": "; ".join(notes)})
    return peaks


def run_drt(f: np.ndarray, z: np.ndarray, cfg: dict, cancel=None) -> DrtResult:
    f, z = np.asarray(f, float), np.asarray(z, complex)
    flags = []
    n_ind = int((z.imag > 0).sum())
    induct = int(cfg["drt_induct"])
    if induct == 2:
        keep = z.imag < 0
        flags.append(f"유도성 점 {int((~keep).sum())}개(Im Z ≥ 0)를 DRT 입력에서 뺐습니다 — 사용 {int(keep.sum())}점, "
                     f"{f[keep].min():.4g}–{f[keep].max():.4g} Hz.")
        f, z = f[keep], z[keep]
    elif induct == 0 and n_ind:
        flags.append(f"유도성 점 {n_ind}개가 있는데 L 없이 피팅했습니다. γ ≥ 0 인 RC-DRT 는 유도성 응답을 표현하지 못하므로 "
                     "고주파 쪽 재구성 잔차를 확인하세요.")
    if f.size < 5:
        raise ValueError("DRT 에 쓸 점이 5개 미만입니다.")
    mode = cfg["drt_lambda_mode"]
    scan = []
    if mode == "custom":
        lam_in = float(cfg["drt_lambda"])
    else:
        entry0, _, _, _ = _solve(f, z, cfg, "custom", cfg["drt_lambda"])       # 행렬(A, M) 조립용
        lam_in, scan = select_lambda(entry0, cfg, mode)
    entry, lam, tau, gamma = _solve(f, z, cfg, "custom", lam_in)
    z_rec = np.asarray(entry.mu_Z_re, float) + 1j * np.asarray(entry.mu_Z_im, float)
    names = {"custom": "직접 입력"}
    names.update({k: f"pyDRTtools {k} 기준을 [1e-7, 1] 에서 최소화 (탐색은 앱이 수행)" for k in CRITERIA})
    if mode != "custom" and (lam <= LAMBDA_BOUNDS[0] * 1.05 or lam >= LAMBDA_BOUNDS[1] / 1.05):
        flags.append(f"자동 선택된 λ = {lam:.3g} 가 탐색 범위 경계({LAMBDA_BOUNDS[0]:g}–{LAMBDA_BOUNDS[1]:g})에 닿았습니다 — "
                     "선택 기준이 최적점을 찾지 못했을 수 있으니 다른 선택 방법·직접 입력과 비교하세요.")
    if cfg["drt_data_used"] == "Im Data":
        flags.append("허수부만 사용: R∞ 는 추정되지 않습니다(0 으로 표시). 실수부 재구성·잔차에는 R∞ 가 빠져 있습니다.")
    win = (float(1 / (2 * np.pi * f.max())), float(1 / (2 * np.pi * f.min())))
    peaks = find_peaks(tau, gamma)
    # λ 민감도
    sens = []
    if cfg.get("drt_sensitivity"):
        for factor in (0.1, 10.0):
            if cancel is not None and cancel():
                break
            lam2 = lam * factor
            try:
                _, _, t2, g2 = _solve(f, z, cfg, "custom", lam2)
            except Exception as e:
                flags.append(f"λ = {lam2:.3g} 민감도 계산 실패: {e}")
                continue
            sens.append({"lambda": lam2, "tau": t2.tolist(), "gamma": g2.tolist(),
                         "peak_tau": [p["tau_peak_s"] for p in find_peaks(t2, g2)]})
    edge_lo, edge_hi = tau.min() * 10 ** 0.2, tau.max() / 10 ** 0.2
    for p in peaks:
        t = p["tau_peak_s"]
        tags = []
        if t < win[0] or t > win[1]:
            tags.append("측정 창 밖")
        if t < edge_lo or t > edge_hi:
            tags.append("격자 경계")
        if len(sens) == 2:
            ok = all(any(abs(np.log10(t / q)) <= STABLE_TOL_DECADE for q in s["peak_tau"]) for s in sens)
            if not ok:
                tags.append("λ 변화에 불안정")
        p["stable"] = not tags
        if len(sens) != 2:
            tags.append("민감도 미계산")
        p["stability"] = "안정" if not tags else " · ".join(tags)
    # 저주파/고주파 끝에서 γ 가 0 으로 돌아오지 않는 경우
    gmax = float(gamma.max()) if gamma.size else 0.0
    if gmax > 0:
        i_hi = np.argmax(tau)
        i_lo = np.argmin(tau)
        if gamma[i_hi] > 0.2 * gmax or any(p["tau_peak_s"] > win[1] for p in peaks):
            flags.append("τ 가 큰 쪽(저주파) 끝에서 γ 가 0 으로 돌아오지 않거나 피크가 측정 창 밖에 있습니다. 저주파 꼬리가 "
                         "RC-DRT 에 억지로 실렸을 수 있습니다 — 이 구간의 γ·면적은 해석하지 말고, '분석 범위' 에서 저주파 한계를 "
                         "바꿔 결과가 어떻게 달라지는지 비교하세요.")
        if gamma[i_lo] > 0.2 * gmax or any(p["tau_peak_s"] < win[0] for p in peaks):
            flags.append("τ 가 작은 쪽(고주파) 끝에서 γ 가 0 으로 돌아오지 않거나 피크가 측정 창 밖에 있습니다.")
    if not cfg.get("drt_sensitivity"):
        flags.append("λ 민감도를 계산하지 않았습니다 — 한 가지 λ 설정만으로 피크를 해석하지 마세요.")
    res = (z - z_rec) / np.abs(z) * 100
    worst = int(np.argmax(np.abs(res)))
    flags.append(f"재구성 잔차가 가장 큰 점: {f[worst]:.4g} Hz, |Δ| = {abs(res[worst]):.3g} % (|Z| 대비)"
                 + (" — 유도성 구간(Im Z > 0)에 있습니다. 직렬 L 하나로는 이 구간이 다 표현되지 않는다는 뜻일 수 있습니다." if z.imag[worst] > 0 else ""))
    settings = {"rbf_type": cfg["drt_rbf"], "data_used": cfg["drt_data_used"], "induct_used": induct, "der_used": cfg["drt_der"],
                "lambda_mode": mode, "reg_param_input": cfg["drt_lambda"], "lambda_scan": scan, "shape_control": cfg["drt_shape_control"],
                "coeff": cfg["drt_coeff"], "nonnegativity": "γ, R∞, L ≥ 0 (pyDRTtools 고정)", "collocation": "τ_m = 1/f_m",
                "n_points": int(f.size), "f_min_Hz": float(f.min()), "f_max_Hz": float(f.max()),
                "peak_prominence_rel": PEAK_PROMINENCE_REL, "stable_tol_decade": STABLE_TOL_DECADE}
    return DrtResult(
        software=software_text(), model_text=MODEL_TEXT, settings=settings, lambda_value=lam, lambda_selection=names.get(mode, mode),
        f=f.tolist(), z_meas_re=z.real.tolist(), z_meas_im=z.imag.tolist(), tau=tau.tolist(), gamma=gamma.tolist(),
        R_inf=float(entry.R), L=float(entry.L), z_rec_re=z_rec.real.tolist(), z_rec_im=z_rec.imag.tolist(),
        res_real_pct=res.real.tolist(), res_imag_pct=res.imag.tolist(), tau_window=win,
        r_pol_total=float(np.trapezoid(gamma, np.log(tau))), peaks=peaks, sensitivity=sens, flags=flags)
