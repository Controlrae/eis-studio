"""재사용 위젯: pandas 표 모델, Matplotlib 패널, 선택 입력 위젯."""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QDoubleSpinBox, QLabel, QLineEdit, QSizePolicy, QStackedLayout, QTableView,
                               QVBoxLayout, QWidget, QHeaderView)

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.ticker import LogFormatterSciNotation  # noqa: E402

matplotlib.rcParams["font.family"] = ["Malgun Gothic", "Arial", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False


class LogTicks(LogFormatterSciNotation):
    """로그 눈금 글자. 맑은 고딕에는 수학용 빼기(U+2212)가 없어 10^-2 가 깨지므로 수식 글꼴로 그린다."""

    def __call__(self, x, pos=None):
        return super().__call__(x, pos).replace(r"\mathdefault", "")


def fix_log_ticks(axis) -> None:
    axis.set_major_formatter(LogTicks())
    axis.set_minor_formatter(LogTicks(labelOnlyBase=False))


class PandasModel(QAbstractTableModel):
    """읽기 전용 DataFrame 모델 (큰 표도 지연 렌더링)."""

    def __init__(self, df: Optional[pd.DataFrame] = None, highlight: Optional[dict] = None, parent=None):
        super().__init__(parent)
        self._df = df if df is not None else pd.DataFrame()
        self._hl = highlight or {}

    def set_frame(self, df: pd.DataFrame, highlight: Optional[dict] = None):
        self.beginResetModel()
        self._df = df if df is not None else pd.DataFrame()
        self._hl = highlight or {}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self._df.shape[1]

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        v = self._df.iat[index.row(), index.column()]
        if role == Qt.DisplayRole:
            if v is None:
                return "—"
            if isinstance(v, (float, np.floating)):
                if not np.isfinite(v):
                    return "—"            # 누락은 0 이 아니라 빈 값으로 보인다
                return f"{v:.6g}"
            if isinstance(v, (bool, np.bool_)):
                return "예" if v else "아니오"
            return str(v)
        if role == Qt.TextAlignmentRole and isinstance(v, (int, float, np.integer, np.floating)):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.BackgroundRole:
            fn = self._hl.get(self._df.columns[index.column()]) or self._hl.get("*")
            if fn:
                c = fn(self._df.iloc[index.row()])
                if c:
                    return QColor(c)
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return str(self._df.columns[section])
        return str(section + 1)


def make_table(stretch_last: bool = True) -> tuple[QTableView, PandasModel]:
    view = QTableView()
    model = PandasModel()
    view.setModel(model)
    view.setAlternatingRowColors(True)
    view.setSelectionBehavior(QTableView.SelectRows)
    view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
    view.horizontalHeader().setStretchLastSection(stretch_last)
    view.verticalHeader().setDefaultSectionSize(22)
    return view, model


class EmptyState(QLabel):
    def __init__(self, text: str):
        super().__init__(text)
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setStyleSheet("color:#667; font-size:14px; padding:40px;")


class StackWithEmpty(QWidget):
    """내용이 없을 때 안내 문구를 보여 주는 컨테이너."""

    def __init__(self, content: QWidget, empty_text: str):
        super().__init__()
        self._stack = QStackedLayout(self)
        self.empty = EmptyState(empty_text)
        self._stack.addWidget(self.empty)
        self._stack.addWidget(content)

    def show_content(self, on: bool, text: Optional[str] = None):
        if text is not None:
            self.empty.setText(text)
        self._stack.setCurrentIndex(1 if on else 0)


class PlotPanel(QWidget):
    """Matplotlib canvas + toolbar(zoom/pan/이미지 저장) + 주석 라벨."""

    def __init__(self, empty_text: str = "분석을 실행하면 그래프가 여기에 표시됩니다."):
        super().__init__()
        self.fig = Figure(figsize=(5, 4.6), dpi=100, layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.toolbar = NavigationToolbar2QT(self.canvas, self)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#555; font-size:11px; padding:2px 6px;")
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.toolbar)
        lay.addWidget(self.canvas, 1)
        lay.addWidget(self.note)
        self.stack = StackWithEmpty(inner, empty_text)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.stack)
        self.has_data = False

    def clear(self, text: Optional[str] = None):
        self.fig.clear()
        self.canvas.draw_idle()
        self.note.setText("")
        self.has_data = False
        self.stack.show_content(False, text)

    def draw_spec(self, spec, preset: dict):
        """GraphSpec 을 그린다 (Python 미리보기 — 같은 명세가 Origin 으로 보내진다)."""
        self.fig.clear()
        ax = self.fig.add_subplot(111)
        lw = max(0.8, float(preset.get("line_width", 2.0)) * 0.75)
        marker = {"circle": "o", "square": "s", "triangle": "^", "down_triangle": "v", "diamond": "D"}
        for c in spec.curves:
            kw = dict(color=c.color, lw=lw, label=c.label if c.legend else "_nolegend_")
            if c.dash:
                kw["ls"] = "--"
            if c.mode in ("symbol", "line+symbol"):
                kw.update(marker=marker.get(c.symbol, "o"), ms=6 * c.size_scale,
                          mfc="none" if c.open_symbol else c.color, mec=c.color)
                if c.mode == "symbol":
                    kw["ls"] = ""
            ax.plot(c.x, c.y, **kw)
        ax.set_xlabel(spec.xlabel, fontsize=12)
        ax.set_ylabel(spec.ylabel, fontsize=12)
        if spec.x_log:
            ax.set_xscale("log")
            fix_log_ticks(ax.xaxis)
        if spec.y_log:
            ax.set_yscale("log")
            fix_log_ticks(ax.yaxis)
        if spec.x_range:
            ax.set_xlim(spec.x_range[0], spec.x_range[1])
        if spec.y_range:
            ax.set_ylim(spec.y_range[0], spec.y_range[1])
        if spec.equal_aspect:
            ax.set_aspect("equal", adjustable="box")
        ax.tick_params(direction=preset.get("tick_direction", "in"), which="both", top=preset.get("frame", True),
                       right=preset.get("frame", True))
        if not (spec.x_log and spec.y_log):
            ax.minorticks_on()
        for side in ("top", "right"):
            ax.spines[side].set_visible(bool(preset.get("frame", True)))
        if preset.get("grid"):          # ax.grid(False, alpha=…) 는 matplotlib 이 격자를 켜 버린다
            ax.grid(True, alpha=0.3)
        n_leg = sum(1 for c in spec.curves if c.legend)
        if preset.get("legend_on", True) and n_leg:
            ax.legend(frameon=bool(preset.get("legend_frame")), fontsize=9 if n_leg <= 10 else 7, ncols=1 if n_leg <= 12 else 2)
        ax.set_title(spec.title + "   [미리보기]", fontsize=10, color="#555")
        self.canvas.draw_idle()
        self.note.setText("  ·  ".join(dict.fromkeys(spec.notes)))
        self.has_data = True
        self.stack.show_content(True)


class OptFloat(QLineEdit):
    """비워 둘 수 있는 숫자 입력 (빈 값 = None). 임의 기본값을 넣지 않기 위함."""

    def __init__(self, placeholder: str = "미입력", suffix: str = ""):
        super().__init__()
        self.setPlaceholderText(placeholder + (f" ({suffix})" if suffix else ""))
        self.setClearButtonEnabled(True)
        self.textChanged.connect(self._validate)

    def _validate(self):
        ok = self.text().strip() == "" or self.value_ok()
        self.setStyleSheet("" if ok else "border:1px solid #c0392b;")

    def value_ok(self) -> bool:
        try:
            float(self.text().strip())
            return True
        except ValueError:
            return False

    def value(self) -> Optional[float]:
        s = self.text().strip()
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None

    def set_value(self, v):
        self.blockSignals(True)
        self.setText("" if v is None else f"{v:g}")
        self.blockSignals(False)
        self._validate()


def dspin(lo: float, hi: float, step: float, decimals: int = 2, suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    if suffix:
        s.setSuffix(" " + suffix)
    return s
