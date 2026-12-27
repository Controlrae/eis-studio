"""Generate the SYNTHETIC demo spectra in this folder. No measured data is involved.

    python examples/make_demo_data.py [output_folder]

Each spectrum is calculated from an equivalent circuit with the parameters in TRUTH, then Gaussian noise
proportional to |Z| is added with a fixed seed. Because the true parameters are known, a fit can be compared with them.
The impedance is written out here independently of eisstudio, so the app is not tested against its own code.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

SEED = 20260101
NOISE = 0.002                    # standard deviation of Re and Im noise, relative to |Z|
CIRCUIT = "L0-R0-p(R1,CPE1)-p(R2,CPE2)-W1"
TRUTH = {                        # arbitrary round numbers, chosen only to give two visible arcs and a tail
    "synthetic_A.txt": dict(L0=1.0e-7, R0=0.050, R1=0.040, Q1=0.30, n1=0.85, R2=0.100, Q2=4.0, n2=0.90, sigma=0.010),
    "synthetic_B.txt": dict(L0=1.0e-7, R0=0.055, R1=0.060, Q1=0.25, n1=0.85, R2=0.180, Q2=3.0, n2=0.90, sigma=0.014),
}
SWEEPS_FILE = "synthetic_two_sweeps.csv"


def impedance(f: np.ndarray, p: dict) -> np.ndarray:
    w = 2 * np.pi * f
    arc = lambda r, q, n: r / (1 + r * q * (1j * w) ** n)
    return (1j * w * p["L0"] + p["R0"] + arc(p["R1"], p["Q1"], p["n1"]) + arc(p["R2"], p["Q2"], p["n2"])
            + p["sigma"] * (1 - 1j) / np.sqrt(w))


def noisy(z: np.ndarray, rng) -> np.ndarray:
    return z + NOISE * np.abs(z) * (rng.standard_normal(z.size) + 1j * rng.standard_normal(z.size))


def write(path: Path, lines: list) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")


def main(out: Path) -> list:
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    made = []
    f = np.logspace(5, -2, 71)
    for name, p in TRUTH.items():
        z = noisy(impedance(f, p), rng)
        note = "SYNTHETIC demo data, not a measurement. " + CIRCUIT + "  " + ", ".join(f"{k}={v:g}" for k, v in p.items())
        write(out / name, [note, "freq/Hz\tRe(Z)/Ohm\t-Im(Z)/Ohm"]
              + [f"{a:.7E}\t{b.real:.7E}\t{-b.imag:.7E}" for a, b in zip(f, z)])
        made.append(out / name)
    # Second layout: comma separated, columns in another order, mOhm, +Im(Z) convention, two sweeps, one missing value
    f = np.logspace(4, -1, 26)
    lines = ["SYNTHETIC demo data - not a measurement - two sweeps - one missing value", "Im(Z)/mOhm,freq/Hz,Re(Z)/mOhm"]
    for sweep, name in enumerate(TRUTH):
        z = noisy(impedance(f, TRUTH[name]), rng) * 1e3
        for i, (a, b) in enumerate(zip(f, z)):
            re_ = "n/a" if sweep == 1 and i == 10 else f"{b.real:.5f}"
            lines.append(f"{b.imag:.5f},{a:.6g},{re_}")
    write(out / SWEEPS_FILE, lines)
    made.append(out / SWEEPS_FILE)
    return made


if __name__ == "__main__":
    for path in main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent):
        print(path.name, path.stat().st_size, "bytes")
