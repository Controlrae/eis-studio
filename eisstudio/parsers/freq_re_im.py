"""'freq / Re(Z) / -Im(Z)' 형태의 텍스트 파서 (예: BioLogic EC-Lab 텍스트 내보내기).

열 위치를 가정하지 않고 헤더 내용으로 찾는다. 허수부 부호 규약은 헤더로만 판정하며,
판정할 수 없으면 추측하지 않고 오류로 알린다.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from ..schema import ParseError, Spectrum
from . import ParserBase, read_text, register

UNIT_TO_OHM = {"ohm": 1.0, "ω": 1.0, "Ω".lower(): 1.0, "mohm": 1e-3, "kohm": 1e3, "mω": 1e-3, "kω": 1e3}
UNIT_TO_HZ = {"hz": 1.0, "khz": 1e3, "mhz_upper": 1e6}

_RE_FREQ = re.compile(r"^\s*(freq|frequency|f)\s*(/|\(|\[|$)", re.I)
_RE_REAL = re.compile(r"^\s*(re\s*\(\s*z\s*\)|z\s*'(?!')|z\s*re|zreal|z_real)", re.I)
_RE_NEG_IMAG = re.compile(r"^\s*-\s*(im\s*\(\s*z\s*\)|z\s*''|z\s*im|zimag|z_imag)", re.I)
_RE_IMAG = re.compile(r"^\s*(im\s*\(\s*z\s*\)|z\s*''|z\s*im|zimag|z_imag)", re.I)


def _split(line: str, delim: str | None) -> list[str]:
    parts = line.split(delim) if delim else line.split()
    return [p.strip() for p in parts]


def _unit(header: str) -> str | None:
    m = re.search(r"[/(\[]\s*([^/()\[\]]+?)\s*[)\]]?\s*$", header)
    if not m:
        return None
    u = m.group(1).strip()
    # "Re(Z)/Ohm" 에서 마지막 '/' 뒤만 단위로 본다
    return u.split("/")[-1].strip()


def _find_header(lines: list[str]) -> tuple[int, str | None, list[str]]:
    for i, line in enumerate(lines[:200]):
        for delim in ("\t", ";", ",", None):
            cells = _split(line, delim)
            if len(cells) >= 3 and any(_RE_FREQ.search(c) for c in cells) and any(_RE_REAL.search(c) for c in cells):
                return i, delim, cells
    raise ParseError("헤더 줄(freq, Re(Z) 열 이름)을 찾지 못했습니다.")


def _to_float(s: str, decimal_comma: bool) -> float:
    s = s.strip()
    if decimal_comma:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return float("nan")


class FreqReImParser(ParserBase):
    name = "freq_re_im_text"
    version = "1"

    def detect(self, path: Path, head: str) -> bool:
        try:
            _find_header(head.splitlines())
            return True
        except ParseError:
            return False

    def parse(self, path: Path, dataset_id: str) -> list[Spectrum]:
        text, enc = read_text(path)
        lines = text.splitlines()
        h_idx, delim, headers = _find_header(lines)
        col = {}
        for j, h in enumerate(headers):
            if "freq" not in col and _RE_FREQ.search(h):
                col["freq"] = j
            elif "re" not in col and _RE_REAL.search(h):
                col["re"] = j
            elif "im" not in col and _RE_NEG_IMAG.search(h):
                col["im"], convention = j, "-Im(Z)"
            elif "im" not in col and _RE_IMAG.search(h):
                col["im"], convention = j, "Im(Z)"
        if "im" not in col:
            raise ParseError("허수부 열(-Im(Z) 또는 Im(Z))을 헤더에서 찾지 못했습니다. 부호 규약을 추측하지 않습니다 — 헤더를 확인하세요.")
        # 단위
        fu = (_unit(headers[col["freq"]]) or "")
        if fu == "MHz":
            f_scale = 1e6
        elif fu.lower() in UNIT_TO_HZ:
            f_scale = UNIT_TO_HZ[fu.lower()]
        else:
            raise ParseError(f"주파수 단위를 확인할 수 없습니다: '{headers[col['freq']]}'")
        z_scales = {}
        for key in ("re", "im"):
            u = (_unit(headers[col[key]]) or "")
            if u == "mOhm" or u == "mΩ":
                z_scales[key] = 1e-3
            elif u.lower() in UNIT_TO_OHM:
                z_scales[key] = UNIT_TO_OHM[u.lower()]
            else:
                raise ParseError(f"임피던스 단위를 확인할 수 없습니다: '{headers[col[key]]}'")
        # 데이터
        body = [(i + 1, ln) for i, ln in enumerate(lines) if i > h_idx and ln.strip()]
        decimal_comma = delim != "," and any("," in ln and "." not in ln for _, ln in body[:5])
        rows, f, zr, zi, bad = [], [], [], [], []
        for line_no, ln in body:
            cells = _split(ln, delim)
            if len(cells) <= max(col.values()):
                bad.append(line_no)
                continue
            vals = [_to_float(cells[col[k]], decimal_comma) for k in ("freq", "re", "im")]
            if any(np.isnan(v) for v in vals):
                bad.append(line_no)
            rows.append(line_no)
            f.append(vals[0] * f_scale)
            zr.append(vals[1] * z_scales["re"])
            zi.append(vals[2] * z_scales["im"])
        if not rows:
            raise ParseError("데이터 행이 없습니다.")
        rows, f, zr, zi = np.array(rows), np.array(f, float), np.array(zr, float), np.array(zi, float)
        z_im = -zi if convention == "-Im(Z)" else zi
        if enc == "utf-8-sig":
            enc = "ASCII" if text.isascii() else "UTF-8"
        info = {"encoding": enc,"delimiter": {"\t": "탭", ";": "세미콜론", ",": "쉼표", None: "공백"}[delim],
                "header_line": h_idx + 1, "n_data_rows": int(rows.size), "decimal_comma": bool(decimal_comma),
                "unparsed_lines": bad}
        cmap = {"주파수": headers[col["freq"]], "실수부": headers[col["re"]], "허수부": headers[col["im"]]}
        notes = []
        if bad:
            notes.append(f"숫자로 읽지 못한 값이 있는 줄: {bad[:10]}{' …' if len(bad) > 10 else ''} (NaN 으로 보관)")
        # 스윕 분리: 주파수 진행 방향이 뒤집히는 지점
        segs = _split_sweeps(f)
        out = []
        for k, (a, b) in enumerate(segs, start=1):
            sid = dataset_id if len(segs) == 1 else f"{dataset_id}#{k:02d}"
            sn = list(notes)
            if len(segs) > 1:
                sn.append(f"파일에 스윕이 {len(segs)}회 들어 있어 따로 나눴습니다 (이 스윕: {k}번째, 원본 {rows[a]}–{rows[b - 1]}행). 합치거나 평균하지 않았습니다.")
            out.append(Spectrum(sid, str(path), self.name, rows[a:b], f[a:b], zr[a:b], z_im[a:b], convention,
                                headers=[h for h in headers if h], column_map=cmap, file_info=info, notes=sn,
                                sweep_index=k, sweep_count=len(segs)))
        return out


def _split_sweeps(f: np.ndarray) -> list[tuple[int, int]]:
    """주파수의 단조 진행이 반대로 꺾이는 곳에서 나눈다. 같은 값 반복·NaN 은 꺾임으로 보지 않는다."""
    n = f.size
    if n < 3:
        return [(0, n)]
    cuts, direction = [0], 0
    for i in range(1, n):
        if not (np.isfinite(f[i]) and np.isfinite(f[i - 1])) or f[i] == f[i - 1]:
            continue
        d = 1 if f[i] > f[i - 1] else -1
        if direction == 0:
            direction = d
        elif d != direction:
            # 한 점만 튀는 경우가 아니라 실제 재시작인지: 큰 폭(10배 이상)으로 되돌아갈 때만 스윕 경계로 본다
            ratio = max(f[i], f[i - 1]) / max(min(f[i], f[i - 1]), 1e-300)
            if ratio >= 10:
                cuts.append(i)
                direction = 0
    cuts.append(n)
    return [(a, b) for a, b in zip(cuts[:-1], cuts[1:]) if b > a]


register(FreqReImParser())
