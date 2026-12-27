"""합성 데이터로 전체 흐름(파싱 → KK → 회로 → DRT → 그래프 명세 → 표 내보내기)을 한 번에 확인."""
import numpy as np
import pandas as pd

from eisstudio import parsers
from eisstudio.analysis import drt, ecm, kk
from eisstudio.analysis.export import export_all
from eisstudio.analysis.validate import analysis_arrays, validate
from eisstudio.origin.spec import GRAPH_KINDS, build_graphs
from eisstudio.projects.store import DatasetState, Project, Settings


def make_file(tmp_path, name="cell_A.txt"):
    f = np.logspace(5, -1, 49)
    z = ecm.Circuit("L0-R0-p(R1,CPE1)-p(R2,CPE2)").z(f, [2e-7, 0.06, 0.1, 0.5, 0.85, 0.2, 8.0, 0.9])
    lines = ["freq/Hz\tRe(Z)/Ohm\t-Im(Z)/Ohm\t"] + [f"{a:.7E}\t{b.real:.7E}\t{-b.imag:.7E}" for a, b in zip(f, z)]
    p = tmp_path / name
    p.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")
    return p


def test_full_pipeline(tmp_path):
    cfg = Settings()
    cfg.circuits = ["L0-R0-p(R1,CPE1)", "L0-R0-p(R1,CPE1)-p(R2,CPE2)"]
    cfg.n_starts = 6
    states = []
    for name in ("cell_A.txt", "cell_B.txt"):
        p = make_file(tmp_path, name)
        sp = parsers.load(p)[0]
        st = DatasetState(sp.dataset_id, str(p))
        st.spectrum, st.validation = sp, validate(sp, st.selection)
        f, z, _ = analysis_arrays(sp, st.selection)
        st.kk = kk.run_linkk(f, z, None, 20, "complex", True)
        for cs in cfg.circuits:
            st.fits[cs] = ecm.fit(cs, f, z, cfg.weighting, cfg.n_starts)
        st.drt = drt.run_drt(f, z, cfg.to_dict())
        states.append(st)
    # 정답 회로가 AICc 로 더 낮게 나오고, 잔차가 사실상 0
    a = states[0]
    assert a.fits[cfg.circuits[1]].aicc < a.fits[cfg.circuits[0]].aicc
    assert a.fits[cfg.circuits[1]].rel_rmse_pct < 1e-3
    assert a.kk.rms_real_pct < 1 and a.kk.rms_imag_pct < 1
    # 그래프 명세: 겹치기 / 개별
    proj = Project(datasets=states, settings=cfg)
    over = build_graphs(states, cfg, proj.preset)
    assert {g.kind for g in over} == set(GRAPH_KINDS)
    nyq = next(g for g in over if g.kind == "nyquist")
    assert len(nyq.curves) == 6 and nyq.equal_aspect            # 데이터셋당 exp / fit / fit@measured
    assert (nyq.x_range[1] - nyq.x_range[0]) == (nyq.y_range[1] - nyq.y_range[0])
    assert any("candidate" in c.label for c in nyq.curves)      # 확정 전에는 후보 표시
    a.selected_circuit = cfg.circuits[1]
    cfg.overlay = False
    single = build_graphs(states, cfg, proj.preset, ["nyquist"])
    assert len(single) == 2 and not any("candidate" in c.label for c in single[0].curves)
    assert all(np.isfinite(v) for g in over for c in g.curves for v in c.x + c.y)
    # 표
    made = export_all(states, cfg, tmp_path / "out", proj.preset)
    sheets = pd.read_excel(made["xlsx"], sheet_name=None)
    for name in ("Raw_Data", "ECM_Fit_At_Measured_Freq", "ECM_Fit_Dense", "ECM_Parameters", "Model_Comparison", "DRT",
                 "DRT_Reconstruction", "DRT_Peaks"):
        assert name in sheets and len(sheets[name]) > 0, name
    assert set(sheets["Raw_Data"].columns) >= {"dataset_id", "original_row", "f_Hz", "Zreal_Ohm", "Zimag_Ohm", "minus_Zimag_Ohm",
                                               "Zmod_Ohm", "phase_deg", "included", "exclusion_reason"}
    assert "확인 필요" in (tmp_path / "out" / "analysis_summary.md").read_text(encoding="utf-8")
    # 프로젝트 저장/복원
    proj.save(tmp_path / "p.eisproj")
    back = Project.load(tmp_path / "p.eisproj")
    assert back.datasets[0].selected_circuit == cfg.circuits[1] and back.settings.circuits == cfg.circuits
