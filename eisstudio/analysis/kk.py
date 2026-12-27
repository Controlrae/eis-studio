"""Kramers–Kronig 일관성 검사 (Lin-KK).

구현: impedance.py 의 impedance.validation.linKK (Schönleber et al., Electrochim. Acta 131 (2014) 20–27 방법 —
impedance.py 문서에 적힌 출처). 모델은 R_ohm + M 개의 RC 요소(시간상수 고정, 로그 등간격) + 직렬 L (+ 선택: 직렬 C).
잔차 정의 (impedance.py 그대로): Δ = (Z_측정 − Z_LinKK)/|Z_측정|  의 실수부·허수부.

주의: 이 검사를 통과해도 선형성·정상성·인과성이 모두 실험적으로 증명되는 것은 아니다.
스펙트럼 1개로 볼 수 있는 것은 'KK 를 만족하는 모델로 얼마나 재현되는가' 뿐이다.
"""
from __future__ import annotations

import contextlib
import io
from dataclasses import dataclass, field

import numpy as np


@dataclass
class KKResult:
    method: str
    settings: dict
    f: list
    M: int
    mu: float
    z_fit_re: list
    z_fit_im: list
    res_real_pct: list
    res_imag_pct: list
    rms_real_pct: float
    rms_imag_pct: float
    max_real_pct: float
    max_imag_pct: float
    worst: list = field(default_factory=list)       # (f, |Δ| %) 상위 5점
    notes: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def run_linkk(f: np.ndarray, z: np.ndarray, c: float | None = 0.85, max_M: int = 50, fit_type: str = "complex",
              add_cap: bool = True) -> KKResult:
    import impedance
    from impedance.validation import linKK
    f, z = np.asarray(f, float), np.asarray(z, complex)
    # impedance.py 1.7.1 은 내부에서 숫자를 문자열로 바꿔 eval 하는데, numpy 2 의 스칼라 표기("np.float64(…)") 에서
    # 오류가 난다. 알고리즘은 건드리지 않고 numpy 의 표기만 예전 방식(legacy="1.25")으로 잠시 바꿔 호출한다.
    with contextlib.redirect_stdout(io.StringIO()), np.printoptions(legacy="1.25"):
        M, mu, z_fit, rr, ri = linKK(f, z, c=c, max_M=max_M, fit_type=fit_type, add_cap=add_cap)
    rr, ri = np.asarray(rr) * 100, np.asarray(ri) * 100
    mag = np.hypot(rr, ri)
    top = np.argsort(-mag)[:5]
    notes = []
    n = f.size
    decades = float(np.log10(f.max() / f.min()))
    if c is None:
        notes.append(f"RC 요소 수를 직접 지정했습니다 (M = {M}). μ 기준에 의한 과적합/과소적합 판정은 하지 않았습니다.")
    elif M >= max_M:
        notes.append(f"RC 요소 수가 상한(max_M = {max_M})에 닿았습니다 — μ 기준(c = {c})을 만족하지 못한 채 끝났습니다.")
    if M < decades:
        notes.append(f"RC 요소가 {M}개로, 주파수 폭 {decades:.1f} decade 에 비해 적습니다 (decade 당 1개 미만). 이 경우 모델이 "
                     "스펙트럼을 따라가지 못해 잔차가 커지므로, 큰 잔차를 데이터 품질 문제로 해석할 수 없습니다. "
                     "'M 자동 결정' 을 끄고 M 을 직접 지정하거나 c 를 낮춰 비교하세요.")
    for name, r in (("실수부", rr), ("허수부", ri)):
        # 잔차가 한쪽 부호로 길게 이어지면(계통적 편차) 표시
        s = np.sign(r)
        run = longest = 1
        for i in range(1, n):
            run = run + 1 if s[i] == s[i - 1] else 1
            longest = max(longest, run)
        if longest >= max(8, n // 4):
            notes.append(f"{name} 잔차가 같은 부호로 {longest}점 연속 — 무작위 잡음보다 계통적 편차에 가깝습니다.")
    return KKResult(
        method=f"Lin-KK (impedance.py {impedance.__version__}, impedance.validation.linKK)",
        settings={"c": c, "max_M": max_M, "fit_type": fit_type, "add_cap": add_cap,
                  "f_min_Hz": float(f.min()), "f_max_Hz": float(f.max()), "n_points": int(n)},
        f=f.tolist(), M=int(M), mu=float(mu), z_fit_re=z_fit.real.tolist(), z_fit_im=z_fit.imag.tolist(),
        res_real_pct=rr.tolist(), res_imag_pct=ri.tolist(),
        rms_real_pct=float(np.sqrt(np.mean(rr ** 2))), rms_imag_pct=float(np.sqrt(np.mean(ri ** 2))),
        max_real_pct=float(np.abs(rr).max()), max_imag_pct=float(np.abs(ri).max()),
        worst=[(float(f[i]), float(mag[i])) for i in top], notes=notes)
