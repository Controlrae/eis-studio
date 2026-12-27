"""Drive the real main window with the synthetic demo data and save the images used in the README.

    python tools/make_screenshots.py

Nothing is mocked: the script loads the files, runs the analysis worker, confirms a circuit and grabs the window.
The window is not shown on screen (Qt.WA_DontShowOnScreen) and Origin is not started.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)                      # relative paths only, so that no local folder name appears in the images

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from eisstudio.ui.main_window import MainWindow  # noqa: E402

SWEEPS = "examples/synthetic_two_sweeps.csv"         # two sweeps in one file, one missing value
FILES = ["examples/synthetic_A.txt", "examples/synthetic_B.txt"]
CIRCUIT = "L0-R0-p(R1,CPE1)-p(R2,CPE2)-W1"          # the circuit the demo data were generated from
OUT = ROOT / "docs" / "images"


def wait_until(app, done, timeout_s: float = 900.0) -> None:
    t0 = time.time()
    while not done():
        if time.time() - t0 > timeout_s:
            raise TimeoutError("the window did not reach the expected state")
        app.processEvents()
        time.sleep(0.02)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    w = MainWindow()
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
    w.resize(1400, 900)
    w.show()
    w.project.path = "synthetic_demo.eisproj"       # gives a relative output folder; nothing is saved
    w._update_title()

    def shot(name: str, tab: int) -> None:
        w.tabs.setCurrentIndex(tab)
        for _ in range(10):                         # let the layout and the Matplotlib canvases settle
            app.processEvents()
            time.sleep(0.05)
        w.grab().save(str(OUT / name))
        print(name)

    OUT.mkdir(parents=True, exist_ok=True)
    w.import_paths([SWEEPS])
    wait_until(app, lambda: w.ds_list.count() == 2)
    w.ds_list.setCurrentRow(1)
    w.raw_view.parentWidget().parentWidget().setCurrentWidget(w.raw_view)      # sub-tab "원본 표"
    shot("01_raw_table.png", 0)
    for _ in range(2):
        w.remove_current()

    w.import_paths(FILES)
    wait_until(app, lambda: w.ds_list.count() == len(FILES))
    w.run_analysis(["kk", "ecm", "drt"])
    wait_until(app, w.btn_run_all.isEnabled)

    rows = list(w.cmp_model._df["회로"])
    w.cmp_view.selectRow(rows.index(CIRCUIT))
    w._confirm_circuit(all_=True)
    w.ecm_plots.parentWidget().setSizes([400, 500])

    shot("02_lin_kk.png", 1)
    w.cmp_view.selectRow(list(w.cmp_model._df["회로"]).index(CIRCUIT))
    shot("03_equivalent_circuit.png", 2)
    shot("04_drt.png", 3)
    w.kind_list.setCurrentRow(0)
    shot("05_graphs_export.png", 4)
    w.project.dirty = False
    w.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
