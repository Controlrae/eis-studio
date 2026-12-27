import numpy as np
import pytest

from eisstudio import parsers
from eisstudio.analysis.validate import Selection, analysis_arrays, included_mask, raw_table, validate
from eisstudio.schema import ParseError

HEAD = "freq/Hz\tRe(Z)/Ohm\t-Im(Z)/Ohm\t\r\n"


def write(tmp_path, text, name="a.txt"):
    p = tmp_path / name
    p.write_bytes(text.encode("ascii"))
    return p


def test_basic_and_sign(tmp_path):
    p = write(tmp_path, HEAD + "1.0E+003\t2.0E-001\t-5.0E-002\r\n1.0E+002\t3.0E-001\t4.0E-002\r\n")
    (sp,) = parsers.load(p)
    assert sp.imag_convention == "-Im(Z)"
    assert sp.f.tolist() == [1000.0, 100.0]
    assert sp.z_im.tolist() == [0.05, -0.04]          # 실제 Im(Z) = −(열 값)
    assert sp.original_row.tolist() == [2, 3]
    assert sp.file_info["delimiter"] == "탭"


def test_plus_im_header_and_column_order(tmp_path):
    p = write(tmp_path, "Im(Z)/Ohm,freq/Hz,Re(Z)/mOhm\n-0.04,100,300\n")
    (sp,) = parsers.load(p)
    assert sp.imag_convention == "Im(Z)" and sp.z_im[0] == -0.04
    assert sp.z_re[0] == pytest.approx(0.3)


def test_missing_is_nan_not_zero(tmp_path):
    p = write(tmp_path, HEAD + "1000\t0.2\t0.01\r\n100\tXX\t0.02\r\n10\t0.4\t0.03\r\n")
    (sp,) = parsers.load(p)
    assert np.isnan(sp.z_re[1])
    inc, reason = included_mask(sp, Selection())
    assert inc.tolist() == [True, False, True] and "누락" in reason[1]


def test_sweeps_are_split_not_merged(tmp_path):
    rows = "".join(f"{f}\t0.1\t0.01\r\n" for f in [1000, 100, 10, 1]) * 3
    sps = parsers.load(write(tmp_path, HEAD + rows))
    assert len(sps) == 3 and all(s.n == 4 for s in sps)
    assert sps[1].original_row.tolist() == [6, 7, 8, 9]


def test_unknown_imag_header_is_error(tmp_path):
    with pytest.raises(ParseError):
        parsers.load(write(tmp_path, "freq/Hz\tRe(Z)/Ohm\tX/Ohm\n1\t2\t3\n"))


def test_selection_and_tables(tmp_path):
    rows = "".join(f"{f}\t0.1\t0.01\r\n" for f in [1000, 100, 10, 1])
    (sp,) = parsers.load(write(tmp_path, HEAD + rows))
    sel = Selection(f_min=5, excluded_rows=[2])
    f, z, r = analysis_arrays(sp, sel)
    assert f.tolist() == [100.0, 10.0] and r.tolist() == [3, 4]
    t = raw_table(sp, sel)
    assert t["included"].tolist() == [False, True, True, False]
    assert len(t) == 4                                  # 원본 행은 지워지지 않는다
    assert any("사용자 지정" in s for _, s in validate(sp, sel)["items"])
