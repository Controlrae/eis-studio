"""등가회로 정의 + 복소 비선형 최소제곱(CNLS) 피팅.

회로 문자열 문법 (impedance.py 와 같은 표기):
    직렬은 '-', 병렬은 'p(a,b,...)'.  예) L0-R0-p(R1,CPE1)-p(R2,CPE2)-W1
원소 (ω = 2πf):
    R    Z = R                                   [R: Ω]
    C    Z = 1/(jωC)                             [C: F]
    L    Z = jωL                                 [L: H]
    CPE  Z = 1/[Q (jω)^n]                        [Q: Ω⁻¹·sⁿ, n: 무차원 0–1]   ※ Q 는 정전용량이 아니다
    W    Z = σ (1 − j)/√ω                        [σ: Ω·s^-1/2]  반무한 확산 Warburg
    Ws   Z = Rw·tanh(√(jωτ))/√(jωτ)              [Rw: Ω, τ: s]   유한 길이, 투과(단락) 경계
    Wo   Z = Rw·coth(√(jωτ))/√(jωτ)              [Rw: Ω, τ: s]   유한 길이, 반사(개방) 경계
이 식들은 tests/test_ecm.py 에서 impedance.py(1.7.1) 의 같은 원소와 수치 비교로 대조한다.

피팅: Re(Z), Im(Z) 를 동시에 맞춘다 (Nyquist 궤적만 맞추지 않는다).
    목적함수  S = Σ_k w_k² [ (Re Z_k − Re Ẑ_k)² + (Im Z_k − Im Ẑ_k)² ]
    가중      'modulus': w_k = 1/|Z_k| ,  'unit': w_k = 1
표준오차: 최적점에서의 Jacobian J 로 cov = s²(JᵀJ)⁻¹, s² = S/(2N − p) (선형 근사). 측정 불확도가
주어지지 않았으므로 '가중 잔차가 같은 분산의 독립 정규오차' 라는 가정 위의 값이다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares

ELEMENTS = {
    # 종류: [(매개변수 접미사, 단위, 로그 스케일 여부, 하한, 상한)]
    "R": [("", "Ohm", True, 1e-7, 1e7)],
    "C": [("", "F", True, 1e-12, 1e4)],
    "L": [("", "H", True, 1e-12, 1e-2)],
    "CPE": [("_Q", "Ohm^-1·s^n", True, 1e-10, 1e5), ("_n", "-", False, 0.3, 1.0)],
    "W": [("_sigma", "Ohm·s^-0.5", True, 1e-7, 1e6)],
    "Ws": [("_R", "Ohm", True, 1e-7, 1e7), ("_tau", "s", True, 1e-7, 1e6)],
    "Wo": [("_R", "Ohm", True, 1e-7, 1e7), ("_tau", "s", True, 1e-7, 1e6)],
}
_TOKEN = re.compile(r"^(CPE|Ws|Wo|R|C|L|W)(\w*)$")

PRESETS = [
    # (이름, 회로 문자열, 설명)
    ("A: Rs + (R‖CPE)", "R0-p(R1,CPE1)", "호(arc) 1개"),
    ("B: Rs + (R‖CPE) + (R‖CPE)", "R0-p(R1,CPE1)-p(R2,CPE2)", "호 2개"),
    ("C: Rs + (R‖CPE) + (R‖CPE) + W", "R0-p(R1,CPE1)-p(R2,CPE2)-W1", "호 2개 + 반무한 Warburg"),
    ("D: Rs + [CPE ‖ (R + W)]", "R0-p(CPE1,R1-W1)", "Randles 형 (CPE)"),
    ("E: Rs + (R‖CPE)×3 + W", "R0-p(R1,CPE1)-p(R2,CPE2)-p(R3,CPE3)-W1", "호 3개 + 반무한 Warburg"),
    ("F: Rs + (R‖CPE) + CPE", "R0-p(R1,CPE1)-CPE2", "호 1개 + 직렬 CPE (저주파 꼬리)"),
    ("G: Rs + (R‖CPE) + (R‖CPE) + CPE", "R0-p(R1,CPE1)-p(R2,CPE2)-CPE3", "호 2개 + 직렬 CPE (저주파 꼬리)"),
]


class CircuitError(ValueError):
    pass


def _split_top(s: str, sep: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:
                raise CircuitError("괄호가 맞지 않습니다.")
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if depth != 0:
        raise CircuitError("괄호가 맞지 않습니다.")
    parts.append(cur)
    return parts


def _parse(s: str):
    s = s.strip()
    if not s:
        raise CircuitError("빈 원소가 있습니다.")
    ser = _split_top(s, "-")
    if len(ser) > 1:
        return ("s", [_parse(x) for x in ser])
    if s.startswith("p(") and s.endswith(")"):
        par = _split_top(s[2:-1], ",")
        if len(par) < 2:
            raise CircuitError("p( ) 안에는 가지가 2개 이상 필요합니다.")
        return ("p", [_parse(x) for x in par])
    m = _TOKEN.match(s)
    if not m:
        raise CircuitError(f"알 수 없는 원소: '{s}'  (사용 가능: R, C, L, CPE, W, Ws, Wo)")
    return ("e", m.group(1), s)


@dataclass
class Param:
    name: str
    unit: str
    log: bool
    lower: float
    upper: float


class Circuit:
    def __init__(self, string: str):
        self.string = string.replace(" ", "")
        self.tree = _parse(self.string)
        self.params: list[Param] = []
        self._index: dict = {}
        self._collect(self.tree)
        names = [p.name for p in self.params]
        if len(set(names)) != len(names):
            raise CircuitError("같은 이름의 원소가 두 번 쓰였습니다. 번호를 다르게 붙이세요 (예: R1, R2).")

    def _collect(self, node):
        if node[0] == "e":
            _, kind, label = node
            if label in self._index:
                raise CircuitError(f"원소 이름 중복: {label}")
            self._index[label] = len(self.params)
            for suf, unit, log, lo, hi in ELEMENTS[kind]:
                self.params.append(Param(label + suf, unit, log, lo, hi))
        else:
            for ch in node[1]:
                self._collect(ch)

    @property
    def n_params(self) -> int:
        return len(self.params)

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.params]

    def z(self, f: np.ndarray, x) -> np.ndarray:
        w = 2 * np.pi * np.asarray(f, float)
        return self._eval(self.tree, w, np.asarray(x, float))

    def _eval(self, node, w, x):
        if node[0] == "s":
            return sum(self._eval(ch, w, x) for ch in node[1])
        if node[0] == "p":
            return 1.0 / sum(1.0 / self._eval(ch, w, x) for ch in node[1])
        _, kind, label = node
        i = self._index[label]
        if kind == "R":
            return x[i] + 0j * w
        if kind == "C":
            return 1.0 / (1j * w * x[i])
        if kind == "L":
            return 1j * w * x[i]
        if kind == "CPE":
            return 1.0 / (x[i] * (1j * w) ** x[i + 1])
        if kind == "W":
            return x[i] * (1 - 1j) / np.sqrt(w)
        s = np.sqrt(1j * w * x[i + 1])
        with np.errstate(over="ignore", invalid="ignore"):
            th = np.where(s.real > 20, 1.0, np.tanh(np.where(s.real > 20, 0, s)))    # 큰 인자에서 tanh → 1 (overflow 방지)
        if kind == "Ws":
            return x[i] * th / s
        return x[i] / (s * th)                  # Wo

    def topology_text(self) -> str:
        def walk(node):
            if node[0] == "e":
                return node[2]
            inner = [walk(ch) for ch in node[1]]
            return (" + ".join(inner)) if node[0] == "s" else "(" + " ‖ ".join(inner) + ")"
        return walk(self.tree)

    def elements(self) -> list[tuple[str, str]]:
        out = []

        def walk(node):
            if node[0] == "e":
                out.append((node[2], node[1]))
            else:
                for ch in node[1]:
                    walk(ch)
        walk(self.tree)
        return out


EQUATIONS = {
    "R": "Z = R", "C": "Z = 1/(jωC)", "L": "Z = jωL", "CPE": "Z = 1/[Q(jω)^n]",
    "W": "Z = σ(1−j)/√ω  (반무한 확산)", "Ws": "Z = Rw·tanh(√(jωτ))/√(jωτ)  (유한, 투과 경계)",
    "Wo": "Z = Rw·coth(√(jωτ))/√(jωτ)  (유한, 반사 경계)",
}


def weights(z: np.ndarray, kind: str) -> np.ndarray:
    if kind == "unit":
        return np.ones(z.size)
    if kind == "modulus":
        return 1.0 / np.abs(z)
    raise ValueError(kind)


def initial_guess(c: Circuit, f: np.ndarray, z: np.ndarray) -> np.ndarray:
    """데이터에서 유도한 출발값 (경험적). 다중 초기값 탐색의 첫 번째 시작점일 뿐이다."""
    re, im = z.real, z.imag
    w = 2 * np.pi * f
    span = max(re.max() - re.min(), 1e-6)
    els = c.elements()
    n_arc = max(1, sum(1 for _, k in els if k == "CPE" or k == "C"))
    cap = f[im <= 0] if (im <= 0).any() else f
    fcs = np.logspace(np.log10(cap.max()) - 0.5, np.log10(cap.min()) + 0.5, n_arc + 2)[1:-1]
    x = np.zeros(c.n_params)
    arc = 0
    n_r_inner = max(1, sum(1 for lab, k in els if k == "R") - 1)
    first_r = True
    for lab, kind in els:
        i = c._index[lab]
        if kind == "R":
            if first_r:
                x[i], first_r = max(re.min(), 1e-6), False
            else:
                x[i] = span / n_r_inner
        elif kind == "L":
            hi = np.argmax(f)
            x[i] = im[hi] / w[hi] if im[hi] > 0 else 1e-8
        elif kind == "CPE":
            r = span / n_arc
            x[i + 1] = 0.8
            x[i] = 1.0 / (r * (2 * np.pi * fcs[min(arc, len(fcs) - 1)]) ** 0.8)
            arc += 1
        elif kind == "C":
            x[i] = 1.0 / (span / n_arc * 2 * np.pi * fcs[min(arc, len(fcs) - 1)])
            arc += 1
        elif kind == "W":
            lo = np.argmin(f)
            x[i] = max(abs(im[lo]) * np.sqrt(w[lo]), 1e-6)
        else:
            x[i], x[i + 1] = span / 2, 1.0 / (2 * np.pi * f.min() * 10)
    lo_b, hi_b = bounds_arrays(c)
    return np.clip(x, lo_b * 1.001, hi_b * 0.999)


def bounds_arrays(c: Circuit) -> tuple[np.ndarray, np.ndarray]:
    return np.array([p.lower for p in c.params]), np.array([p.upper for p in c.params])


def _to_internal(c: Circuit, x):
    return np.array([np.log10(v) if p.log else v for p, v in zip(c.params, x)])


def _from_internal(c: Circuit, u):
    return np.array([10.0 ** v if p.log else v for p, v in zip(c.params, u)])


@dataclass
class FitResult:
    circuit: str
    topology: str
    weighting: str
    params: list            # dict: name, value, unit, initial, lower, upper, stderr, rel_stderr_pct, ci95_low, ci95_high, flags
    n_points: int
    n_params: int
    converged: bool
    message: str
    ssr_weighted: float
    reduced_chi2_weighted: float
    rmse_real_Ohm: float
    rmse_imag_Ohm: float
    rmse_complex_Ohm: float
    max_abs_resid_Ohm: float
    rel_rmse_pct: float
    aic: float
    aicc: float
    bic: float
    n_starts: int
    n_starts_near_best: int
    start_costs: list
    corr_names: list
    corr: list
    high_corr: list
    flags: list
    f: list = field(default_factory=list)
    x: list = field(default_factory=list)
    f_range: tuple = (0.0, 0.0)

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def fit(circuit_string: str, f: np.ndarray, z: np.ndarray, weighting: str = "modulus", n_starts: int = 24,
        seed: int = 0, cancel=None) -> FitResult:
    c = Circuit(circuit_string)
    f, z = np.asarray(f, float), np.asarray(z, complex)
    n, p = f.size, c.n_params
    if 2 * n <= p:
        raise CircuitError(f"데이터 점({n})에 비해 매개변수({p})가 너무 많습니다.")
    wt = weights(z, weighting)
    lo, hi = bounds_arrays(c)
    ulo, uhi = _to_internal(c, lo), _to_internal(c, hi)

    def resid_u(u):
        d = c.z(f, _from_internal(c, u)) - z
        return np.concatenate([wt * d.real, wt * d.imag])

    x0 = initial_guess(c, f, z)
    rng = np.random.default_rng(seed)
    starts = [_to_internal(c, x0)]
    # 무작위 시작점: 출발값 주변(±1.5 decade, n 은 0.5–1) — 경계 안으로 제한
    for _ in range(max(0, n_starts - 1)):
        u = starts[0].copy()
        for i, prm in enumerate(c.params):
            u[i] = u[i] + rng.uniform(-1.5, 1.5) if prm.log else rng.uniform(0.5, 1.0)
        starts.append(np.clip(u, ulo + 1e-9, uhi - 1e-9))
    best, costs = None, []
    for u0 in starts:
        if cancel is not None and cancel():
            break
        try:
            r = least_squares(resid_u, u0, bounds=(ulo, uhi), method="trf", x_scale="jac", max_nfev=400 * p)
        except Exception:
            costs.append(float("nan"))
            continue
        costs.append(float(2 * r.cost))
        if best is None or r.cost < best.cost:
            best = r
    if best is None:
        raise RuntimeError("피팅이 한 번도 끝나지 않았습니다.")
    x = _from_internal(c, best.x)
    ssr = float(2 * best.cost)
    finite_costs = np.array([v for v in costs if np.isfinite(v)])
    near = int((finite_costs <= ssr * 1.01 + 1e-300).sum())

    # 자연 매개변수 공간에서의 Jacobian (중심 차분)
    def resid_x(xv):
        d = c.z(f, xv) - z
        return np.concatenate([wt * d.real, wt * d.imag])

    J = np.empty((2 * n, p))
    for i in range(p):
        h = abs(x[i]) * 1e-6 or 1e-12
        xp, xm = x.copy(), x.copy()
        xp[i] += h
        xm[i] -= h
        J[:, i] = (resid_x(xp) - resid_x(xm)) / (2 * h)
    dof = 2 * n - p
    s2 = ssr / dof
    flags, stderr, corr = [], np.full(p, np.nan), np.full((p, p), np.nan)
    try:
        # 열 스케일링 후 역행렬 (조건수 개선). 특이하면 표준오차를 '추정 불가' 로 둔다.
        scale = np.linalg.norm(J, axis=0)
        if np.any(scale == 0):
            raise np.linalg.LinAlgError
        Js = J / scale
        if np.linalg.cond(Js) > 1e12:
            raise np.linalg.LinAlgError
        cov = s2 * np.linalg.inv(Js.T @ Js) / np.outer(scale, scale)
        stderr = np.sqrt(np.diag(cov))
        corr = cov / np.outer(stderr, stderr)
    except np.linalg.LinAlgError:
        flags.append("Jacobian 이 특이(또는 조건수 > 1e12) → 표준오차·상관계수 추정 불가. 매개변수가 식별되지 않을 수 있습니다.")
    from scipy.stats import t as student_t
    tval = float(student_t.ppf(0.975, dof))
    params = []
    for i, prm in enumerate(c.params):
        fl = []
        if prm.log:
            at_lo, at_hi = x[i] <= prm.lower * 1.01, x[i] >= prm.upper / 1.01
        else:
            at_lo, at_hi = x[i] <= prm.lower + 1e-3, x[i] >= prm.upper - 1e-3
        if at_lo:
            fl.append("하한에 닿음")
        if at_hi:
            fl.append("상한에 닿음" if not prm.name.endswith("_n") else "n = 1 (상한: 이상적 커패시터)")
        rel = float(stderr[i] / abs(x[i]) * 100) if np.isfinite(stderr[i]) and x[i] != 0 else float("nan")
        if np.isfinite(rel) and rel > 100:
            fl.append("상대 표준오차 > 100 % (식별 불량)")
        params.append({"name": prm.name, "value": float(x[i]), "unit": prm.unit, "initial": float(x0[i]),
                       "lower": prm.lower, "upper": prm.upper,
                       "stderr": float(stderr[i]), "rel_stderr_pct": rel,
                       "ci95_low": float(x[i] - tval * stderr[i]), "ci95_high": float(x[i] + tval * stderr[i]),
                       "flags": "; ".join(fl)})
        if fl:
            flags.append(f"{prm.name}: {', '.join(fl)}")
    high = []
    if np.isfinite(corr).all():
        for i in range(p):
            for j in range(i + 1, p):
                if abs(corr[i, j]) > 0.95:
                    high.append(f"{c.params[i].name}–{c.params[j].name}: {corr[i, j]:+.3f}")
    if high:
        flags.append("강한 매개변수 상관(|r| > 0.95): " + ", ".join(high))
    if near < max(2, len(finite_costs) // 5) and len(starts) > 1:
        flags.append(f"다중 초기값 {len(finite_costs)}회 중 최적값(1 % 이내)에 도달한 횟수 {near}회 — 국소 최솟값에 민감할 수 있습니다.")
    d = c.z(f, x) - z
    N2 = 2 * n
    k = p + 1          # 잔차 분산까지 추정 매개변수로 센다
    aic = N2 * np.log(ssr / N2) + 2 * k
    aicc = aic + (2 * k * (k + 1)) / (N2 - k - 1) if N2 - k - 1 > 0 else float("nan")
    bic = N2 * np.log(ssr / N2) + k * np.log(N2)
    return FitResult(
        circuit=c.string, topology=c.topology_text(), weighting=weighting, params=params, n_points=n, n_params=p,
        converged=bool(best.success), message=str(best.message), ssr_weighted=ssr, reduced_chi2_weighted=float(s2),
        rmse_real_Ohm=float(np.sqrt(np.mean(d.real ** 2))), rmse_imag_Ohm=float(np.sqrt(np.mean(d.imag ** 2))),
        rmse_complex_Ohm=float(np.sqrt(np.mean(np.abs(d) ** 2))), max_abs_resid_Ohm=float(np.abs(d).max()),
        rel_rmse_pct=float(np.sqrt(np.mean((np.abs(d) / np.abs(z)) ** 2)) * 100),
        aic=float(aic), aicc=float(aicc), bic=float(bic), n_starts=len(starts), n_starts_near_best=near,
        start_costs=costs, corr_names=c.names, corr=np.round(corr, 4).tolist(), high_corr=high, flags=flags,
        f=f.tolist(), x=x.tolist(), f_range=(float(f.min()), float(f.max())))


def predict(circuit_string: str, x, f) -> np.ndarray:
    return Circuit(circuit_string).z(np.asarray(f, float), np.asarray(x, float))


def dense_frequencies(f_min: float, f_max: float, per_decade: int = 40) -> np.ndarray:
    n = max(50, int(np.ceil(np.log10(f_max / f_min) * per_decade)) + 1)
    return np.logspace(np.log10(f_max), np.log10(f_min), n)


def with_inductor(circuit_string: str) -> str:
    return circuit_string if re.search(r"(^|[-,(])L\w*", circuit_string) else "L0-" + circuit_string
