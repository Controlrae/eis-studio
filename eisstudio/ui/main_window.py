"""EIS Studio 메인 창.

흐름: ① 데이터(불러오기·검증·범위) → ② Lin-KK → ③ 등가회로(후보 비교 → 확정) → ④ DRT → ⑤ 그래프·내보내기.
모든 그래프는 앱 안에서 미리 보고, 같은 명세를 Origin(.opju) 으로 내보낸다.
"""
from __future__ import annotations

import os
import sys
from html import escape
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QSpinBox, QSplitter, QTabWidget, QTextBrowser, QVBoxLayout,
                               QWidget)

from .. import APP_NAME, __author__, __version__
from ..analysis import ecm
from ..analysis.export import export_all
from ..analysis.validate import Selection, raw_table, validate
from ..origin.preset import EXPORT_FORMATS, PALETTES, default_preset
from ..origin.spec import GRAPH_KINDS, build_graphs, shown_fit
from ..projects.store import DatasetState, Project, fingerprint
from ..schema import Metadata
from .widgets import OptFloat, PlotPanel, dspin, fix_log_ticks, make_table
from .workers import AnalysisWorker, LoadWorker, OriginWorker

DRT_LAMBDA_MODES = {"GCV (일반화 교차검증)": "GCV", "mGCV": "mGCV", "rGCV": "rGCV", "L-curve": "LC",
                    "Re-Im 교차검증": "re-im", "직접 입력": "custom"}
DRT_INDUCT = {"L 을 모델에 포함해 피팅": 1, "L 없이 피팅": 0, "유도성 점(Im Z > 0)을 빼고 피팅": 2}
DRT_DATA = {"실수부 + 허수부": "Combined Re-Im Data", "허수부만": "Im Data"}


def _btn(text, slot, tip=""):
    b = QPushButton(text)
    b.clicked.connect(slot)
    if tip:
        b.setToolTip(tip)
    return b


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.project = Project()
        self.project.settings.circuits = [p[1] for p in ecm.PRESETS[:4]]
        self.worker = None
        self.origin_worker = None
        self._loading_form = False
        self.setAcceptDrops(True)
        self.resize(1500, 950)
        self._build_menu()
        self._build_ui()
        self._load_settings_form()
        self._update_title()
        self._refresh_all()

    # ------------------------------------------------------------------ 메뉴
    def _build_menu(self):
        m = self.menuBar().addMenu("파일")
        for text, slot, key in (("새 프로젝트", self.new_project, "Ctrl+N"), ("프로젝트 열기…", self.open_project, "Ctrl+O"),
                                ("프로젝트 저장", self.save_project, "Ctrl+S"), ("다른 이름으로 저장…", self.save_project_as, ""),
                                ("EIS 파일 추가…", self.import_files, "Ctrl+I"), ("끝내기", self.close, "")):
            a = QAction(text, self)
            if key:
                a.setShortcut(key)
            a.triggered.connect(slot)
            m.addAction(a)
        h = self.menuBar().addMenu("도움말")
        m_act = QAction("사용 설명서", self)
        m_act.setShortcut("F1")
        m_act.triggered.connect(self.show_manual)
        h.addAction(m_act)
        e_act = QAction("User Manual (English)", self)
        e_act.triggered.connect(self.show_manual_en)
        h.addAction(e_act)
        a = QAction("정보", self)
        a.triggered.connect(lambda: QMessageBox.about(
            self, APP_NAME, f"{APP_NAME} {__version__}\n작성자: {__author__}\n\n"
            "EIS 등가회로 피팅(CNLS) · Lin-KK · DRT(pyDRTtools) · Origin 내보내기.\n"
            "수치는 원본 파일에서 직접 계산하며, 반응 메커니즘을 자동으로 해석하지 않습니다."))
        h.addAction(a)

    def show_manual(self):
        self._show_manual_file("USER_MANUAL.ko.md", f"{APP_NAME} 사용 설명서")

    def show_manual_en(self):
        self._show_manual_file("USER_MANUAL.md", f"{APP_NAME} User Manual")

    def _show_manual_file(self, name: str, title: str):
        from ..projects.store import APP_ROOT
        path = APP_ROOT / "docs" / name
        if not path.exists():
            QMessageBox.information(self, APP_NAME, f"설명서 파일이 없습니다: {path}")
            return
        if getattr(self, "_manual", None) is None:
            v = QTextBrowser()
            v.resize(900, 800)
            self._manual = v
        self._manual.setWindowTitle(title)
        self._manual.setMarkdown(path.read_text(encoding="utf-8"))
        self._manual.show()
        self._manual.raise_()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(QLabel("<b>데이터셋</b> (체크 = 분석·그래프에 포함)"))
        self.ds_list = QListWidget()
        self.ds_list.currentRowChanged.connect(self._on_ds_selected)
        self.ds_list.itemChanged.connect(self._on_ds_checked)
        ll.addWidget(self.ds_list, 1)
        row = QHBoxLayout()
        row.addWidget(_btn("파일 추가…", self.import_files))
        row.addWidget(_btn("제거", self.remove_current))
        ll.addLayout(row)
        self.btn_run_all = _btn("▶ 전체 분석 실행", lambda: self.run_analysis(["kk", "ecm", "drt"]),
                                "체크한 데이터셋에 Lin-KK → 후보 회로 피팅 → DRT 를 차례로 실행")
        self.btn_run_all.setStyleSheet("font-weight:bold; padding:6px;")
        ll.addWidget(self.btn_run_all)
        self.btn_cancel = _btn("취소", self.cancel_analysis)
        self.btn_cancel.setEnabled(False)
        ll.addWidget(self.btn_cancel)
        self.progress = QProgressBar()
        self.progress_label = QLabel("")
        self.progress_label.setWordWrap(True)
        ll.addWidget(self.progress)
        ll.addWidget(self.progress_label)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_data_tab(), "① 데이터")
        self.tabs.addTab(self._build_kk_tab(), "② 품질 검사 (Lin-KK)")
        self.tabs.addTab(self._build_ecm_tab(), "③ 등가회로")
        self.tabs.addTab(self._build_drt_tab(), "④ DRT")
        self.tabs.addTab(self._build_export_tab(), "⑤ 그래프 · 내보내기")
        self.tabs.currentChanged.connect(lambda *_: self._refresh_plots())

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        right = QSplitter(Qt.Vertical)
        right.addWidget(self.tabs)
        right.addWidget(self.log_view)
        right.setStretchFactor(0, 5)
        right.setStretchFactor(1, 1)
        sp = QSplitter(Qt.Horizontal)
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setStretchFactor(0, 0)
        sp.setStretchFactor(1, 1)
        sp.setSizes([300, 1200])
        self.setCentralWidget(sp)

    def _build_data_tab(self) -> QWidget:
        t = QTabWidget()
        self.val_view = QTextBrowser()
        t.addTab(self.val_view, "검증 보고")
        self.raw_view, self.raw_model = make_table()
        t.addTab(self.raw_view, "원본 표")
        # 실험 정보
        w = QWidget()
        f = QFormLayout(w)
        f.addRow(QLabel("비워 둔 항목은 결과물에 '확인 필요' 로 표시됩니다. 값은 자동으로 채워지지 않습니다."))
        self.meta_edits = {}
        for k, lab in Metadata.LABELS.items():
            e = QLineEdit()
            e.setPlaceholderText("미입력")
            e.editingFinished.connect(self._pull_meta)
            self.meta_edits[k] = e
            f.addRow(lab, e)
        t.addTab(w, "실험 정보")
        # 분석 범위
        w = QWidget()
        f = QFormLayout(w)
        f.addRow(QLabel("기본은 전체 사용입니다. 점을 자동으로 빼지 않습니다. 여기서 지정한 제외는 Raw_Data 표에 사유와 함께 기록되고,\n"
                        "제외 전·후 결과를 비교하려면 범위를 바꿔 다시 실행한 뒤 표를 각각 내보내면 됩니다."))
        self.sel_fmin, self.sel_fmax = OptFloat("제한 없음", "Hz"), OptFloat("제한 없음", "Hz")
        self.sel_rows = QLineEdit()
        self.sel_rows.setPlaceholderText("예: 4, 17  (원본 표의 original_row 번호)")
        f.addRow("사용할 최소 주파수", self.sel_fmin)
        f.addRow("사용할 최대 주파수", self.sel_fmax)
        f.addRow("제외할 원본 행", self.sel_rows)
        row = QHBoxLayout()
        row.addWidget(_btn("이 데이터셋에 적용", lambda: self._apply_selection(False)))
        row.addWidget(_btn("체크한 모든 데이터셋에 적용", lambda: self._apply_selection(True)))
        row.addWidget(_btn("전체 사용으로 되돌리기", self._reset_selection))
        row.addStretch(1)
        f.addRow(row)
        t.addTab(w, "분석 범위")
        self.p_raw_nyq = PlotPanel("EIS 파일을 추가하면 원본 Nyquist 가 표시됩니다.")
        t.addTab(self.p_raw_nyq, "원본 Nyquist")
        return t

    def _build_kk_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        g = QGroupBox("Lin-KK 설정 (impedance.py)")
        f = QFormLayout(g)
        self.kk_c = dspin(0.05, 1.0, 0.05, 2)
        self.kk_maxM = QSpinBox()
        self.kk_maxM.setRange(3, 200)
        self.kk_fit = QComboBox()
        self.kk_fit.addItems(["complex", "real", "imag"])
        self.kk_cap = QCheckBox("직렬 C 추가 (저주파 절편이 없는 데이터용)")
        self.kk_auto = QCheckBox("RC 요소 수 M 을 μ 기준으로 자동 결정")
        self.kk_auto.setToolTip("끄면 아래 'RC 요소 수' 를 그대로 사용합니다.")
        self.kk_auto.toggled.connect(lambda *_: self._on_settings_changed("kk"))
        f.addRow(self.kk_auto)
        f.addRow("μ 기준 c (자동일 때)", self.kk_c)
        f.addRow("RC 요소 수 (자동: 상한 / 수동: 그대로)", self.kk_maxM)
        f.addRow("피팅 대상", self.kk_fit)
        f.addRow(self.kk_cap)
        f.addRow(_btn("Lin-KK 실행", lambda: self.run_analysis(["kk"])))
        for x in (self.kk_c, self.kk_maxM):
            x.valueChanged.connect(lambda *_: self._on_settings_changed("kk"))
        self.kk_fit.currentIndexChanged.connect(lambda *_: self._on_settings_changed("kk"))
        self.kk_cap.toggled.connect(lambda *_: self._on_settings_changed("kk"))
        self.kk_text = QTextBrowser()
        lv = QVBoxLayout()
        lv.addWidget(g)
        lv.addWidget(self.kk_text, 1)
        lw = QWidget()
        lw.setLayout(lv)
        lw.setMaximumWidth(430)
        lay.addWidget(lw)
        self.p_kk = PlotPanel("Lin-KK 를 실행하면 잔차가 표시됩니다.")
        lay.addWidget(self.p_kk, 1)
        return w

    def _build_ecm_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lv = QVBoxLayout()
        g = QGroupBox("후보 회로  (직렬 '-', 병렬 'p(a,b)')")
        gl = QVBoxLayout(g)
        self.circ_list = QListWidget()
        self.circ_list.itemChanged.connect(lambda *_: self._on_settings_changed("ecm"))
        gl.addWidget(self.circ_list)
        row = QHBoxLayout()
        self.circ_edit = QLineEdit()
        self.circ_edit.setPlaceholderText("직접 입력: 예) L0-R0-p(R1,CPE1)-Ws1")
        row.addWidget(self.circ_edit, 1)
        row.addWidget(_btn("추가", self._add_custom_circuit))
        gl.addLayout(row)
        self.circ_L = QCheckBox("모든 후보에 직렬 인덕터 L0 추가")
        self.circ_L.setToolTip("데이터에 유도성 구간(Im Z > 0)이 있을 때 켭니다. 켜면 후보 문자열 앞에 'L0-' 가 붙습니다.")
        self.circ_L.toggled.connect(self._rebuild_circuit_list)
        gl.addWidget(self.circ_L)
        gl.addWidget(QLabel("원소: R, C, L, CPE(Z=1/[Q(jω)ⁿ]), W(반무한), Ws(유한·투과), Wo(유한·반사)"))
        lv.addWidget(g)
        g = QGroupBox("피팅 설정")
        f = QFormLayout(g)
        self.fit_weight = QComboBox()
        self.fit_weight.addItem("modulus: w = 1/|Z|", "modulus")
        self.fit_weight.addItem("unit: w = 1", "unit")
        self.fit_starts = QSpinBox()
        self.fit_starts.setRange(1, 500)
        f.addRow("가중", self.fit_weight)
        f.addRow("초기값 반복 횟수", self.fit_starts)
        f.addRow(_btn("후보 피팅 실행", lambda: self.run_analysis(["ecm"])))
        self.fit_weight.currentIndexChanged.connect(lambda *_: self._on_settings_changed("ecm"))
        self.fit_starts.valueChanged.connect(lambda *_: self._on_settings_changed("ecm"))
        lv.addWidget(g)
        lw = QWidget()
        lw.setLayout(lv)
        lw.setMaximumWidth(430)
        lay.addWidget(lw)

        right = QSplitter(Qt.Vertical)
        top = QWidget()
        tl = QVBoxLayout(top)
        self.ecm_status = QLabel("")
        self.ecm_status.setWordWrap(True)
        tl.addWidget(self.ecm_status)
        self.cmp_view, self.cmp_model = make_table()
        self.cmp_view.selectionModel().selectionChanged.connect(lambda *_: self._on_cmp_selected())
        tl.addWidget(self.cmp_view, 1)
        row = QHBoxLayout()
        row.addWidget(_btn("선택한 회로로 확정", self._confirm_circuit, "표에서 고른 회로를 이 데이터셋의 최종 회로로 지정"))
        row.addWidget(_btn("체크한 모든 데이터셋에 같은 회로 확정", lambda: self._confirm_circuit(all_=True)))
        row.addWidget(_btn("확정 해제", self._unconfirm_circuit))
        row.addStretch(1)
        tl.addLayout(row)
        self.par_view, self.par_model = make_table()
        tl.addWidget(self.par_view, 1)
        right.addWidget(top)
        self.ecm_plots = QTabWidget()
        self.p_ecm = {}
        for k in ("nyquist", "bode_mag", "bode_phase", "ecm_resid"):
            self.p_ecm[k] = PlotPanel("후보 피팅을 실행하면 표시됩니다.")
            self.ecm_plots.addTab(self.p_ecm[k], GRAPH_KINDS[k])
        self.ecm_plots.currentChanged.connect(lambda *_: self._refresh_plots())
        right.addWidget(self.ecm_plots)
        right.setSizes([420, 480])
        lay.addWidget(right, 1)
        return w

    def _build_drt_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        g = QGroupBox("DRT 설정 (pyDRTtools)")
        f = QFormLayout(g)
        self.drt_rbf = QComboBox()
        self.drt_rbf.addItems(["Gaussian", "C0 Matern", "C2 Matern", "C4 Matern", "C6 Matern", "Inverse Quadratic",
                               "Inverse Quadric", "Cauchy"])
        self.drt_data = QComboBox()
        for k, v in DRT_DATA.items():
            self.drt_data.addItem(k, v)
        self.drt_ind = QComboBox()
        for k, v in DRT_INDUCT.items():
            self.drt_ind.addItem(k, v)
        self.drt_der = QComboBox()
        self.drt_der.addItems(["1st order", "2nd order"])
        self.drt_mode = QComboBox()
        for k, v in DRT_LAMBDA_MODES.items():
            self.drt_mode.addItem(k, v)
        self.drt_lambda = QLineEdit()
        self.drt_coeff = dspin(0.05, 5.0, 0.05, 2)
        self.drt_sens = QCheckBox("λ 민감도 계산 (λ ÷10, ×10 에서 다시 계산해 피크 안정성 표시)")
        f.addRow("기저 함수 (RBF)", self.drt_rbf)
        f.addRow("사용 데이터", self.drt_data)
        f.addRow("유도 성분", self.drt_ind)
        f.addRow("정규화 미분 차수", self.drt_der)
        f.addRow("λ 선택 방법", self.drt_mode)
        f.addRow("λ (직접 입력 시 / 탐색 시작값)", self.drt_lambda)
        f.addRow("RBF 폭 (FWHM 계수)", self.drt_coeff)
        f.addRow(self.drt_sens)
        f.addRow(_btn("DRT 실행", lambda: self.run_analysis(["drt"])))
        for cb in (self.drt_rbf, self.drt_data, self.drt_ind, self.drt_der, self.drt_mode):
            cb.currentIndexChanged.connect(lambda *_: self._on_settings_changed("drt"))
        self.drt_lambda.editingFinished.connect(lambda: self._on_settings_changed("drt"))
        self.drt_coeff.valueChanged.connect(lambda *_: self._on_settings_changed("drt"))
        self.drt_sens.toggled.connect(lambda *_: self._on_settings_changed("drt"))
        self.drt_text = QTextBrowser()
        lv = QVBoxLayout()
        lv.addWidget(g)
        lv.addWidget(self.drt_text, 1)
        lw = QWidget()
        lw.setLayout(lv)
        lw.setMaximumWidth(430)
        lay.addWidget(lw)
        right = QSplitter(Qt.Vertical)
        self.drt_plots = QTabWidget()
        self.p_drt = {}
        for k in ("drt", "drt_nyquist", "drt_resid"):
            self.p_drt[k] = PlotPanel("DRT 를 실행하면 표시됩니다.")
            self.drt_plots.addTab(self.p_drt[k], GRAPH_KINDS[k])
        self.p_drt_sens = PlotPanel("λ 민감도를 켜고 DRT 를 실행하면 표시됩니다.")
        self.drt_plots.addTab(self.p_drt_sens, "λ 민감도")
        self.drt_plots.currentChanged.connect(lambda *_: self._refresh_plots())
        right.addWidget(self.drt_plots)
        self.peak_view, self.peak_model = make_table()
        right.addWidget(self.peak_view)
        right.setSizes([600, 250])
        lay.addWidget(right, 1)
        return w

    def _build_export_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lv = QVBoxLayout()
        g = QGroupBox("그래프 구성")
        gl = QVBoxLayout(g)
        self.kind_list = QListWidget()
        for k, name in GRAPH_KINDS.items():
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, k)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.kind_list.addItem(it)
        self.kind_list.itemChanged.connect(lambda *_: self._refresh_plots())
        self.kind_list.currentRowChanged.connect(lambda *_: self._refresh_plots())
        gl.addWidget(self.kind_list)
        self.chk_overlay = QCheckBox("체크한 데이터셋을 한 그래프에 겹치기 (색 = 데이터셋)")
        self.chk_overlay.toggled.connect(self._on_view_changed)
        gl.addWidget(self.chk_overlay)
        row = QHBoxLayout()
        row.addWidget(QLabel("Nyquist 범위"))
        self.cmb_nyq = QComboBox()
        self.cmb_nyq.addItems(["전체", "−Im(Z) ≥ 0 구간 확대"])
        self.cmb_nyq.currentIndexChanged.connect(self._on_view_changed)
        row.addWidget(self.cmb_nyq, 1)
        gl.addLayout(row)
        lv.addWidget(g)
        g = QGroupBox("Origin 서식")
        f = QFormLayout(g)
        self.pre = {}
        for key, lab, lo, hi, step in (("page_width", "Page 폭 (mm)", 20, 1000, 10), ("page_height", "Page 높이 (mm)", 20, 1000, 10),
                                       ("axis_title_pt", "축 제목 (pt)", 4, 80, 1), ("tick_label_pt", "눈금 글자 (pt)", 4, 80, 1),
                                       ("legend_pt", "범례 (pt)", 4, 80, 1), ("line_width", "선 굵기", 0.1, 10, 0.5),
                                       ("symbol_size", "기호 크기", 1, 40, 1)):
            s = dspin(lo, hi, step, 1)
            s.valueChanged.connect(self._on_preset_changed)
            self.pre[key] = s
            f.addRow(lab, s)
        self.pre_pal = QComboBox()
        self.pre_pal.addItems(list(PALETTES))
        self.pre_pal.currentIndexChanged.connect(self._on_preset_changed)
        f.addRow("색 팔레트 (겹치기)", self.pre_pal)
        self.pre_legend = QCheckBox("범례 표시")
        self.pre_legend.toggled.connect(self._on_preset_changed)
        f.addRow(self.pre_legend)
        row = QHBoxLayout()
        row.addWidget(QLabel("이미지도 저장:"))
        self.img_checks = {}
        for fmt in EXPORT_FORMATS:
            c = QCheckBox(fmt)
            c.toggled.connect(self._on_preset_changed)
            self.img_checks[fmt] = c
            row.addWidget(c)
        f.addRow(row)
        lv.addWidget(g)
        g = QGroupBox("내보내기")
        gl = QVBoxLayout(g)
        self.btn_origin = _btn("Origin 프로젝트(.opju) 만들기", self.generate_origin)
        self.btn_origin.setStyleSheet("font-weight:bold; padding:6px;")
        gl.addWidget(self.btn_origin)
        self.btn_origin_cancel = _btn("Origin 작업 취소", self.cancel_origin)
        self.btn_origin_cancel.setEnabled(False)
        gl.addWidget(self.btn_origin_cancel)
        gl.addWidget(_btn("결과 표 내보내기 (XLSX + CSV + 요약)", self.export_tables))
        gl.addWidget(_btn("출력 폴더 열기", self.open_output_dir))
        self.out_status = QLabel("")
        self.out_status.setWordWrap(True)
        gl.addWidget(self.out_status)
        lv.addWidget(g)
        lv.addStretch(1)
        lw = QWidget()
        lw.setLayout(lv)
        lw.setMaximumWidth(430)
        lay.addWidget(lw)
        self.p_export = PlotPanel("왼쪽 목록에서 그래프를 고르면 Origin 으로 보낼 모습이 미리 표시됩니다.")
        lay.addWidget(self.p_export, 1)
        return w

    # ------------------------------------------------------------------ 공통
    def log(self, msg: str, level: str = "info"):
        mark = {"warn": "⚠ ", "error": "✖ "}.get(level, "")
        import time
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {mark}{msg}")

    def _update_title(self):
        name = Path(self.project.path).name if self.project.path else "새 프로젝트"
        self.setWindowTitle(f"{APP_NAME} {__version__} — {name}{' *' if self.project.dirty else ''}")

    def _dirty(self):
        self.project.dirty = True
        self._update_title()

    def current(self) -> Optional[DatasetState]:
        i = self.ds_list.currentRow()
        return self.project.datasets[i] if 0 <= i < len(self.project.datasets) else None

    def checked(self) -> list:
        return [s for s in self.project.datasets if s.checked and s.spectrum is not None]

    def _busy(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    # ------------------------------------------------------------------ 프로젝트
    def _confirm_discard(self) -> bool:
        if not self.project.dirty:
            return True
        r = QMessageBox.question(self, APP_NAME, "저장하지 않은 변경이 있습니다. 저장할까요?",
                                 QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        if r == QMessageBox.Cancel:
            return False
        return self.save_project() if r == QMessageBox.Yes else True

    def new_project(self):
        if self._busy() or not self._confirm_discard():
            return
        self.project = Project()
        self.project.settings.circuits = [p[1] for p in ecm.PRESETS[:4]]
        self._load_settings_form()
        self._rebuild_ds_list()
        self._update_title()

    def open_project(self):
        if self._busy() or not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "프로젝트 열기", "", "EIS Studio 프로젝트 (*.eisproj)")
        if not path:
            return
        try:
            self.project = Project.load(path)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"프로젝트를 열지 못했습니다.\n{e}")
            return
        self._load_settings_form()
        self._rebuild_ds_list()
        self._update_title()
        missing = [s.source_path for s in self.project.datasets if not Path(s.source_path).exists()]
        for m in missing:
            self.log(f"원본 파일 없음: {m}", "error")
        paths = list(dict.fromkeys(s.source_path for s in self.project.datasets if Path(s.source_path).exists()))
        self._start_load(paths)
        self.log("프로젝트를 열었습니다. 분석 결과는 저장되지 않으므로 '전체 분석 실행' 으로 다시 계산하세요.")

    def save_project(self) -> bool:
        if not self.project.path:
            return self.save_project_as()
        self._pull_all()
        self.project.save(self.project.path)
        self._update_title()
        self.log(f"저장: {self.project.path}")
        return True

    def save_project_as(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(self, "프로젝트 저장", "", "EIS Studio 프로젝트 (*.eisproj)")
        if not path:
            return False
        self.project.path = path if path.endswith(".eisproj") else path + ".eisproj"
        return self.save_project()

    def closeEvent(self, e):
        if self._busy():
            self.worker.cancel()
            self.worker.wait(5000)
        if self.origin_worker is not None and self.origin_worker.isRunning():
            self.origin_worker.cancel()
            self.origin_worker.wait(15000)
        e.accept() if self._confirm_discard() else e.ignore()

    # ------------------------------------------------------------------ 불러오기
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.import_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def import_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "EIS 파일 추가", "", "텍스트 (*.txt *.csv *.dat);;모든 파일 (*)")
        self.import_paths(paths)

    def import_paths(self, paths: list):
        have = {s.source_path for s in self.project.datasets}
        new = [p for p in paths if p and p not in have and Path(p).is_file()]
        for p in paths:
            if p in have:
                self.log(f"이미 추가된 파일: {p}", "warn")
        if new:
            self._start_load(new)

    def _start_load(self, paths: list):
        if not paths:
            return
        self._loader = LoadWorker(paths, self)
        self._loader.file_done.connect(self._on_file_loaded)
        self._loader.finished_all.connect(self._on_load_finished)
        self._loader.start()

    def _on_file_loaded(self, path: str, spectra, error: str):
        if error:
            self.log(f"{Path(path).name}: {error}", "error")
            return
        existing = {(s.source_path, s.sweep_index): s for s in self.project.datasets}
        fp = fingerprint(path)
        for sp in spectra:
            st = existing.get((path, sp.sweep_index))
            if st is None:
                st = DatasetState(self._unique_id(sp.dataset_id), path, sp.sweep_index, fingerprint=fp)
                self.project.datasets.append(st)
                self._dirty()
            elif st.fingerprint and st.fingerprint != fp:
                st.source_changed = True
                self.log(f"{st.dataset_id}: 원본 파일이 프로젝트 저장 이후 바뀌었습니다.", "warn")
                st.fingerprint = fp
            sp.dataset_id = st.dataset_id
            st.spectrum = sp
            st.validation = validate(sp, st.selection)
            for n in sp.notes:
                self.log(f"{sp.dataset_id}: {n}", "warn")
        self.log(f"불러옴: {Path(path).name} → 스펙트럼 {len(spectra)}개, 점 {sum(s.n for s in spectra)}개")
        if spectra and len(spectra) > 6:
            self.log(f"{Path(path).name}: 스윕이 {len(spectra)}개입니다. 필요한 것만 체크해 분석하세요.", "warn")

    def _unique_id(self, did: str) -> str:
        """폴더만 다르고 이름이 같은 파일도 구분한다 (분석 결과를 dataset_id 로 되돌려 주기 때문)."""
        used = {s.dataset_id for s in self.project.datasets}
        out, k = did, 2
        while out in used:
            out, k = f"{did} ({k})", k + 1
        return out

    def _on_load_finished(self):
        self._rebuild_ds_list()
        ind = [s for s in self.project.datasets if s.validation and s.validation.get("n_inductive")]
        if ind and not self.circ_L.isChecked():
            self.log(f"유도성 구간이 있는 데이터셋 {len(ind)}개 — ③ 등가회로의 '직렬 인덕터 L0 추가' 를 켰습니다 (끌 수 있습니다).", "warn")
            self.circ_L.setChecked(True)

    def remove_current(self):
        s = self.current()
        if s is None or self._busy():
            return
        self.project.datasets.remove(s)
        self._dirty()
        self._rebuild_ds_list()

    # ------------------------------------------------------------------ 데이터셋 목록
    def _rebuild_ds_list(self):
        row = max(self.ds_list.currentRow(), 0)
        self.ds_list.blockSignals(True)
        self.ds_list.clear()
        for s in self.project.datasets:
            it = QListWidgetItem()
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if s.checked else Qt.Unchecked)
            self.ds_list.addItem(it)
            self._style_item(it, s)
        self.ds_list.blockSignals(False)
        if self.project.datasets:
            self.ds_list.setCurrentRow(min(row, len(self.project.datasets) - 1))
        self._refresh_all()

    def _style_item(self, it: QListWidgetItem, s: DatasetState):
        tags = []
        if s.spectrum is None:
            tags.append("파일 없음")
        else:
            tags.append(f"{s.spectrum.n}점")
            if s.kk is not None:
                tags.append("KK" + ("(오래됨)" if "kk" in s.stale else ""))
            if s.fits:
                tags.append(("회로 확정" if s.selected_circuit in s.fits else f"후보 {len(s.fits)}") + ("(오래됨)" if "ecm" in s.stale else ""))
            if s.drt is not None:
                tags.append("DRT" + ("(오래됨)" if "drt" in s.stale else ""))
        it.setText(f"{s.dataset_id}\n   {' · '.join(tags)}")
        it.setForeground(QColor("#c0392b") if s.spectrum is None else QColor("#b9770e") if s.stale else QColor("#000"))

    def _restyle(self):
        self.ds_list.blockSignals(True)
        for i, s in enumerate(self.project.datasets):
            self._style_item(self.ds_list.item(i), s)
        self.ds_list.blockSignals(False)

    def _on_ds_checked(self, it: QListWidgetItem):
        i = self.ds_list.row(it)
        self.project.datasets[i].checked = it.checkState() == Qt.Checked
        self._dirty()
        self._refresh_plots()

    def _on_ds_selected(self, _row: int):
        self._refresh_all()

    # ------------------------------------------------------------------ 폼 ↔ 상태
    def _load_settings_form(self):
        self._loading_form = True
        c, p = self.project.settings, self.project.preset
        self.kk_auto.setChecked(c.kk_auto_M)
        self.kk_c.setValue(c.kk_c)
        self.kk_maxM.setValue(c.kk_max_M)
        self.kk_fit.setCurrentText(c.kk_fit_type)
        self.kk_cap.setChecked(c.kk_add_cap)
        self.circ_L.setChecked(any(x.startswith("L") for x in c.circuits))
        self._fill_circuit_list(c.circuits)
        self.fit_weight.setCurrentIndex(max(0, self.fit_weight.findData(c.weighting)))
        self.fit_starts.setValue(c.n_starts)
        self.drt_rbf.setCurrentText(c.drt_rbf)
        self.drt_data.setCurrentIndex(max(0, self.drt_data.findData(c.drt_data_used)))
        self.drt_ind.setCurrentIndex(max(0, self.drt_ind.findData(c.drt_induct)))
        self.drt_der.setCurrentText(c.drt_der)
        self.drt_mode.setCurrentIndex(max(0, self.drt_mode.findData(c.drt_lambda_mode)))
        self.drt_lambda.setText(f"{c.drt_lambda:g}")
        self.drt_coeff.setValue(c.drt_coeff)
        self.drt_sens.setChecked(c.drt_sensitivity)
        self.chk_overlay.setChecked(c.overlay)
        self.cmb_nyq.setCurrentText(c.nyquist_view)
        for k, s in self.pre.items():
            s.setValue(float(p[k]))
        self.pre_pal.setCurrentText(p["palette"])
        self.pre_legend.setChecked(bool(p["legend_on"]))
        for fmt, cb in self.img_checks.items():
            cb.setChecked(fmt in p.get("export_formats", []))
        self._loading_form = False

    def _fill_circuit_list(self, checked: list):
        """목록 = 프리셋(+L0 여부 반영) + 사용자가 추가한 문자열. checked 에 있는 것만 체크."""
        self.circ_list.blockSignals(True)
        self.circ_list.clear()
        with_l = self.circ_L.isChecked()
        seen = set()
        for name, cs, desc in ecm.PRESETS:
            s = ecm.with_inductor(cs) if with_l else cs
            seen.add(s)
            self._add_circ_item(s, f"{name}{' + L' if with_l else ''}   —   {s}", s in checked)
        for cs in checked:
            if cs not in seen:
                self._add_circ_item(cs, f"사용자 입력   —   {cs}", True)
        self.circ_list.blockSignals(False)

    def _add_circ_item(self, cs: str, text: str, on: bool):
        it = QListWidgetItem(text)
        it.setData(Qt.UserRole, cs)
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.circ_list.addItem(it)

    def _rebuild_circuit_list(self):
        if self._loading_form:
            return
        on = self.circ_L.isChecked()
        old = self._checked_circuits()
        new = []
        for cs in old:
            new.append(ecm.with_inductor(cs) if on else (cs[3:] if cs.startswith("L0-") else cs))
        self._fill_circuit_list(new)
        self._on_settings_changed("ecm")

    def _checked_circuits(self) -> list:
        return [self.circ_list.item(i).data(Qt.UserRole) for i in range(self.circ_list.count())
                if self.circ_list.item(i).checkState() == Qt.Checked]

    def _add_custom_circuit(self):
        cs = self.circ_edit.text().strip().replace(" ", "")
        if not cs:
            return
        try:
            c = ecm.Circuit(cs)
        except ecm.CircuitError as e:
            QMessageBox.warning(self, APP_NAME, f"회로 문자열을 해석하지 못했습니다.\n{e}")
            return
        if cs in [self.circ_list.item(i).data(Qt.UserRole) for i in range(self.circ_list.count())]:
            return
        self._add_circ_item(cs, f"사용자 입력   —   {cs}", True)
        self.circ_edit.clear()
        self.log(f"회로 추가: {cs}  (구조: {c.topology_text()}, 매개변수 {c.n_params}개)")
        self._on_settings_changed("ecm")

    def _pull_settings(self):
        c = self.project.settings
        c.kk_auto_M, c.kk_c, c.kk_max_M = self.kk_auto.isChecked(), self.kk_c.value(), self.kk_maxM.value()
        c.kk_fit_type, c.kk_add_cap = self.kk_fit.currentText(), self.kk_cap.isChecked()
        c.circuits = self._checked_circuits()
        c.weighting, c.n_starts = self.fit_weight.currentData(), self.fit_starts.value()
        c.drt_rbf, c.drt_data_used = self.drt_rbf.currentText(), self.drt_data.currentData()
        c.drt_induct, c.drt_der = self.drt_ind.currentData(), self.drt_der.currentText()
        c.drt_lambda_mode = self.drt_mode.currentData()
        try:
            v = float(self.drt_lambda.text())
            if v > 0:
                c.drt_lambda = v
        except ValueError:
            pass
        self.drt_lambda.setText(f"{c.drt_lambda:g}")
        c.drt_coeff, c.drt_sensitivity = self.drt_coeff.value(), self.drt_sens.isChecked()
        c.overlay, c.nyquist_view = self.chk_overlay.isChecked(), self.cmb_nyq.currentText()
        p = self.project.preset
        for k, s in self.pre.items():
            p[k] = s.value()
        p["palette"], p["legend_on"] = self.pre_pal.currentText(), self.pre_legend.isChecked()
        p["export_formats"] = [f for f, cb in self.img_checks.items() if cb.isChecked()]

    def _pull_all(self):
        self._pull_settings()
        self._pull_meta()

    def _on_settings_changed(self, which: str):
        if self._loading_form:
            return
        self._pull_settings()
        for s in self.project.datasets:
            has = {"kk": s.kk is not None, "ecm": bool(s.fits), "drt": s.drt is not None}[which]
            if has:
                s.stale.add(which)
        self._dirty()
        self._restyle()
        self._refresh_status()

    def _on_view_changed(self, *_):
        if self._loading_form:
            return
        self._pull_settings()
        self._dirty()
        self._refresh_plots()

    def _on_preset_changed(self, *_):
        if self._loading_form:
            return
        self._pull_settings()
        self._dirty()
        self._refresh_plots()

    def _pull_meta(self):
        s = self.current()
        if s is None or self._loading_form:
            return
        new = Metadata(**{k: e.text().strip() for k, e in self.meta_edits.items()})
        if new.to_dict() != s.meta.to_dict():
            s.meta = new
            self._dirty()

    def _apply_selection(self, all_: bool):
        cur = self.current()
        if cur is None or self._busy():
            return
        rows = []
        for tok in self.sel_rows.text().replace(";", ",").split(","):
            tok = tok.strip()
            if tok:
                if not tok.isdigit():
                    QMessageBox.warning(self, APP_NAME, f"행 번호를 해석하지 못했습니다: '{tok}'")
                    return
                rows.append(int(tok))
        if any(not w.value_ok() for w in (self.sel_fmin, self.sel_fmax) if w.text().strip()):
            QMessageBox.warning(self, APP_NAME, "주파수 값을 확인하세요.")
            return
        sel = Selection(self.sel_fmin.value(), self.sel_fmax.value(), rows)
        targets = self.checked() if all_ else [cur]
        for s in targets:
            if s.spectrum is None:
                continue
            use = Selection(sel.f_min, sel.f_max, rows if s is cur or not all_ else [])
            if use.to_dict() == s.selection.to_dict():
                continue
            s.selection = use
            s.validation = validate(s.spectrum, use)
            had = s.kk is not None or s.fits or s.drt is not None
            s.kk, s.fits, s.drt, s.stale = None, {}, None, set()
            self.log(f"{s.dataset_id}: 분석 범위 변경 → {use.to_dict()}" + (" — 이전 분석 결과는 범위가 달라 지웠습니다. 다시 실행하세요." if had else ""), "warn")
        if all_ and rows:
            self.log("행 제외는 현재 데이터셋에만 적용했습니다 (행 번호는 파일마다 의미가 다릅니다). 주파수 범위는 모두에 적용.", "warn")
        self._dirty()
        self._restyle()
        self._refresh_all()

    def _reset_selection(self):
        self.sel_fmin.set_value(None)
        self.sel_fmax.set_value(None)
        self.sel_rows.clear()
        self._apply_selection(False)

    # ------------------------------------------------------------------ 분석 실행
    def run_analysis(self, steps: list):
        if self._busy():
            return
        self._pull_all()
        states = self.checked()
        if not states:
            QMessageBox.information(self, APP_NAME, "체크된 데이터셋이 없습니다. 먼저 EIS 파일을 추가하세요.")
            return
        if "ecm" in steps and not self.project.settings.circuits:
            QMessageBox.information(self, APP_NAME, "③ 등가회로 탭에서 후보 회로를 하나 이상 체크하세요.")
            return
        if "ecm" in steps:
            for s in states:
                s.fits = {}
        self.worker = AnalysisWorker(states, steps, self.project.settings, self)
        self.worker.step_done.connect(self._on_step_done)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_all.connect(self._on_analysis_finished)
        self._running_steps = steps
        self.btn_run_all.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.log(f"분석 시작: {', '.join(steps)} · 데이터셋 {len(states)}개")
        self.worker.start()

    def cancel_analysis(self):
        if self._busy():
            self.worker.cancel()
            self.log("취소 요청 — 진행 중인 계산이 끝나면 멈춥니다.", "warn")

    def _on_progress(self, done: int, total: int, what: str):
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(done)
        self.progress_label.setText(what)

    def _state(self, did: str) -> Optional[DatasetState]:
        return next((s for s in self.project.datasets if s.dataset_id == did), None)

    def _on_step_done(self, did: str, step: str, res, error: str):
        s = self._state(did)
        if s is None:
            return
        if error:
            self.log(f"{did} · {step} 실패: {error.splitlines()[0]}", "error")
            self.log_view.appendPlainText(error)
            return
        if step == "kk":
            s.kk = res
            s.stale.discard("kk")
            self.log(f"{did} · Lin-KK: M = {res.M}, μ = {res.mu:.3f}, 잔차 RMS 실수 {res.rms_real_pct:.3g} % / 허수 {res.rms_imag_pct:.3g} %")
        elif step == "ecm":
            s.fits[res.circuit] = res
            s.stale.discard("ecm")
            self.log(f"{did} · {res.circuit}: 가중 SSR {res.ssr_weighted:.4g}, AICc {res.aicc:.2f}"
                     + (f"  ⚠ {len(res.flags)}건 표시" if res.flags else ""))
        else:
            s.drt = res
            s.stale.discard("drt")
            self.log(f"{did} · DRT: λ = {res.lambda_value:.3g} ({res.lambda_selection}), 피크 {len(res.peaks)}개")
            for fl in res.flags:
                self.log(f"{did} · DRT: {fl}", "warn")

    def _on_analysis_finished(self, cancelled: bool):
        self.btn_run_all.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.progress_label.setText("취소됨" if cancelled else "완료")
        self.log("분석 취소됨 — 끝난 단계의 결과만 남아 있습니다." if cancelled else "분석 완료", "warn" if cancelled else "info")
        for s in self.project.datasets:
            if s.selected_circuit and s.fits and s.selected_circuit not in s.fits:
                self.log(f"{s.dataset_id}: 확정했던 회로 {s.selected_circuit} 가 이번 후보에 없어 확정이 해제되었습니다.", "warn")
                s.selected_circuit = ""
        self._restyle()
        self._refresh_all()

    # ------------------------------------------------------------------ 회로 확정
    def _selected_cmp_circuit(self) -> Optional[str]:
        idx = self.cmp_view.selectionModel().selectedRows()
        df = self.cmp_model._df
        if not idx or "회로" not in df.columns:
            return None
        return str(df.iloc[idx[0].row()]["회로"])

    def _confirm_circuit(self, all_: bool = False):
        cs = self._selected_cmp_circuit()
        cur = self.current()
        if cs is None or cur is None:
            QMessageBox.information(self, APP_NAME, "비교표에서 회로를 먼저 고르세요.")
            return
        for s in (self.checked() if all_ else [cur]):
            if cs in s.fits:
                s.selected_circuit = cs
                self.log(f"{s.dataset_id}: 회로 확정 → {cs}")
            else:
                self.log(f"{s.dataset_id}: {cs} 피팅 결과가 없어 확정하지 못했습니다.", "warn")
        self._dirty()
        self._restyle()
        self._refresh_all()

    def _unconfirm_circuit(self):
        s = self.current()
        if s is not None and s.selected_circuit:
            s.selected_circuit = ""
            self._dirty()
            self._restyle()
            self._refresh_all()

    def _on_cmp_selected(self):
        s = self.current()
        cs = self._selected_cmp_circuit()
        if s is None or cs not in s.fits:
            return
        self._show_params(s.fits[cs])

    def _show_params(self, r):
        self.par_model.set_frame(pd.DataFrame([{
            "매개변수": p["name"], "값": p["value"], "단위": p["unit"], "표준오차": p["stderr"], "상대오차 %": p["rel_stderr_pct"],
            "95% 하한": p["ci95_low"], "95% 상한": p["ci95_high"], "초기값": p["initial"], "하한": p["lower"], "상한": p["upper"],
            "표시": p["flags"]} for p in r.params]),
            highlight={"*": lambda row: "#fdebd0" if row["표시"] else None})
        self.par_view.resizeColumnsToContents()

    # ------------------------------------------------------------------ 화면 갱신
    def _refresh_all(self):
        s = self.current()
        self._loading_form = True
        for k, e in self.meta_edits.items():
            e.setText(getattr(s.meta, k) if s else "")
        if s is not None:
            self.sel_fmin.set_value(s.selection.f_min)
            self.sel_fmax.set_value(s.selection.f_max)
            self.sel_rows.setText(", ".join(map(str, s.selection.excluded_rows)))
        self._loading_form = False
        # 검증 / 원본 표
        if s is None or s.spectrum is None:
            self.val_view.setHtml("<p style='color:#667'>왼쪽 '파일 추가…' 또는 끌어다 놓기로 EIS 텍스트 파일(freq / Re(Z) / −Im(Z))을 넣으세요.</p>")
            self.raw_model.set_frame(pd.DataFrame())
        else:
            color = {"info": "#222", "warn": "#b9770e", "error": "#c0392b"}
            html = [f"<h3>{escape(s.dataset_id)}</h3><p style='color:#667'>{escape(s.source_path)}</p><ul>"]
            for lvl, msg in s.validation["items"]:
                html.append(f"<li style='color:{color[lvl]}'>{'⚠ ' if lvl != 'info' else ''}{escape(msg)}</li>")
            html.append("</ul><p style='color:#667'>표시된 항목은 '확인해 볼 점' 이며, 앱은 어떤 점도 자동으로 제거·평활화하지 않습니다.</p>")
            self.val_view.setHtml("".join(html))
            self.raw_model.set_frame(raw_table(s.spectrum, s.selection),
                                     highlight={"*": lambda row: "#f5b7b1" if not row["included"] else "#fdebd0" if row["outlier_candidate"] else None})
        # Lin-KK
        if s is None or s.kk is None:
            self.kk_text.setHtml("<p style='color:#667'>아직 계산하지 않았습니다 (not calculated).</p>")
        else:
            k = s.kk
            html = [f"<b>{k.method}</b><br>설정: c = {k.settings['c'] if k.settings['c'] is not None else '사용 안 함(M 직접 지정)'}, max_M = {k.settings['max_M']}, fit = {k.settings['fit_type']}, "
                    f"직렬 C = {'사용' if k.settings['add_cap'] else '미사용'}<br>"
                    f"주파수 {k.settings['f_min_Hz']:.4g} – {k.settings['f_max_Hz']:.4g} Hz, {k.settings['n_points']}점<br><br>",
                    f"RC 요소 수 M = <b>{k.M}</b>, μ = <b>{k.mu:.3f}</b><br>",
                    f"잔차 (|Z| 대비): 실수부 RMS {k.rms_real_pct:.3g} %, 최대 {k.max_real_pct:.3g} %<br>"
                    f"허수부 RMS {k.rms_imag_pct:.3g} %, 최대 {k.max_imag_pct:.3g} %<br>",
                    "잔차가 큰 주파수: " + ", ".join(f"{f:.4g} Hz ({m:.2g} %)" for f, m in k.worst) + "<br>"]
            html += [f"<p style='color:#b9770e'>⚠ {escape(n)}</p>" for n in k.notes]
            if "kk" in s.stale:
                html.append("<p style='color:#b9770e'>⚠ 설정이 바뀌었습니다 — 이 결과는 이전 설정 기준입니다.</p>")
            html.append("<p style='color:#667'>잔차 = (Z_측정 − Z_LinKK)/|Z_측정|. 이 검사를 통과해도 선형성·정상성·인과성이 모두 증명되는 것은 "
                        "아닙니다. 스펙트럼 1개로는 'KK 를 만족하는 모델로 재현되는 정도' 만 볼 수 있고, 나머지는 진폭 변경·반복 측정 같은 "
                        "추가 측정이 필요합니다. 잔차 크기에 대한 합격 기준은 앱이 정하지 않습니다.</p>")
            self.kk_text.setHtml("".join(html))
        # 등가회로
        if s is None or not s.fits:
            self.cmp_model.set_frame(pd.DataFrame())
            self.par_model.set_frame(pd.DataFrame())
        else:
            rows = sorted(s.fits.values(), key=lambda r: (not np.isfinite(r.aicc), r.aicc))
            df = pd.DataFrame([{"회로": r.circuit, "확정": r.circuit == s.selected_circuit, "매개변수 수": r.n_params,
                                "가중 SSR": r.ssr_weighted, "RMSE Re (Ω)": r.rmse_real_Ohm, "RMSE Im (Ω)": r.rmse_imag_Ohm,
                                "상대 RMSE %": r.rel_rmse_pct, "AICc": r.aicc, "BIC": r.bic, "수렴": r.converged,
                                "최적 도달/시도": f"{r.n_starts_near_best}/{r.n_starts}", "표시": " | ".join(r.flags)} for r in rows])
            self.cmp_model.set_frame(df, highlight={"*": lambda row: "#d5f5e3" if row["확정"] else "#fdebd0" if row["표시"] else None})
            self.cmp_view.resizeColumnsToContents()
            shown, _ = shown_fit(s)
            self._show_params(shown)
        self._refresh_status()
        # DRT
        if s is None or s.drt is None:
            self.drt_text.setHtml("<p style='color:#667'>아직 계산하지 않았습니다 (not calculated).</p>")
            self.peak_model.set_frame(pd.DataFrame())
        else:
            d = s.drt
            html = [f"<b>{d.software}</b><br>{d.model_text}<br><br>",
                    f"λ = <b>{d.lambda_value:.4g}</b> ({d.lambda_selection})<br>",
                    f"입력 {min(d.f):.4g} – {max(d.f):.4g} Hz ({len(d.f)}점)<br>τ 격자 {min(d.tau):.3g} – {max(d.tau):.3g} s ({len(d.tau)}점)<br>",
                    f"R∞ = {d.R_inf:.5g} Ω, L = {d.L:.4g} H<br>∫γ dlnτ = {d.r_pol_total:.5g} Ω<br>",
                    f"재구성 잔차 RMS (|Z| 대비): 실수부 {np.sqrt(np.mean(np.square(d.res_real_pct))):.3g} %, "
                    f"허수부 {np.sqrt(np.mean(np.square(d.res_imag_pct))):.3g} %<br>"]
            html += [f"<p style='color:#b9770e'>⚠ {escape(x)}</p>" for x in d.flags]
            if "drt" in s.stale:
                html.append("<p style='color:#b9770e'>⚠ 설정이 바뀌었습니다 — 이 결과는 이전 설정 기준입니다.</p>")
            html.append("<p style='color:#667'>피크를 특정 반응에 자동으로 대응시키지 않으며, 피크 개수로 회로를 정하지 않습니다. "
                        "한 가지 λ 설정만으로 결론을 내리지 마세요.</p>")
            self.drt_text.setHtml("".join(html))
            self.peak_model.set_frame(pd.DataFrame([{
                "τ_peak (s)": p["tau_peak_s"], "f_peak (Hz)": p["f_peak_Hz"], "높이 γ (Ω)": p["height_Ohm"],
                "적분 τ 하한 (s)": p["int_tau_low_s"], "적분 τ 상한 (s)": p["int_tau_high_s"], "∫γ dlnτ (Ω)": p["area_Ohm"],
                "안정성": p["stability"], "비고": p["note"]} for p in d.peaks]),
                highlight={"*": lambda row: None if row["안정성"] == "안정" else "#fdebd0"})
            self.peak_view.resizeColumnsToContents()
        self._refresh_plots()

    def _refresh_status(self):
        s = self.current()
        if s is None or not s.fits:
            self.ecm_status.setText("후보 회로를 체크하고 '후보 피팅 실행' 을 누르세요. 회로를 확정하기 전의 결과는 모두 '후보 피팅' 으로 표시됩니다.")
            return
        shown, confirmed = shown_fit(s)
        msg = (f"<b>확정 회로: {shown.circuit}</b>  ({shown.topology})" if confirmed else
               f"<b style='color:#b9770e'>미확정 — 후보 피팅</b>. 그래프에는 AICc 가 가장 낮은 {shown.circuit} 를 임시로 표시합니다. "
               "AICc 하나로 정하지 말고 잔차 구조·매개변수 불확도·경계 도달을 함께 본 뒤 직접 확정하세요.")
        if "ecm" in s.stale:
            msg += "  <span style='color:#b9770e'>⚠ 설정이 바뀌었습니다 — 표는 이전 설정 기준입니다.</span>"
        self.ecm_status.setText(msg)

    def _specs(self, states: list, kinds: list) -> dict:
        try:
            return {g.kind: g for g in build_graphs(states, self.project.settings, self.project.preset, kinds)}
        except Exception as e:
            self.log(f"그래프 구성 실패: {e}", "error")
            return {}

    def _view_states(self) -> list:
        """분석 탭 미리보기 대상: 겹치기면 체크한 것 전부, 아니면 현재 데이터셋."""
        cur = self.current()
        if self.project.settings.overlay and len(self.checked()) > 1:
            return self.checked()
        return [cur] if cur is not None and cur.spectrum is not None else []

    def _refresh_plots(self):
        if not hasattr(self, "p_export"):
            return
        states, preset = self._view_states(), self.project.preset
        tab = self.tabs.currentIndex()

        def show(panel: PlotPanel, spec, empty: str):
            panel.draw_spec(spec, preset) if spec is not None else panel.clear(empty)

        if tab == 0:
            cur = self.current()
            sp = self._specs([cur], ["drt_nyquist"]) if cur is not None and cur.spectrum is not None else {}
            g = sp.get("drt_nyquist")
            if g is not None:        # 원본만 보여 준다
                g.curves = g.curves[:1]
                g.title = f"{cur.dataset_id} — Nyquist (raw)"
            show(self.p_raw_nyq, g, "EIS 파일을 추가하면 원본 Nyquist 가 표시됩니다.")
        elif tab == 1:
            show(self.p_kk, self._specs(states, ["kk_resid"]).get("kk_resid"), "Lin-KK 를 실행하면 잔차가 표시됩니다.")
        elif tab == 2:
            sp = self._specs(states, list(self.p_ecm))
            for k, p in self.p_ecm.items():
                show(p, sp.get(k), "후보 피팅을 실행하면 표시됩니다.")
        elif tab == 3:
            sp = self._specs(states, list(self.p_drt))
            for k, p in self.p_drt.items():
                show(p, sp.get(k) if any(s.drt is not None for s in states) else None, "DRT 를 실행하면 표시됩니다.")
            self._draw_sensitivity()
        else:
            it = self.kind_list.currentItem()
            kind = it.data(Qt.UserRole) if it is not None else "nyquist"
            targets = self.checked()
            if not self.project.settings.overlay:
                cur = self.current()
                targets = [cur] if cur in targets else targets[:1]
            show(self.p_export, self._specs(targets, [kind]).get(kind), "이 그래프에 필요한 분석 결과가 아직 없습니다.")
            self._update_out_status()

    def _draw_sensitivity(self):
        s = self.current()
        p = self.p_drt_sens
        if s is None or s.drt is None or not s.drt.sensitivity:
            p.clear("λ 민감도를 켜고 DRT 를 실행하면 표시됩니다.")
            return
        p.fig.clear()
        ax = p.fig.add_subplot(111)
        d = s.drt
        for sv, ls in zip(d.sensitivity, ("--", ":", "-.")):
            ax.plot(sv["tau"], sv["gamma"], ls=ls, lw=1.2, label=f"λ = {sv['lambda']:.3g}")
        ax.plot(d.tau, d.gamma, color="#0072B2", lw=2, label=f"λ = {d.lambda_value:.3g} (기준)")
        ax.axvspan(d.tau_window[0], d.tau_window[1], color="#eee", zorder=0)
        ax.set_xscale("log")
        fix_log_ticks(ax.xaxis)
        ax.set_xlabel("τ (s)")
        ax.set_ylabel("γ(ln τ) (Ω)")
        ax.legend(frameon=False, fontsize=9)
        ax.set_title(f"{s.dataset_id} — λ 민감도   [미리보기]", fontsize=10, color="#555")
        p.canvas.draw_idle()
        p.note.setText("회색 영역 = 측정 주파수에 대응하는 τ 범위. λ 를 바꿔도 위치가 유지되는 피크만 '안정' 으로 표시합니다. (이 그래프는 앱 안 확인용)")
        p.has_data = True
        p.stack.show_content(True)

    # ------------------------------------------------------------------ 내보내기
    def _export_kinds(self) -> list:
        return [self.kind_list.item(i).data(Qt.UserRole) for i in range(self.kind_list.count())
                if self.kind_list.item(i).checkState() == Qt.Checked]

    def _planned_graphs(self) -> list:
        return build_graphs(self.checked(), self.project.settings, self.project.preset, self._export_kinds())

    def _update_out_status(self):
        try:
            n = len(self._planned_graphs())
        except Exception:
            n = 0
        stale = [s.dataset_id for s in self.checked() if s.stale]
        msg = f"만들 그래프 {n}개 → {self.project.out_dir()}"
        if stale:
            msg += f"<br><span style='color:#b9770e'>⚠ 설정 변경 후 다시 계산하지 않은 데이터셋: {', '.join(stale)}</span>"
        self.out_status.setText(msg)

    def export_tables(self):
        self._pull_all()
        states = self.checked()
        if not states:
            QMessageBox.information(self, APP_NAME, "체크된 데이터셋이 없습니다.")
            return
        try:
            made = export_all(states, self.project.settings, self.project.out_dir(), self.project.preset)
        except PermissionError as e:
            QMessageBox.warning(self, APP_NAME, f"파일을 쓸 수 없습니다 (Excel 에서 열려 있나요?)\n{e}")
            return
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"내보내기 실패: {e}")
            return
        self.log(f"표 내보내기 완료: {made['xlsx']} 외 {len(made) - 1}개 파일")
        self._update_out_status()

    def generate_origin(self):
        if self.origin_worker is not None and self.origin_worker.isRunning():
            return
        self._pull_all()
        graphs = self._planned_graphs()
        if not graphs:
            QMessageBox.information(self, APP_NAME, "만들 그래프가 없습니다. 데이터셋과 그래프 종류를 체크하세요.")
            return
        job = {"out_dir": str(self.project.out_dir()), "project_name": "EIS_graphs.opju", "per_graph_projects": False,
               "preset": self.project.preset, "graphs": [g.to_dict() for g in graphs]}
        self.origin_worker = OriginWorker(job, timeout_s=120 + 40 * len(graphs), parent=self)
        self.origin_worker.event.connect(self._on_origin_event)
        self.origin_worker.finished_job.connect(self._on_origin_finished)
        self.btn_origin.setEnabled(False)
        self.btn_origin_cancel.setEnabled(True)
        self.log(f"Origin 작업 시작: 그래프 {len(graphs)}개 (새 Origin instance 를 따로 띄웁니다)")
        self.origin_worker.start()

    def _on_origin_event(self, ev: dict):
        e = ev.get("event")
        if e == "graph_done":
            self.log(f"Origin: {ev.get('graph')} 완료 (plot {ev.get('plots')}개)")
        elif e == "warning":
            self.log(f"Origin: {ev.get('msg')}", "warn")
        elif e == "labtalk_failed":
            self.log(f"Origin LabTalk 실패: {ev.get('script')}", "warn")
        elif e == "error":
            self.log(f"Origin 오류: {ev.get('msg')}", "error")
        elif e == "progress":
            self.progress.setMaximum(max(ev.get("total", 1), 1))
            self.progress.setValue(ev.get("done", 0))

    def _on_origin_finished(self, r: dict):
        self.btn_origin.setEnabled(True)
        self.btn_origin_cancel.setEnabled(False)
        if r.get("ok"):
            v = r.get("verify", {})
            self.log(f"Origin 프로젝트 저장: {r.get('project')}  (다시 열어 검증: page {len(v.get('pages', {}))}개, plot 수 일치 = {v.get('match')})")
            if r.get("failed_labtalk"):
                self.log(f"일부 서식 명령 {len(r['failed_labtalk'])}건이 적용되지 않았습니다 (origin_log.txt 참조).", "warn")
        else:
            self.log(f"Origin 작업 실패: {r.get('error')}", "error")
            QMessageBox.warning(self, APP_NAME, f"Origin 프로젝트를 만들지 못했습니다.\n{r.get('error')}")
        self._update_out_status()

    def cancel_origin(self):
        if self.origin_worker is not None and self.origin_worker.isRunning():
            self.origin_worker.cancel()

    def open_output_dir(self):
        d = self.project.out_dir()
        d.mkdir(parents=True, exist_ok=True)
        os.startfile(str(d))


def run_app(argv: list) -> int:
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    w = MainWindow()
    w.show()
    for p in argv[1:]:
        if Path(p).is_file():
            w.import_paths([p])
    return app.exec()
