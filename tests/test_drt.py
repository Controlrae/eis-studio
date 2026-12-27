"""DRT: 정답을 아는 합성 스펙트럼으로 pyDRTtools 호출 결과를 확인한다.

RC 요소 Z = R/(1 + jωτ0) 의 DRT 는 τ0 에 놓인 면적 R 의 봉우리다 (정규화 때문에 폭은 생기지만 위치·면적은 보존돼야 한다).
ZARC(R‖CPE) 의 해석해:  γ(ln τ) = (R/2π)·sin((1−n)π) / [cosh(n·ln(τ/τ0)) − cos((1−n)π)]   (일반 지식; 문헌 식)
"""
import numpy as np
import pytest

from eisstudio.analysis import drt
from eisstudio.projects.store import Settings

F = np.logspace(5, -2, 71)
W = 2 * np.pi * F


def cfg(**kw):
    c = Settings().to_dict()
    c.update(drt_sensitivity=False, **kw)
    return c


def test_two_rc_positions_and_areas():
    R0, (R1, t1), (R2, t2) = 0.05, (0.10, 1e-3), (0.20, 1e-1)
    z = R0 + R1 / (1 + 1j * W * t1) + R2 / (1 + 1j * W * t2)
    r = drt.run_drt(F, z, cfg(drt_induct=0))
    assert len(r.peaks) == 2
    p1, p2 = sorted(r.peaks, key=lambda p: p["tau_peak_s"])
    assert abs(np.log10(p1["tau_peak_s"] / t1)) < 0.1 and abs(np.log10(p2["tau_peak_s"] / t2)) < 0.1
    assert p1["area_Ohm"] == pytest.approx(R1, rel=0.05) and p2["area_Ohm"] == pytest.approx(R2, rel=0.05)
    assert r.R_inf == pytest.approx(R0, abs=0.005)
    assert r.r_pol_total == pytest.approx(R1 + R2, rel=0.03)
    assert max(np.abs(r.res_real_pct)) < 3 and max(np.abs(r.res_imag_pct)) < 3


def test_zarc_matches_analytic_shape():
    R0, R, t0, n = 0.05, 0.3, 1e-2, 0.8
    z = R0 + R / (1 + (1j * W * t0) ** n)
    r = drt.run_drt(F, z, cfg(drt_induct=0))
    tau, g = np.array(r.tau), np.array(r.gamma)
    exact = R / (2 * np.pi) * np.sin((1 - n) * np.pi) / (np.cosh(n * np.log(tau / t0)) - np.cos((1 - n) * np.pi))
    assert len(r.peaks) == 1
    assert abs(np.log10(r.peaks[0]["tau_peak_s"] / t0)) < 0.1
    assert r.r_pol_total == pytest.approx(R, rel=0.03)
    assert np.max(np.abs(g - exact)) < 0.15 * exact.max()


def test_inductance_is_recovered_when_included():
    R0, R, t0, L = 0.05, 0.2, 1e-2, 2e-7
    z = R0 + 1j * W * L + R / (1 + 1j * W * t0)
    r = drt.run_drt(F, z, cfg(drt_induct=1))
    assert r.L == pytest.approx(L, rel=0.05)
    assert r.r_pol_total == pytest.approx(R, rel=0.05)


def test_sensitivity_marks_stability():
    z = 0.05 + 0.2 / (1 + 1j * W * 1e-2)
    c = cfg(drt_induct=0)
    c["drt_sensitivity"] = True
    r = drt.run_drt(F, z, c)
    assert len(r.sensitivity) == 2
    assert r.peaks[0]["stability"] == "안정"
