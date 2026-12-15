from .errors import NotFixmDocumentError, UnknownFormatError


FIXM_NS = "http://www.fixm.aero/"


def detect_format(data: bytes, filename: str = "") -> str:
    text = data.decode("utf-8-sig", errors="replace").lstrip()
    if text.startswith("<"):
        if FIXM_NS in text:
            return "FIXM"
        raise NotFixmDocumentError("Not a FIXM document: the XML does not use a FIXM namespace.")
    if text.startswith("(FPL"):
        return "FPL2012"
    name = f" '{filename}'" if filename else ""
    raise UnknownFormatError(
        f"Unknown format{name}: expected a FIXM XML document or an ICAO FPL message starting with '(FPL'."
    )
