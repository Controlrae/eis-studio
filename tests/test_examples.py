"""examples/ 의 합성 데이터: 다시 만들어도 같은 값이 나오고, 앱이 읽을 수 있고, 정답 회로를 복원하는지."""
import importlib.util
from pathlib import Path

import numpy as np
import pytest

from eisstudio import parsers
from eisstudio.analysis import ecm
from eisstudio.analysis.validate import Selection, analysis_arrays, validate

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
_spec = importlib.util.spec_from_file_location("make_demo_data", EXAMPLES / "make_demo_data.py")
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)


def test_committed_files_match_the_generator(tmp_path):
    for p in demo.main(tmp_path):
        for new, old in zip(parsers.load(p), parsers.load(EXAMPLES / p.name), strict=True):
            assert np.allclose(new.f, old.f, rtol=1e-6)
            assert np.allclose(new.z, old.z, rtol=1e-6, atol=1e-9, equal_nan=True)


def test_two_sweep_file_has_two_sweeps_and_one_missing_value():
    a, b = parsers.load(EXAMPLES / demo.SWEEPS_FILE)
    assert (a.n, b.n) == (26, 26) and a.imag_convention == "Im(Z)"
    assert np.isfinite(a.z_re).all() and np.isnan(b.z_re).sum() == 1        # 0 으로 채우지 않는다
    assert any(level == "error" and "누락" in msg for level, msg in validate(b, Selection())["items"])


@pytest.mark.parametrize("name", list(demo.TRUTH))
def test_fit_recovers_the_true_parameters(name):
    (sp,) = parsers.load(EXAMPLES / name)
    f, z, _ = analysis_arrays(sp, Selection())
    r = ecm.fit(demo.CIRCUIT, f, z, n_starts=12)
    got = {p["name"]: p["value"] for p in r.params}
    if got["R1"] * got["CPE1_Q"] > got["R2"] * got["CPE2_Q"]:       # 두 호의 이름은 서로 바뀌어도 같은 회로다 → 빠른 호를 1번으로
        for s in ("R{}", "CPE{}_Q", "CPE{}_n"):
            got[s.format(1)], got[s.format(2)] = got[s.format(2)], got[s.format(1)]
    t = demo.TRUTH[name]
    want = {"L0": t["L0"], "R0": t["R0"], "R1": t["R1"], "CPE1_Q": t["Q1"], "CPE1_n": t["n1"], "R2": t["R2"], "CPE2_Q": t["Q2"],
            "CPE2_n": t["n2"], "W1_sigma": t["sigma"]}
    for k, v in want.items():
        assert got[k] == pytest.approx(v, rel=0.05), k
