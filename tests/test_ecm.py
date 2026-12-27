"""등가회로: (1) 원소 식을 impedance.py 와 대조, (2) 정답을 아는 합성 데이터에서 매개변수 복원."""
import numpy as np
import pytest

from eisstudio.analysis import ecm

F = np.logspace(5, -2, 60)


@pytest.mark.parametrize("string, x", [
    ("R0-p(R1,CPE1)", [0.05, 0.2, 0.5, 0.85]),
    ("L0-R0-p(R1,CPE1)-p(R2,CPE2)-W1", [1e-7, 0.05, 0.1, 0.02, 0.9, 0.2, 2.0, 0.8, 0.01]),
    ("R0-p(CPE1,R1-W1)", [0.05, 0.3, 0.8, 0.2, 0.02]),
    ("R0-p(R1,C1)-Ws1", [0.05, 0.2, 1e-3, 0.3, 5.0]),
    ("R0-p(R1,C1)-Wo1", [0.05, 0.2, 1e-3, 0.3, 5.0]),
])
def test_matches_impedance_py(string, x):
    from impedance.models.circuits import CustomCircuit
    ref = CustomCircuit(string, initial_guess=list(x)).predict(F)
    mine = ecm.Circuit(string).z(F, x)
    assert np.allclose(mine, ref, rtol=1e-10, atol=1e-14)


def test_recovers_known_parameters():
    string = "L0-R0-p(R1,CPE1)-p(R2,CPE2)"
    truth = np.array([5e-7, 0.06, 0.10, 0.5, 0.85, 0.20, 8.0, 0.9])
    f = np.logspace(5.5, -1, 50)
    z = ecm.Circuit(string).z(f, truth)
    r = ecm.fit(string, f, z, n_starts=12)
    got = np.array([p["value"] for p in r.params])
    assert r.converged
    assert np.allclose(got, truth, rtol=1e-4)
    assert r.rmse_complex_Ohm < 1e-8


def test_noise_gives_finite_stderr_and_truth_within_ci():
    string = "R0-p(R1,CPE1)"
    truth = np.array([0.05, 0.2, 0.5, 0.85])
    f = np.logspace(4, -1, 40)
    z = ecm.Circuit(string).z(f, truth)
    rng = np.random.default_rng(1)
    z = z + 0.002 * np.abs(z) * (rng.standard_normal(f.size) + 1j * rng.standard_normal(f.size))
    r = ecm.fit(string, f, z, n_starts=8)
    for p, t in zip(r.params, truth):
        assert np.isfinite(p["stderr"]) and p["stderr"] > 0
        assert abs(p["value"] - t) < 6 * p["stderr"]


def test_bad_strings():
    for s in ["R0-p(R1)", "R0-X1", "R0-p(R1,CPE1", "R0-R0"]:
        with pytest.raises(ecm.CircuitError):
            ecm.Circuit(s)


def test_with_inductor():
    assert ecm.with_inductor("R0-p(R1,CPE1)") == "L0-R0-p(R1,CPE1)"
    assert ecm.with_inductor("L0-R0") == "L0-R0"
