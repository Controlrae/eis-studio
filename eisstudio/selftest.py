"""자가 점검:  python eisstudio_app.py --selftest <출력폴더> <EIS 파일> [--with-origin]

창을 띄우지 않고 불러오기 → Lin-KK → 회로 피팅 1개 → DRT → 표 내보내기까지 실행하고
결과를 <출력폴더>/selftest.json 에 쓴다. 설치한 라이브러리가 모두 동작하는지 확인하는 용도.
--with-origin 을 붙이면 Origin 그래프 1개도 만든다 (Origin 이 설치된 PC 에서만).
"""
from __future__ import annotations

import json
import traceback
from pathlib import Path


def run(out_dir: str, path: str, with_origin: bool = False) -> int:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    res: dict = {"steps": {}, "ok": False}

    def step(name, fn):
        try:
            res["steps"][name] = fn()
            return True
        except Exception as e:
            res["steps"][name] = f"FAILED: {e}\n{traceback.format_exc(limit=4)}"
            return False

    try:
        from . import parsers
        from .analysis import drt, ecm, kk
        from .analysis.export import export_all
        from .analysis.validate import analysis_arrays, validate
        from .origin.runner import run_job
        from .origin.spec import build_graphs
        from .projects.store import DatasetState, Project, Settings
        sp = parsers.load(path)[0]
        st = DatasetState(sp.dataset_id, path)
        st.spectrum, st.validation = sp, validate(sp, st.selection)
        f, z, _ = analysis_arrays(sp, st.selection)
        cfg = Settings()
        cfg.circuits = ["L0-R0-p(R1,CPE1)-CPE2"]
        cfg.n_starts = 6
        res["steps"]["load"] = f"{sp.n} points"
        ok = True

        def do_kk():
            st.kk = kk.run_linkk(f, z, None, 20, "complex", True)
            return f"M={st.kk.M} rms={st.kk.rms_real_pct:.3g}/{st.kk.rms_imag_pct:.3g} %"

        def do_ecm():
            r = ecm.fit(cfg.circuits[0], f, z, cfg.weighting, cfg.n_starts)
            st.fits[r.circuit] = r
            return f"SSR={r.ssr_weighted:.4g}"

        def do_drt():
            st.drt = drt.run_drt(f, z, cfg.to_dict())
            return f"{st.drt.software}, lambda={st.drt.lambda_value:.3g}, peaks={len(st.drt.peaks)}"

        def do_export():
            return sorted(export_all([st], cfg, out, Project().preset))

        def do_origin():
            g = build_graphs([st], cfg, Project().preset, ["nyquist"])
            r = run_job({"out_dir": str(out), "project_name": "selftest.opju", "per_graph_projects": False,
                         "preset": Project().preset, "graphs": [x.to_dict() for x in g]}, timeout_s=240)
            if not r.get("ok"):
                raise RuntimeError(r.get("error"))
            return f"{r.get('project')} verify={r.get('verify', {}).get('match')}"

        steps = [("linkk", do_kk), ("ecm", do_ecm), ("drt", do_drt), ("export", do_export)]
        if with_origin:
            steps.append(("origin", do_origin))
        for name, fn in steps:
            ok = step(name, fn) and ok
        res["ok"] = ok
    except Exception as e:
        res["error"] = f"{e}\n{traceback.format_exc(limit=6)}"
    (out / "selftest.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if res["ok"] else 5
