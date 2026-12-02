"""PDF -> orders. Template parsers first (fast, free, local); LLM only as a fallback.

A result with complete=False must go to the manual review queue - nothing is created from it.
"""
import io
import logging

from pypdf import PdfReader

from ..config import get_settings
from . import ancotrans, fredericia, llm
from .normalize import ParsedOrder, ParseResult, norm_forwarder

log = logging.getLogger(__name__)

TEMPLATES = [ancotrans, fredericia]

__all__ = ["ParsedOrder", "ParseResult", "pdf_text", "parse_text", "parse_pdf"]


def pdf_text(data: bytes) -> str:
    return pdf_content(data)[0]


def pdf_content(data: bytes) -> tuple[str, list[tuple[float, float, str]]]:
    """Plain text + positioned fragments (x, y, text) of the first page."""
    reader = PdfReader(io.BytesIO(data))
    frags: list[tuple[float, float, str]] = []

    def visit(text, cm, tm, _font, _size):
        if text and text.strip():
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            frags.append((x, y, text))

    texts = []
    for i, page in enumerate(reader.pages):
        texts.append(page.extract_text(visitor_text=visit if i == 0 else None) or "")
    return "\n".join(texts), frags


def parse_text(text: str, use_llm: bool = True, forwarder_mapping: dict | None = None,
               frags: list[tuple[float, float, str]] | None = None) -> ParseResult:
    best: ParseResult | None = None
    for t in TEMPLATES:
        if t.matches(text):
            best = t.parse(text, frags)
            if best.complete:
                break
    wants_llm = best is None or (not best.complete and not best.ambiguous)
    if wants_llm and use_llm and get_settings().llm_configured:
        fallback = llm.parse(text)
        if fallback.complete or best is None:
            if best is not None:
                fallback.problems = [f"{best.parser}: {p}" for p in best.problems] + fallback.problems
            best = fallback
    if best is None:
        best = ParseResult("none", [], False, ["unknown document layout"])
    for o in best.orders:
        o.forwarder = norm_forwarder(o.forwarder, forwarder_mapping)
    return best


def parse_pdf(data: bytes, use_llm: bool = True, forwarder_mapping: dict | None = None) -> ParseResult:
    try:
        text, frags = pdf_content(data)
    except Exception as e:  # noqa: BLE001 - corrupt PDF
        log.warning("could not read PDF: %s", e)
        return ParseResult("none", [], False, [f"could not read PDF: {e}"])
    return parse_text(text, use_llm=use_llm, forwarder_mapping=forwarder_mapping, frags=frags)
