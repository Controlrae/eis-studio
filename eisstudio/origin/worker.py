"""Origin COM worker — GUI 와 분리된 별도 프로세스에서 실행된다.

    python -m eisstudio.origin.worker <job.json>

job.json: {"out_dir", "project_name", "preset", "graphs":[GraphSpec dict...], "mode": "build"|"smoke",
           "per_graph_projects": bool, "visible": bool}
진행 상황은 stdout 에 JSON 한 줄씩 출력하고, 최종 결과는 out_dir/result.json 에 쓴다.

Origin 2020 (9.7.0.185) 에서 실측 확인한 COM 메서드 / LabTalk 만 사용한다:
  Application.Execute, LTVar, LTStr, NewProject, Save, Load, Exit, FindWorksheet, FindGraphLayer,
  Worksheet.Columns, Column.SetData/LongName/Units/Comments, GraphLayer.DataPlots.Count
  LabTalk: newbook, wks.ncols, wks.colN.type, win -t plot, plotxy, layer.*, xb/yl/legend 객체,
           set <range> -c/-w/-k/-z/-d, expGraph(tr1.unit/tr1.width), doc -e P
항상 새 Origin instance 를 띄우고(Origin.Application), 사용자가 열어 둔 Origin 창에는 붙지 않는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

T0 = time.time()


def emit(event: str, **kw) -> None:
    kw.update(event=event, t=round(time.time() - T0, 2))
    try:
        sys.stdout.write(json.dumps(kw, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    except Exception:       # 창 모드 exe 에서 stdout 이 없을 수 있다 — 결과는 result.json 으로 전달된다
        pass


def origin_pids() -> set[int]:
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Origin64.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=20, creationflags=0x08000000).stdout
        return {int(l.split('","')[1]) for l in out.splitlines() if l.startswith('"Origin')}
    except Exception:
        return set()


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def lt_quote(s: str) -> str:
    """LabTalk 문자열 리터럴 안에 넣을 수 있게 큰따옴표를 작은따옴표로 바꾼다."""
    return str(s).replace('"', "'")


class Origin:
    def __init__(self, visible: bool = False):
        import win32com.client
        before = origin_pids()
        self.app = win32com.client.Dispatch("Origin.Application")   # 항상 새 instance
        self.pid = next(iter(origin_pids() - before), None)
        emit("origin_started", pid=self.pid)
        if visible:
            self.app.Execute("doc -mc 1;")
        self.failed: list[str] = []
        self.version = self.app.LTVar("@V")

    def lt(self, script: str, required: bool = False) -> bool:
        ok = bool(self.app.Execute(script))
        if not ok:
            self.failed.append(script)
            emit("labtalk_failed", script=script[:300])
            if required:
                raise RuntimeError(f"LabTalk 실패: {script[:200]}")
        return ok

    def num(self, expr: str) -> float:
        self.app.Execute(f"double __v = {expr};")
        return float(self.app.LTVar("__v"))

    def active(self) -> str:
        return str(self.app.LTStr("%H"))

    def new_project(self) -> None:
        self.app.Execute("doc -s;")     # '저장하시겠습니까' 방지
        self.app.NewProject()

    def close(self) -> None:
        try:
            self.app.Execute("doc -s;")
            self.app.Exit()
        except Exception:
            pass


def legend_font_pt(p: dict, n_entries: int) -> float:
    """범례가 레이어 높이의 90 % 를 넘지 않도록 글자 크기를 줄인다 (legend_auto_shrink 가 켜져 있을 때만)."""
    from .preset import UNIT_TO_INCH
    pt = float(p["legend_pt"])
    if not p.get("legend_auto_shrink", True) or n_entries <= 0 or p.get("layer_unit") not in UNIT_TO_INCH:
        return pt
    layer_h_pt = p["layer_height"] * UNIT_TO_INCH[p["layer_unit"]] * 72.0
    return round(max(6.0, min(pt, 0.9 * layer_h_pt / (n_entries * 1.3))), 1)


def _pos(lo: float, hi: float, frac: float, log) -> float:
    """축 위 상대 위치(0~1) → 축 좌표. log 축이면 기하 보간."""
    if log and lo > 0 and hi > 0:
        return lo * (hi / lo) ** frac
    return lo + frac * (hi - lo)


def build_graph(o: Origin, g: dict, p: dict, out_dir: Path, export: bool) -> dict:
    """그래프 1개 = 워크북 1개 + graph page 1개. 반환: 생성물 정보."""
    curves = g["curves"]
    n = len(curves)
    emit("graph_start", graph=g["id"], curves=n)
    # --- 워크북: curve 마다 (X, Y[, yErr]) 열을 동적으로 만든다
    o.lt("newbook;", required=True)      # 짧은 이름은 Origin 이 자동 부여 (그래프 이름과 충돌 방지)
    book = o.active()
    layout = []       # curve 별 (xcol, ycol) 1-based
    col = 0
    for c in curves:
        x, y = col + 1, col + 2
        col += 3 if c.get("yerr") else 2
        layout.append((x, y))
    o.lt(f"win -a {book}; wks.ncols = {col};", required=True)
    emit("stage", graph=g["id"], stage="workbook", book=book, cols=col)
    wks = o.app.FindWorksheet(f"[{book}]1")
    if wks is None or wks.Cols < col:
        raise RuntimeError("워크시트 열 생성 실패")
    cols = wks.Columns
    types = []
    for c, (xc, yc) in zip(curves, layout):
        if len(c["x"]) != len(c["y"]):
            raise RuntimeError(f"{c['label']}: X/Y 길이 불일치")
        cx, cy = cols(xc - 1), cols(yc - 1)
        cx.SetData([float(v) for v in c["x"]])
        cy.SetData([float(v) for v in c["y"]])
        cx.LongName = c.get("x_name") or g["xlabel"]
        cy.LongName = c.get("y_name") or c["label"]
        cx.Comments = c.get("comment", "")
        cy.Comments = c.get("comment", "")
        types += [f"wks.col{xc}.type = 4;", f"wks.col{yc}.type = 1;"]
        if c.get("yerr"):
            ce = cols(yc)
            ce.SetData([float("nan") if v is None else float(v) for v in c["yerr"]])
            ce.LongName = "SD"
            types.append(f"wks.col{yc + 1}.type = 3;")
    o.lt(f"win -a {book}; " + " ".join(types))
    o.lt(f'win -a {book}; page.longname$ = "{lt_quote(g["title"])}"; wks.name$ = "Data";')
    emit("stage", graph=g["id"], stage="data_written")
    # --- 그래프
    template = p.get("template") or "line"
    if p.get("template") and not Path(p["template"]).exists():
        emit("warning", msg=f"템플릿 파일 없음: {p['template']} → 내장 line 템플릿 사용")
        template = "line"
    gname_req = g["id"][:24]
    if o.num(f"exist({gname_req})") != 0:      # 같은 이름의 창이 있으면 Origin 자동 이름 사용 (이름 충돌 대화상자 방지)
        gname_req = ""
    o.lt(f'win -t plot "{template}" {gname_req};', required=True)
    gname = o.active()
    plot_code = {"line": 200, "symbol": 201, "line+symbol": 202}
    for c, (xc, yc) in zip(curves, layout):
        o.lt(f"plotxy iy:=[{book}]1!({xc},{yc}) plot:={plot_code.get(c.get('mode'), 200)} ogl:=[{gname}]1!;", required=True)
    o.lt(f"win -a {gname};", required=True)
    o.lt(f'page.longname$ = "{lt_quote(g["title"])}";')
    emit("stage", graph=g["id"], stage="plots_added", page=gname)
    # 페이지 / 레이어
    from .preset import UNIT_TO_INCH, LAYER_UNIT_CODE, SYMBOLS
    k = UNIT_TO_INCH.get(p["page_unit"], 1 / 25.4)
    o.lt(f"page.width = {p['page_width'] * k:.6f} * page.resx; page.height = {p['page_height'] * k:.6f} * page.resy;")
    o.lt(f"layer.unit = {LAYER_UNIT_CODE.get(p['layer_unit'], 4)}; layer.left = {p['layer_left']}; layer.top = {p['layer_top']}; "
         f"layer.width = {p['layer_width']}; layer.height = {p['layer_height']};")
    # 축
    for ax, rng, log in (("x", g.get("x_range"), g.get("x_log")), ("y", g.get("y_range"), g.get("y_log"))):
        o.lt(f"layer.{ax}.type = {2 if log else 1};")
        if rng:
            lo, hi, inc = rng
            if log and lo <= 0:
                emit("warning", msg=f"{ax} 축 log 스케일인데 최솟값 ≤ 0 → Origin 자동 범위 사용")
            else:
                import math
                step = ""
                if inc and not log:
                    step = f" layer.{ax}.inc = {inc};"
                elif log and math.log10(hi / lo) > 6:
                    step = f" layer.{ax}.inc = 2;"         # decade 가 많으면 눈금 글자가 겹치므로 2 decade 간격
                o.lt(f"layer.{ax}.from = {lo}; layer.{ax}.to = {hi};" + step)
        tick = (1 | 4) if p.get("tick_direction") == "in" else (2 | 8)
        o.lt(f"layer.{ax}.minorTicks = {int(p.get('minor_ticks', 1))}; layer.{ax}.ticks = {tick}; "
             f"layer.{ax}.tickLength = {p.get('tick_length', 8)}; layer.{ax}.thickness = {p.get('axis_line_width', 2)};")
        o.lt(f"layer.{ax}.label.pt = {p['tick_label_pt']}; layer.{ax}.label.font = font({p['font']});")
        o.lt(f"layer.{ax}.showGrids = {1 if p.get('grid') else 0};")
        if p.get("frame", True):
            o.lt(f"layer.{ax}.opposite = 1; layer.{ax}.showAxes = 3; layer.{ax}2.ticks = 0;")
        else:
            o.lt(f"layer.{ax}.opposite = 0; layer.{ax}.showAxes = 1;")
    # 축 제목
    o.lt(f'xb.text$ = "{lt_quote(g["xlabel"])}"; xb.fsize = {p["axis_title_pt"]}; xb.font = font({p["font"]});')
    o.lt(f'yl.text$ = "{lt_quote(g["ylabel"])}"; yl.fsize = {p["axis_title_pt"]}; yl.font = font({p["font"]});')
    # 곡선 서식
    sym = SYMBOLS.get(p.get("symbol"), 2)
    shape = {"square": 1, "circle": 2, "triangle": 3, "down_triangle": 4, "diamond": 5}
    for i, c in enumerate(curves, start=1):
        r, gg, b = hex_to_rgb(c.get("color", "#000000"))
        cmd = f"range __p = [{gname}]1!{i}; set __p -c color({r},{gg},{b}); set __p -w {int(round(p['line_width'] * 500))};"
        if c.get("dash"):
            cmd += " set __p -d 1;"
        if c.get("mode") in ("symbol", "line+symbol"):
            cmd += (f" set __p -k {shape.get(c.get('symbol'), sym or 2)}; set __p -z {p['symbol_size'] * float(c.get('size_scale', 1.0)):g};"
                    f" set __p -cf color({r},{gg},{b});")
            if c.get("open_symbol"):
                cmd += " set __p -kf 1;"            # 속이 빈 기호
        o.lt(cmd)
    emit("stage", graph=g["id"], stage="formatted")
    # 범례
    x1, x2, y1, y2 = (o.num("layer.x.from"), o.num("layer.x.to"), o.num("layer.y.from"), o.num("layer.y.to"))
    if p.get("legend_on", True):
        o.lt("legend -r;")
        text = p.get("legend_text") or "\n".join(f"\\l({i}) {lt_quote(c['label'])}" for i, c in enumerate(curves, start=1) if c.get("legend", True))
        o.lt(f'legend.text$ = "{text}";')
        n_leg = sum(1 for c in curves if c.get("legend", True))
        leg_pt = legend_font_pt(p, n_leg)
        if leg_pt < p["legend_pt"]:
            emit("warning", msg=f"{g['id']}: 범례 항목 {n_leg}개 — 글자 크기를 {p['legend_pt']:g} → {leg_pt:.1f} pt 로 자동 축소")
        o.lt(f"legend.fsize = {leg_pt}; legend.font = font({p['font']}); legend.background = {1 if p.get('legend_frame') else 0};")
        lx, ly = g.get("legend_pos") or (p.get("legend_x", 0.7), p.get("legend_y", 0.25))
        o.lt(f"legend.x = {_pos(x1, x2, lx, g.get('x_log'))}; legend.y = {_pos(y1, y2, ly, g.get('y_log'))};")
        # 실측: 범례에 넣지 않은 plot 이 있으면 Origin 이 렌더링 때 한 줄을 덧붙인다.
        # 페이지의 범례 자동 갱신을 꺼 두면 지정한 텍스트 그대로 그려진다.
        try:
            o.app.GraphPages(gname).LegendsAutoUpdate = False
        except Exception as e:
            emit("warning", msg=f"범례 자동 갱신 끄기 실패: {e}")
    else:
        o.lt("label -r legend;")
    # 제목
    if p.get("title_on") and g.get("title"):
        o.lt(f'label -n gtitle "{lt_quote(g["title"])}"; gtitle.fsize = {p["title_pt"]}; gtitle.font = font({p["font"]});')
        o.lt(f"gtitle.x = {_pos(x1, x2, 0.5, g.get('x_log'))}; gtitle.y = {_pos(y1, y2, 1.07, g.get('y_log'))};")
    emit("stage", graph=g["id"], stage="legend_title")
    # 검증: plot 개수
    gl = o.app.FindGraphLayer(f"[{gname}]1")
    nplots = int(gl.DataPlots.Count) if gl is not None else -1
    if nplots != n:
        raise RuntimeError(f"{g['id']}: plot 개수 불일치 (기대 {n}, 실제 {nplots})")
    info = {"id": g["id"], "graph": gname, "book": book, "plots": nplots, "images": {}}
    if export:
        w_in = p["page_width"] * k
        for fmt in p.get("export_formats", []):
            f = out_dir / f"{g['id']}.{fmt}"
            if f.exists():
                f.unlink()
            extra = f"tr1.unit:=2 tr1.width:={int(round(w_in * p.get('dpi', 300)))}" if fmt in ("png", "tif") else ""
            o.lt(f'expGraph type:={fmt} path:="{out_dir}" filename:="{g["id"]}" overwrite:=replace pages:={gname} {extra};')
            if f.exists() and f.stat().st_size > 0:
                info["images"][fmt] = str(f)
                emit("exported", graph=g["id"], file=str(f))
            else:
                emit("warning", msg=f"{g['id']}.{fmt} 내보내기 실패")
    emit("graph_done", graph=g["id"], plots=nplots, book=book, page=gname)
    return info


def list_graph_pages(o: Origin) -> dict:
    """현재 프로젝트의 graph page → plot 수."""
    o.app.Execute('string __names$ = ""; doc -e P { __names$ = __names$ + "%H|"; };')
    names = [s for s in str(o.app.LTStr("__names$")).split("|") if s]
    out = {}
    for nm in names:
        gl = o.app.FindGraphLayer(f"[{nm}]1")
        out[nm] = int(gl.DataPlots.Count) if gl is not None else -1
    return out


def save_project(o: Origin, path: Path) -> None:
    tmp = path.with_name(path.stem + "__tmp" + path.suffix)
    if tmp.exists():
        tmp.unlink()
    if not o.app.Save(str(tmp)) or not tmp.exists() or tmp.stat().st_size == 0:
        raise RuntimeError(f"저장 실패: {path}")
    o.new_project()             # Origin 이 방금 저장한 파일을 놓게 한 뒤
    os.replace(tmp, path)       # 이전 결과물은 완성된 새 파일로만 교체
    emit("saved", file=str(path), size=path.stat().st_size)


def run(job: dict) -> dict:
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    from .preset import merged
    p = merged(job.get("preset"))
    graphs = job["graphs"]
    result = {"ok": False, "graphs": [], "project": None, "per_graph": {}, "failed_labtalk": [], "verify": {}}
    o = Origin(visible=bool(job.get("visible")))
    try:
        result["origin_version"] = o.version
        result["origin_pid"] = o.pid
        emit("version", version=o.version)
        if job.get("per_graph_projects"):
            for g in graphs:
                o.new_project()
                build_graph(o, g, p, out_dir, export=False)
                f = out_dir / f"{g['id']}.opju"
                save_project(o, f)
                result["per_graph"][g["id"]] = str(f)
        o.new_project()                      # 항상 빈 프로젝트에서 시작 → 이전 plot/데이터가 남지 않는다
        for i, g in enumerate(graphs):
            emit("progress", done=i, total=len(graphs))
            result["graphs"].append(build_graph(o, g, p, out_dir, export=True))
        emit("progress", done=len(graphs), total=len(graphs))
        proj = out_dir / job.get("project_name", "project.opju")
        save_project(o, proj)
        result["project"] = str(proj)
        # 재열기 검증
        o.new_project()
        if list_graph_pages(o):
            raise RuntimeError("새 프로젝트가 비어 있지 않음")
        if not o.app.Load(str(proj), True):
            raise RuntimeError("저장한 프로젝트를 다시 열지 못함")
        pages = list_graph_pages(o)
        expect = {gi["graph"]: gi["plots"] for gi in result["graphs"]}
        result["verify"] = {"reopened": True, "pages": pages, "expected": expect, "match": pages == expect}
        emit("verify", **result["verify"])
        if pages != expect:
            raise RuntimeError(f"재열기 검증 불일치: 기대 {expect}, 실제 {pages}")
        result["ok"] = True
    finally:
        result["failed_labtalk"] = o.failed
        o.close()
        emit("origin_closed")
    return result


def main(argv: list[str]) -> int:
    if sys.stdout is None:
        try:
            sys.stdout = open(1, "w", encoding="utf-8", closefd=False)
        except OSError:
            pass
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    job_path = Path(argv[1])
    job = json.loads(job_path.read_text(encoding="utf-8"))
    out_dir = Path(job["out_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    res_path = out_dir / "result.json"
    try:
        result = run(job)
        code = 0
    except Exception as e:
        emit("error", msg=str(e), trace=traceback.format_exc()[-1500:])
        result = {"ok": False, "error": str(e)}
        code = 1
    result["elapsed_s"] = round(time.time() - T0, 1)
    res_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    emit("done", ok=result.get("ok", False), result=str(res_path))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
