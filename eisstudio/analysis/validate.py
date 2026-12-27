"""입력 검증 + 분석 포함 마스크.

원칙: 원본 값은 바꾸지 않는다. 점을 자동으로 제거·평활화하지 않는다.
여기서 하는 일은 (1) 문제 가능성을 '표시'하고 (2) 사용자가 지정한 제외만 included 마스크에 반영하는 것이다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..schema import Spectrum

OUTLIER_REL = 0.15      # 이상점 '후보' 표시 기준 (아래 outlier_candidates 설명 참조)


@dataclass
class Selection:
    """사용자가 지정하는 분석 범위. 기본값은 '전부 포함'."""
    f_min: float | None = None
    f_max: float | None = None
    excluded_rows: list = field(default_factory=list)     # 원본 줄 번호

    def to_dict(self) -> dict:
        return {"f_min": self.f_min, "f_max": self.f_max, "excluded_rows": list(self.excluded_rows)}

    @classmethod
    def from_dict(cls, d: dict) -> "Selection":
        return cls(d.get("f_min"), d.get("f_max"), list(d.get("excluded_rows", [])))

    @property
    def is_default(self) -> bool:
        return self.f_min is None and self.f_max is None and not self.excluded_rows


def included_mask(sp: Spectrum, sel: Selection) -> tuple[np.ndarray, list[str]]:
    """(포함 여부, 제외 사유). 유한하지 않은 값·f ≤ 0 은 계산이 불가능하므로 사유를 적고 제외한다."""
    inc = np.ones(sp.n, bool)
    reason = [""] * sp.n

    def drop(mask, why):
        for i in np.flatnonzero(mask & inc):
            reason[i] = why
        inc[mask] = False

    drop(~(np.isfinite(sp.f) & np.isfinite(sp.z_re) & np.isfinite(sp.z_im)), "값 누락/비수치 (계산 불가)")
    drop(np.nan_to_num(sp.f, nan=1.0) <= 0, "주파수 ≤ 0 (계산 불가)")
    if sel.f_min is not None:
        drop(sp.f < sel.f_min, f"사용자 지정: f < {sel.f_min:g} Hz")
    if sel.f_max is not None:
        drop(sp.f > sel.f_max, f"사용자 지정: f > {sel.f_max:g} Hz")
    if sel.excluded_rows:
        drop(np.isin(sp.original_row, sel.excluded_rows), "사용자 지정: 행 제외")
    return inc, reason


def outlier_candidates(sp: Spectrum) -> np.ndarray:
    """이상점 '후보' (경험적 표시일 뿐, 제거하지 않는다).

    정의: log f 순서로 양옆 두 점의 평균과 해당 점의 복소수 차이가 |Z| 의 OUTLIER_REL 을 넘는 점.
    곡선이 급하게 휘는 구간도 걸릴 수 있으므로 판정이 아니라 '확인해 볼 점' 이다.
    """
    flag = np.zeros(sp.n, bool)
    ok = np.isfinite(sp.f) & (sp.f > 0) & np.isfinite(sp.z_re) & np.isfinite(sp.z_im)
    idx = np.flatnonzero(ok)
    order = idx[np.argsort(sp.f[idx])]
    z = sp.z[order]
    for k in range(1, len(order) - 1):
        mid = 0.5 * (z[k - 1] + z[k + 1])
        if abs(z[k] - mid) > OUTLIER_REL * max(abs(z[k]), 1e-300):
            flag[order[k]] = True
    return flag


def validate(sp: Spectrum, sel: Selection) -> dict:
    """검증 보고. 'items' 는 (수준, 문장) 목록 — 수준: info | warn | error."""
    items: list[tuple[str, str]] = []
    f, zr, zi = sp.f, sp.z_re, sp.z_im
    finite = np.isfinite(f) & np.isfinite(zr) & np.isfinite(zi)
    n_bad = int((~finite).sum())
    n_nonpos = int((np.nan_to_num(f, nan=1.0) <= 0).sum())
    items.append(("info", f"형식: 인코딩 {sp.file_info.get('encoding')}, 구분자 {sp.file_info.get('delimiter')}, "
                          f"헤더 {sp.file_info.get('header_line')}번째 줄, 열 = {', '.join(sp.headers)}"))
    items.append(("info", f"허수부 규약: 원본 열이 '{sp.column_map.get('허수부')}' → "
                          + ("Z = Re(Z) − j·[−Im(Z)] 로 구성" if sp.imag_convention == "-Im(Z)" else "Z = Re(Z) + j·Im(Z) 로 구성")))
    if n_bad:
        items.append(("error", f"누락/무한대/비수치 값이 있는 행 {n_bad}개 (원본 줄 {sp.original_row[~finite].tolist()[:10]})"))
    if n_nonpos:
        items.append(("error", f"주파수 ≤ 0 인 행 {n_nonpos}개"))
    good = finite & (f > 0)
    fg = f[good]
    if fg.size == 0:
        items.append(("error", "유효한 데이터 점이 없습니다."))
        return {"items": items, "n": sp.n, "n_valid": 0}
    d = np.diff(fg)
    order = "내림차순(고주파 → 저주파)" if np.all(d < 0) else "오름차순(저주파 → 고주파)" if np.all(d > 0) else "단조롭지 않음"
    items.append(("info", f"점 개수 {sp.n} (유효 {fg.size}), 주파수 범위 {fg.min():.6g} – {fg.max():.6g} Hz, 순서: {order}"))
    if order == "단조롭지 않음":
        items.append(("warn", "주파수 순서가 단조롭지 않습니다. 분석에서는 정렬해서 쓰지만 원본 순서는 그대로 보관합니다."))
    uniq, cnt = np.unique(fg, return_counts=True)
    if (cnt > 1).any():
        items.append(("warn", f"같은 주파수가 반복됩니다: {uniq[cnt > 1][:5].tolist()} … ({int((cnt > 1).sum())}개 주파수). "
                              "반복 측정일 수 있습니다 — 자동으로 합치거나 평균하지 않습니다."))
    if sp.sweep_count > 1:
        items.append(("warn", f"이 파일에는 스윕이 {sp.sweep_count}회 들어 있습니다 (현재: {sp.sweep_index}번째)."))
    decades = np.log10(fg.max() / fg.min())
    items.append(("info", f"주파수 폭 {decades:.2f} decade, decade 당 평균 {fg.size / max(decades, 1e-9):.1f} 점"))
    # 유도성 구간: Im(Z) > 0
    ind = good & (zi > 0)
    if ind.any():
        items.append(("warn", f"유도성 구간(Im(Z) > 0, 즉 −Im(Z) < 0): {int(ind.sum())}점, {f[ind].min():.6g} – {f[ind].max():.6g} Hz. "
                              "값은 그대로 보존합니다. 회로에 L 을 넣을지, DRT 에서 유도 성분을 어떻게 다룰지 선택이 필요합니다."))
    else:
        items.append(("info", "유도성 구간(Im(Z) > 0) 없음"))
    # 저주파 끝 거동
    o = np.argsort(f[good])
    lo_im = -zi[good][o][:4]
    if lo_im.size == 4 and np.all(np.diff(lo_im) < 0):
        items.append(("warn", "가장 낮은 주파수 4점에서 주파수가 내려갈수록 −Im(Z) 가 계속 커집니다 (저주파 꼬리). "
                              "이 구간은 표준 RC-DRT 모델로 표현되지 않을 수 있어 DRT 해석 시 주의가 필요합니다. "
                              "원인(확산·용량성 거동 등)은 이 데이터만으로 단정하지 않습니다."))
    out = outlier_candidates(sp)
    if out.any():
        items.append(("warn", f"이상점 후보 {int(out.sum())}점 (원본 줄 {sp.original_row[out].tolist()}, "
                              f"f = {', '.join(f'{v:.4g}' for v in f[out])} Hz). 경험적 표시이며 자동 제거하지 않습니다."))
    if not sel.is_default:
        inc, _ = included_mask(sp, sel)
        items.append(("warn", f"사용자 지정 제외 적용 중: {int(inc.sum())}/{sp.n} 점 사용. 제외 내역은 Raw_Data 표의 exclusion_reason 열에 기록됩니다."))
    return {"items": items, "n": sp.n, "n_valid": int(fg.size), "f_min": float(fg.min()), "f_max": float(fg.max()),
            "n_inductive": int(ind.sum()), "outlier_rows": sp.original_row[out].tolist()}


def raw_table(sp: Spectrum, sel: Selection) -> pd.DataFrame:
    inc, reason = included_mask(sp, sel)
    z = sp.z
    return pd.DataFrame({
        "dataset_id": sp.dataset_id, "original_row": sp.original_row, "f_Hz": sp.f,
        "Zreal_Ohm": sp.z_re, "Zimag_Ohm": sp.z_im, "minus_Zimag_Ohm": -sp.z_im,
        "Zmod_Ohm": np.abs(z), "phase_deg": np.degrees(np.angle(z)),
        "included": inc, "exclusion_reason": reason, "outlier_candidate": outlier_candidates(sp),
    })


def analysis_arrays(sp: Spectrum, sel: Selection) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """분석용 (f, Z, original_row): 포함된 점만, 주파수 내림차순."""
    inc, _ = included_mask(sp, sel)
    idx = np.flatnonzero(inc)
    idx = idx[np.argsort(-sp.f[idx], kind="stable")]
    return sp.f[idx], sp.z[idx], sp.original_row[idx]
