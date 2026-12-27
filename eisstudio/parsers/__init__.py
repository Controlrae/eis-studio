"""Pluggable 파서. 새 형식은 ParserBase 를 상속해 register() 하면 된다."""
from __future__ import annotations

from pathlib import Path

from ..schema import ParseError, Spectrum

_REGISTRY: list = []


class ParserBase:
    name = "base"
    version = "0"

    def detect(self, path: Path, head: str) -> bool:
        raise NotImplementedError

    def parse(self, path: Path, dataset_id: str) -> list[Spectrum]:
        raise NotImplementedError


def register(parser: ParserBase) -> None:
    _REGISTRY.append(parser)


def read_text(path: Path) -> tuple[str, str]:
    """(text, encoding). BOM → UTF-8 → CP949 순으로 시도. 실패 시 ParseError."""
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16"), "utf-16"
    for enc in ("utf-8-sig", "cp949"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    raise ParseError(f"텍스트 인코딩을 판별하지 못했습니다: {path}")


def load(path, dataset_id: str | None = None) -> list[Spectrum]:
    """파일 1개 → Spectrum 목록 (스윕이 여러 번이면 여러 개)."""
    path = Path(path)
    if not path.exists():
        raise ParseError(f"파일이 없습니다: {path}")
    if path.suffix.lower() == ".mpr":
        raise ParseError("'.mpr' 바이너리는 아직 지원하지 않습니다. EC-Lab 에서 텍스트(.txt)로 내보낸 파일을 사용하세요.")
    text, _enc = read_text(path)
    head = text[:4000]
    for p in _REGISTRY:
        if p.detect(path, head):
            return p.parse(path, dataset_id or path.stem)
    raise ParseError("지원하는 형식이 아닙니다. 'freq / Re(Z) / -Im(Z)' 열이 있는 텍스트 파일이 필요합니다.")


from . import freq_re_im  # noqa: E402,F401  (등록)
