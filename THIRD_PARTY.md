# Third-party libraries

None of these libraries is included in this repository. `pip install -r requirements.txt` downloads them, and each stays
under its own licence. Versions are the ones the test suite was last run with (Python 3.13.5, Windows 11). Licences are
copied from each package's installed metadata or licence file.

| Package | Version tested | Licence as declared | Used for |
|---|---|---|---|
| PySide6 (with shiboken6) | 6.12.0 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | user interface |
| numpy | 2.5.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | arrays |
| scipy | 1.18.1 | BSD License | circuit fitting, peak detection, λ search |
| pandas | 3.1.1 | BSD-3-Clause | result tables |
| matplotlib | 3.11.2 | Python Software Foundation License (classifier); matplotlib license agreement | preview plots |
| impedance (impedance.py) | 1.7.1 | MIT License | Lin-KK; reference values in the tests |
| pyDRTtools | 0.2 | MIT License, Copyright (c) 2023 ciuccislab | DRT calculation |
| **cvxopt** | 1.3.3 | **GNU GPL, version 3 or later** | quadratic programming inside pyDRTtools |
| scikit-learn | 1.9.1 | BSD-3-Clause | imported by pyDRTtools |
| openpyxl | 3.1.5 | MIT License | XLSX export |
| pywin32 | 312 | PSF | Origin automation (COM) |
| pytest | 9.2.0 | MIT | tests |
| Markdown | 3.11.3 | BSD-3-Clause | `tools/build_manual.py` only |

## Notes

- **cvxopt is GPL software.** pyDRTtools 0.2 imports it to solve its quadratic programmes but does not list it as a
  dependency, so `requirements.txt` names it. `eisstudio/analysis/drt.py` imports it directly in one place, to switch off
  the solver's progress output. This repository contains no cvxopt code. Anyone who distributes a bundle that includes
  cvxopt, for example a PyInstaller build of this app, has to follow the GPL for that bundle.
- **pyDRTtools** is called through its public functions and its code is not copied here. Its package `__init__` also
  imports its own PyQt5 user interface, which this app does not need, so `drt.py` loads only the calculation modules.
- **OriginLab Origin** is commercial software. It is not included and is needed only for `.opju` export.
