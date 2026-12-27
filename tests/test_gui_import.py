"""GUI 모듈이 문법 오류 없이 불러와지고 창이 만들어지는지 (화면 없이)."""
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_main_window_constructs():
    from PySide6.QtWidgets import QApplication
    from eisstudio.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    assert w.tabs.count() == 5
    w.show_manual()
    assert len(w._manual.toPlainText()) > 1000 and "사용 설명서" in w._manual.toPlainText()[:200]
    w.show_manual_en()
    assert len(w._manual.toPlainText()) > 1000 and "User Manual" in w._manual.toPlainText()[:200]
    w.project.dirty = False
    _ = app


def test_same_file_name_in_two_folders_stays_separate():
    """이름이 같은 파일 두 개를 넣어도 결과가 서로 섞이지 않는다."""
    import numpy as np
    from PySide6.QtWidgets import QApplication
    from eisstudio.schema import Spectrum
    from eisstudio.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    f = np.array([100.0, 10.0, 1.0])
    for folder in ("a", "b"):
        sp = Spectrum("cell", f"{folder}/cell.txt", "test", np.arange(2, 5), f, f * 0 + 0.1, f * 0 - 0.01, "-Im(Z)", column_map={"허수부": "-Im(Z)/Ohm"})
        w._on_file_loaded(sp.source_path, [sp], "")
    ids = [s.dataset_id for s in w.project.datasets]
    assert ids == ["cell", "cell (2)"] == [s.spectrum.dataset_id for s in w.project.datasets]
    assert w._state("cell (2)") is w.project.datasets[1]
    w.project.dirty = False
    _ = app


def test_validation_report_is_not_cut_at_less_than_sign():
    """'−Im(Z) < 0' 의 '<' 가 HTML 태그로 해석되어 뒤쪽 내용이 사라지지 않는다."""
    from PySide6.QtWidgets import QApplication
    from eisstudio import parsers
    from eisstudio.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    path = "examples/synthetic_A.txt"
    w._on_file_loaded(path, parsers.load(Path(__file__).resolve().parents[1] / path), "")
    w._rebuild_ds_list()
    text = w.val_view.toPlainText()
    for _, msg in w.project.datasets[0].validation["items"]:
        assert msg in text
    w.project.dirty = False
    _ = app


def test_preview_follows_preset_grid_and_draws_log_minus():
    import matplotlib.pyplot as plt
    from PySide6.QtWidgets import QApplication
    from eisstudio.origin.preset import default_preset
    from eisstudio.origin.spec import CurveSpec, GraphSpec
    from eisstudio.ui.widgets import PlotPanel
    app = QApplication.instance() or QApplication([])
    spec = GraphSpec("g", "drt", "t", "x", "y", [CurveSpec("a", [0.01, 1.0], [0.0, 1.0])], x_range=(0.01, 1.0, None), x_log=True)
    panel, preset = PlotPanel(), default_preset()
    for on in (False, True):
        preset["grid"] = on
        panel.draw_spec(spec, preset)
        ax = panel.fig.axes[0]
        assert ax.xaxis.get_major_ticks()[0].gridline.get_visible() is on
        assert ax.xaxis.get_major_formatter()(0.01) == "${10^{-2}}$"
    plt.close("all")
    _ = app


def test_entry_and_tools_compile():
    root = Path(__file__).resolve().parents[1]
    for f in [root / "eisstudio_app.py", *root.glob("tools/*.py"), *root.glob("eisstudio/**/*.py")]:
        compile(f.read_text(encoding="utf-8"), str(f), "exec")          # .pyc 파일을 남기지 않는다
