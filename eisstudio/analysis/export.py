"""결과 표(10종) + 요약·설정 내보내기.

계산하지 않은 항목은 비워 두지 않고 'not calculated' 로 적는다.
"""
from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from .. import __version__
from . import ecm
from .validate import analysis_arrays, raw_table, validate


def _cplx_cols(z: np.ndarray, suffix: str) -> dict:
    return {f"Zreal_{suffix}_Ohm": z.real, f"Zimag_{suffix}_Ohm": z.imag, f"minus_Zimag_{suffix}_Ohm": -z.imag,
            f"Zmod_{suffix}_Ohm": np.abs(z), f"phase_{suffix}_deg": np.degrees(np.angle(z))}


def build_tables(states: list, settings) -> dict:
    """{시트 이름: DataFrame}. 결과가 없는 표는 빈 DataFrame."""
    from ..origin.spec import shown_fit
    raw, fit_m, fit_d, par, cmp_, drt, rec, peaks, kk, sens = ([] for _ in range(10))
    for s in states:
        if s.spectrum is None:
            continue
        raw.append(raw_table(s.spectrum, s.selection))
        f, z, rows = analysis_arrays(s.spectrum, s.selection)
        window = f"{f.min():.6g}–{f.max():.6g} Hz, {f.size}점"
        shown, confirmed = shown_fit(s)
        for cs, r in s.fits.items():
            status = "확정(사용자 선택)" if (confirmed and r is shown) else "후보 피팅(candidate fit)"
            zm = ecm.predict(r.circuit, r.x, f)
            fit_m.append(pd.DataFrame({"dataset_id": s.dataset_id, "circuit": r.circuit, "status": status, "original_row": rows,
                                       "f_Hz": f, **_cplx_cols(zm, "fit"),
                                       "residual_real_Ohm": z.real - zm.real, "residual_imag_Ohm": z.imag - zm.imag}))
            fd = ecm.dense_frequencies(*r.f_range)
            fit_d.append(pd.DataFrame({"dataset_id": s.dataset_id, "circuit": r.circuit, "status": status, "f_Hz": fd,
                                       **_cplx_cols(ecm.predict(r.circuit, r.x, fd), "fit")}))
            for p in r.params:
                par.append({"dataset_id": s.dataset_id, "circuit": r.circuit, "status": status, "parameter": p["name"],
                            "value": p["value"], "unit": p["unit"], "initial_value": p["initial"],
                            "lower_bound": p["lower"], "upper_bound": p["upper"], "std_error": p["stderr"],
                            "rel_std_error_pct": p["rel_stderr_pct"], "ci95_low": p["ci95_low"], "ci95_high": p["ci95_high"],
                            "uncertainty_method": "Jacobian 선형 근사 (cov = s²(JᵀJ)⁻¹)", "flags": p["flags"]})
            cmp_.append({"dataset_id": s.dataset_id, "data_window": window, "circuit": r.circuit, "topology": r.topology,
                         "status": status, "n_params": r.n_params, "n_points": r.n_points, "weighting": r.weighting,
                         "SSR_weighted": r.ssr_weighted, "reduced_chi2_weighted": r.reduced_chi2_weighted,
                         "RMSE_real_Ohm": r.rmse_real_Ohm, "RMSE_imag_Ohm": r.rmse_imag_Ohm,
                         "RMSE_complex_Ohm": r.rmse_complex_Ohm, "max_abs_residual_Ohm": r.max_abs_resid_Ohm,
                         "relative_RMSE_pct_of_modZ": r.rel_rmse_pct, "AIC": r.aic, "AICc": r.aicc, "BIC": r.bic,
                         "converged": r.converged, "starts": r.n_starts, "starts_reaching_best": r.n_starts_near_best,
                         "flags": " | ".join(r.flags)})
        d = s.drt
        if d is not None:
            tau = np.array(d.tau)
            drt.append(pd.DataFrame({"dataset_id": s.dataset_id, "tau_s": tau, "equivalent_f_Hz": 1 / (2 * np.pi * tau),
                                     "gamma_Ohm": d.gamma,
                                     "inside_measured_window": (tau >= d.tau_window[0]) & (tau <= d.tau_window[1])}))
            zr = np.array(d.z_rec_re) + 1j * np.array(d.z_rec_im)
            fd_ = np.array(d.f)
            zmeas = np.array(d.z_meas_re) + 1j * np.array(d.z_meas_im)
            rec.append(pd.DataFrame({"dataset_id": s.dataset_id, "f_Hz": fd_, **_cplx_cols(zr, "DRT"),
                                     "residual_real_Ohm": zmeas.real - zr.real, "residual_imag_Ohm": zmeas.imag - zr.imag,
                                     "residual_real_pct_of_modZ": d.res_real_pct, "residual_imag_pct_of_modZ": d.res_imag_pct}))
            for p in d.peaks:
                peaks.append({"dataset_id": s.dataset_id, **p})
            for sv in d.sensitivity:
                sens.append(pd.DataFrame({"dataset_id": s.dataset_id, "lambda": sv["lambda"], "tau_s": sv["tau"], "gamma_Ohm": sv["gamma"]}))
        if s.kk is not None:
            k = s.kk
            kk.append(pd.DataFrame({"dataset_id": s.dataset_id, "f_Hz": k.f, "Zreal_LinKK_Ohm": k.z_fit_re, "Zimag_LinKK_Ohm": k.z_fit_im,
                                    "residual_real_pct_of_modZ": k.res_real_pct, "residual_imag_pct_of_modZ": k.res_imag_pct}))
    cat = lambda xs: pd.concat(xs, ignore_index=True) if xs else pd.DataFrame()
    return {"Raw_Data": cat(raw), "ECM_Fit_At_Measured_Freq": cat(fit_m), "ECM_Fit_Dense": cat(fit_d),
            "ECM_Parameters": pd.DataFrame(par), "Model_Comparison": pd.DataFrame(cmp_), "DRT": cat(drt),
            "DRT_Reconstruction": cat(rec), "DRT_Peaks": pd.DataFrame(peaks), "LinKK": cat(kk), "DRT_Sensitivity": cat(sens)}


def environment() -> dict:
    env = {"EIS Studio": __version__, "python": sys.version.split()[0], "platform": platform.platform()}
    for mod in ("numpy", "scipy", "pandas", "impedance", "pyDRTtools", "cvxopt", "matplotlib", "PySide6"):
        try:
            from importlib.metadata import version
            env[mod] = version(mod)
        except Exception:
            env[mod] = "미설치/확인 불가"
    return env


def summary_text(states: list, settings) -> str:
    """분석 요약 (한국어, Markdown). '제공된 정보 / 직접 계산 / 해석' 을 구분해 적는다."""
    from ..origin.spec import shown_fit
    from ..schema import Metadata
    L = [f"# EIS 분석 요약", "", f"- 작성: EIS Studio {__version__}, {time.strftime('%Y-%m-%d %H:%M')}",
         "- 이 문서의 수치는 모두 앱이 원본 파일에서 직접 계산한 값입니다. 물리적 메커니즘 해석은 포함하지 않습니다.", ""]
    for s in states:
        if s.spectrum is None:
            continue
        L += [f"## {s.dataset_id}", "", f"원본: `{s.source_path}`", "", "### 1. 제공된 실험 정보"]
        for k, lab in Metadata.LABELS.items():
            v = getattr(s.meta, k).strip()
            L.append(f"- {lab}: {v if v else '확인 필요 (입력되지 않음)'}")
        L.append("- 면적 정규화: 하지 않음 (단위 Ω 그대로). 면적이 입력돼도 자동 환산하지 않습니다.")
        L += ["", "### 2. 입력 검증 (직접 계산)"]
        for lvl, msg in validate(s.spectrum, s.selection)["items"]:
            L.append(f"- {'⚠ ' if lvl != 'info' else ''}{msg}")
        L += ["", "### 3. Lin-KK (직접 계산)"]
        if s.kk is None:
            L.append("- not calculated")
        else:
            k = s.kk
            L += [f"- 방법: {k.method}", f"- 설정: {json.dumps(k.settings, ensure_ascii=False)}",
                  f"- RC 요소 수 M = {k.M}, μ = {k.mu:.3f}",
                  f"- 잔차 (|Z| 대비 %): 실수부 RMS {k.rms_real_pct:.3g}, 최대 {k.max_real_pct:.3g} / 허수부 RMS {k.rms_imag_pct:.3g}, 최대 {k.max_imag_pct:.3g}",
                  "- 잔차가 큰 주파수: " + ", ".join(f"{f:.4g} Hz ({m:.2g} %)" for f, m in k.worst)]
            L += [f"- ⚠ {n}" for n in k.notes]
            L.append("- 한계: 이 검사는 KK 를 만족하는 모델로 재현되는 정도만 보여 줍니다. 선형성·정상성·인과성 전체를 "
                     "독립적으로 증명하지 않으며, 그 확인에는 진폭을 바꾼 측정·반복 측정 등 추가 측정이 필요합니다.")
        L += ["", "### 4. 등가회로 피팅 (직접 계산)"]
        if not s.fits:
            L.append("- not calculated")
        else:
            shown, confirmed = shown_fit(s)
            L.append(f"- 목적함수: S = Σ w²[(ΔRe)² + (ΔIm)²], 가중 = {settings.weighting} "
                     + ("(w = 1/|Z|; 측정 불확도가 없어 '오차가 |Z| 에 비례한다' 는 가정을 둠)" if settings.weighting == "modulus" else "(w = 1)"))
            L.append(f"- 다중 초기값 {settings.n_starts}회 (seed {settings.seed}), 표준오차는 Jacobian 선형 근사")
            L.append(f"- 표시 회로: `{shown.circuit}` — " + ("사용자 확정" if confirmed else "**미확정 후보 피팅** (AICc 최소 후보를 임시 표시)"))
            L += ["", "| 회로 | 매개변수 수 | 가중 SSR | RMSE (Ω) | AICc | BIC | 수렴 | 표시 |", "|---|---|---|---|---|---|---|---|"]
            for r in sorted(s.fits.values(), key=lambda r: r.aicc):
                L.append(f"| `{r.circuit}` | {r.n_params} | {r.ssr_weighted:.4g} | {r.rmse_complex_Ohm:.4g} | {r.aicc:.2f} | {r.bic:.2f} | "
                         f"{'예' if r.converged else '아니오'} | {'; '.join(r.flags) if r.flags else '—'} |")
            L += ["", "- AIC/AICc/BIC 는 같은 데이터·같은 가중에서만 비교할 수 있고, 가중 잔차가 독립 정규분포라는 가정에 기반합니다. "
                      "지표 하나만으로 회로를 정하지 않습니다 — 잔차 그래프의 구조, 매개변수 불확도·경계 도달 여부를 함께 보세요."]
            L += ["", f"#### `{shown.circuit}` 매개변수", "", "| 매개변수 | 값 | 단위 | 표준오차 | 상대오차 % | 표시 |", "|---|---|---|---|---|---|"]
            for p in shown.params:
                L.append(f"| {p['name']} | {p['value']:.6g} | {p['unit']} | {p['stderr']:.3g} | {p['rel_stderr_pct']:.3g} | {p['flags'] or '—'} |")
            L.append("")
            L.append("- CPE 의 Q 는 정전용량이 아닙니다 (단위 Ω⁻¹·sⁿ). 유효 정전용량: not calculated.")
        L += ["", "### 5. DRT (직접 계산)"]
        d = s.drt
        if d is None:
            L.append("- not calculated")
        else:
            L += [f"- 구현: {d.software}", f"- 모델: {d.model_text}",
                  f"- 설정: {json.dumps(d.settings, ensure_ascii=False)}",
                  f"- λ = {d.lambda_value:.4g} ({d.lambda_selection})",
                  f"- 입력 주파수 {min(d.f):.6g}–{max(d.f):.6g} Hz ({len(d.f)}점), τ 격자 {min(d.tau):.3g}–{max(d.tau):.3g} s ({len(d.tau)}점)",
                  f"- R∞ = {d.R_inf:.6g} Ω, L = {d.L:.4g} H, ∫γ dlnτ = {d.r_pol_total:.6g} Ω",
                  f"- 재구성 잔차 (|Z| 대비 %): 실수부 RMS {np.sqrt(np.mean(np.square(d.res_real_pct))):.3g}, 허수부 RMS {np.sqrt(np.mean(np.square(d.res_imag_pct))):.3g}"]
            L += [f"- ⚠ {x}" for x in d.flags]
            if d.peaks:
                L += ["", "| τ_peak (s) | f_peak (Hz) | 높이 γ (Ω) | 적분 구간 τ (s) | ∫γ dlnτ (Ω) | 안정성 |", "|---|---|---|---|---|---|"]
                for p in d.peaks:
                    L.append(f"| {p['tau_peak_s']:.4g} | {p['f_peak_Hz']:.4g} | {p['height_Ohm']:.4g} | {p['int_tau_low_s']:.3g}–{p['int_tau_high_s']:.3g} | "
                             f"{p['area_Ohm']:.4g} | {p['stability']} |")
                L.append("")
                L.append("- 피크 높이는 γ 의 극댓값, 면적은 양옆 극솟값 사이의 ∫γ dlnτ 입니다 (둘은 다른 양). "
                         "겹친 피크는 임의로 분해하지 않았습니다. 피크를 특정 반응에 대응시키지 않았고, 피크 수로 회로를 정하지도 않았습니다.")
        L.append("")
    L += ["## 환경", ""] + [f"- {k}: {v}" for k, v in environment().items()]
    return "\n".join(L)


def export_all(states: list, settings, out_dir, preset: dict | None = None) -> dict:
    """XLSX 1개 + CSV 폴더 + 요약(.md) + 설정(.json). 실제로 만든 파일 경로만 반환한다."""
    out_dir = Path(out_dir)
    (out_dir / "csv").mkdir(parents=True, exist_ok=True)
    tables = build_tables(states, settings)
    made = {}
    xlsx = out_dir / "EIS_results.xlsx"
    with pd.ExcelWriter(xlsx, engine="openpyxl") as w:
        for name, df in tables.items():
            (df if len(df) else pd.DataFrame({"note": ["not calculated"]})).to_excel(w, sheet_name=name[:31], index=False)
    made["xlsx"] = str(xlsx)
    for name, df in tables.items():
        if len(df):
            p = out_dir / "csv" / f"{name}.csv"
            df.to_csv(p, index=False, encoding="utf-8-sig")
            made[name] = str(p)
    md = out_dir / "analysis_summary.md"
    md.write_text(summary_text(states, settings), encoding="utf-8")
    made["summary"] = str(md)
    cfg = out_dir / "analysis_settings.json"
    cfg.write_text(json.dumps({
        "environment": environment(), "settings": settings.to_dict(), "origin_preset": preset,
        "datasets": [{**s.to_dict(), "fits": {k: v.to_dict() for k, v in s.fits.items()},
                      "kk_settings": s.kk.settings if s.kk is not None else None,
                      "drt_settings": s.drt.settings if s.drt is not None else None} for s in states],
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    made["settings"] = str(cfg)
    return made
