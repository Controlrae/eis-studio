# EIS Studio

A Windows desktop app that takes an electrochemical impedance spectrum from a text file through a data-quality check, equivalent-circuit fitting and DRT analysis to tables and OriginLab graphs.

[한국어 README](README.ko.md) · [User manual](docs/USER_MANUAL.md) · [사용 설명서](docs/USER_MANUAL.ko.md)

![Equivalent-circuit tab: candidate comparison, parameters with standard errors, and the Nyquist preview](docs/images/03_equivalent_circuit.png)

*All screenshots show synthetic demo data from [`examples/`](examples). The user interface is in Korean; the manual is available in English and Korean.*

## The problem

Analysing an impedance spectrum takes several steps: check the data, fit candidate circuits, calculate the distribution of relaxation times (DRT), and draw the figures. Each step involves choices that change the result, such as the sign convention, excluded points, weighting, starting values and the regularisation strength. When the steps are spread over scripts and separate programs, those choices are easy to lose.

EIS Studio puts the steps in one window, shows the settings next to the results, and writes the settings into the exported files. It reports numbers and warnings. It does not remove points by itself, does not choose the circuit, and does not assign peaks to reactions.

## Features

- **Import**: text files with frequency, Re(Z) and Im(Z) columns. Columns are found by header name, not position. Units (Hz/kHz/MHz, mOhm/Ohm/kOhm), the `-Im(Z)` or `Im(Z)` convention, UTF-8/UTF-16/CP949 encodings and several sweeps in one file are handled.
- **Validation report**: missing values, repeated frequencies, inductive region, low-frequency tail and outlier candidates.
- **Lin-KK check** through impedance.py, with automatic or manual number of RC elements.
- **Equivalent circuits**: complex non-linear least squares for any series/parallel combination of R, C, L, CPE, W, Ws and Wo, written as text (`L0-R0-p(R1,CPE1)-W1`). Several candidates are compared by weighted SSR, RMSE, AICc and BIC, with standard errors, 95 % intervals, parameter correlations and bound warnings.
- **DRT** through pyDRTtools (Tikhonov regularisation with radial basis functions), with five automatic criteria for λ or manual input, a peak table, and a recalculation at λ/10 and 10λ.
- **Export**: XLSX with 10 sheets, CSV files, a Markdown summary, a JSON file with all settings and library versions, and an Origin project (`.opju`) with 8 graph types.

| Raw table: the missing value stays empty and is excluded with a reason | Lin-KK residuals |
|---|---|
| ![Raw data table with one excluded row](docs/images/01_raw_table.png) | ![Lin-KK residual plot](docs/images/02_lin_kk.png) |
| **DRT with peak table and warnings** | **Graph preview and Origin format** |
| ![DRT tab](docs/images/04_drt.png) | ![Export tab](docs/images/05_graphs_export.png) |

## Quick start

Requirements: Windows and Python 3.11 or later. Origin is needed only for `.opju` export; the manual states Origin 2020.

1. Download or clone the repository and double-click `run.bat`. The first run creates `.venv` and installs `requirements.txt`.
2. Drag `examples/synthetic_A.txt` and `examples/synthetic_B.txt` into the window.
3. Click **▶ 전체 분석 실행** (Run full analysis) and go through tabs ① to ⑤.

The demo files are calculated from a known circuit with 0.2 % Gaussian noise ([`make_demo_data.py`](examples/make_demo_data.py)), so the fit can be compared with the true values. For `synthetic_A.txt` with the default settings:

| Parameter | True | Fitted ± standard error |
|---|---|---|
| R0 (Ω) | 0.050 | 0.05001 ± 0.00002 |
| R, fast arc (Ω) | 0.040 | 0.0398 ± 0.0002 |
| R, slow arc (Ω) | 0.100 | 0.1002 ± 0.0003 |
| σ, Warburg (Ω·s^-0.5) | 0.0100 | 0.01002 ± 0.00006 |

This shows that the fitting works on data that follow the model. It says nothing about real cells, where the right circuit is unknown.

## How it works

```mermaid
flowchart LR
    F[Text file] --> P[parsers]
    P --> V["validate<br/>inclusion mask"]
    V --> K["Lin-KK<br/>impedance.py"]
    V --> E["Circuit fit<br/>SciPy least_squares"]
    V --> D["DRT<br/>pyDRTtools"]
    K --> S[GraphSpec]
    E --> S
    D --> S
    S --> M["Preview<br/>Matplotlib"]
    S --> O["Origin worker<br/>separate process"]
    K --> T["XLSX, CSV, summary, settings"]
    E --> T
    D --> T
```

| Folder | Content |
|---|---|
| `eisstudio/parsers` | file reading; new formats register as plug-in classes |
| `eisstudio/analysis` | validation, Lin-KK, circuit fitting, DRT, table export |
| `eisstudio/origin` | graph specification, Origin worker process and its supervisor |
| `eisstudio/projects` | project file (`.eisproj`) and settings |
| `eisstudio/ui` | PySide6 window and background threads |

## Design decisions

- **Raw values are never changed.** Exclusions are a mask with a reason per row, and excluded rows stay in the exported raw table. Unreadable cells become NaN, not zero.
- **No guessing of the sign.** If the header does not say whether a column is `Im(Z)` or `-Im(Z)`, the file is rejected with an explanation.
- **Results do not silently go stale.** Changing a setting marks earlier results as outdated. Changing the analysis range deletes them. Project files store inputs and a SHA-256 of each source file, not results.
- **A circuit is "candidate" until the user confirms it.** The app sorts by AICc but labels plots and tables as candidate fits until then.
- **Repeatable fits.** 24 starting points by default with a fixed random seed, and a warning when few of them reach the best solution.
- **Library problems are handled in the open.** With pyDRTtools 0.2, the built-in λ search returned its starting value for GCV, mGCV and rGCV on the demo data. The app keeps the library's criterion functions and does the minimum search itself. The two modes that fail with errors (k-fold and real-part-only) are not offered. The reasons are written in [`drt.py`](eisstudio/analysis/drt.py).
- **One graph specification for two renderers.** The preview and Origin draw from the same `GraphSpec`, so data, ranges and labels come from one place.
- **Origin runs in a separate process.** The worker starts its own Origin instance over COM. The app can cancel it or stop it after a time limit without freezing the window. After saving, the worker re-opens the project and compares the number of plots per graph with the specification.

## Testing

```
set QT_QPA_PLATFORM=offscreen
python -m pytest -q
```

Last local run: 29 passed, 0 failed, 0 skipped (Python 3.13.5, Windows 11). All test data are synthetic. The tests include:

- circuit elements against impedance.py for five circuits (relative tolerance 1e-10);
- recovery of known circuit parameters, with and without noise;
- DRT peak positions and areas for two RC elements, and the DRT shape of a ZARC element against its analytic solution;
- parser rules for signs, units, missing values and sweeps;
- the whole path from file to exported tables, and the main window.

Origin export has no automated test because it needs an installed copy of Origin. A GitHub Actions workflow is included in `.github/workflows/tests.yml`; it has not been run yet at the time of writing.

`python tools/make_screenshots.py` regenerates the images above by driving the real window.

## Limitations

- Windows only, and the interface is Korean only.
- Text files only. BioLogic `.mpr` binaries have to be exported as text first.
- The RC-DRT model cannot represent a diffusion tail. In `synthetic_A.txt`, which has two arcs and a Warburg tail, the peak table lists five peaks, and two of the extra ones are labelled "stable". That label means only that a peak survives a tenfold change of λ.
- Standard errors are a linear approximation from the residuals.
- No area normalisation, no effective capacitance and no uncertainty for sums such as R1 + R2.
- Origin behaviour is documented in the code for Origin 2020 (9.7). Other versions have not been checked.
- Many explanations in the manual are marked "general knowledge": they have not been checked against the literature.

## How it was built

The author, a battery researcher, set the requirements and directed the work. The code and documentation were written with Claude Code (AI-assisted development).

## License

Copyright (c) 2026 Jeong-Rae Jo. All rights reserved. Source is published for portfolio viewing; see [LICENSE](LICENSE).

Third-party libraries keep their own licences; see [THIRD_PARTY.md](THIRD_PARTY.md). One of them, cvxopt, is GPL software.
