class FlightPlanParseError(ValueError):
    """Input could not be parsed; the message is safe to show to the user."""

    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.line = line


class UnknownFormatError(FlightPlanParseError):
    """Input is neither a FIXM XML document nor an ICAO FPL message."""


class NotFixmDocumentError(FlightPlanParseError):
    """Input is well-formed XML but not a FIXM / FF-ICE message."""


class NavdataError(ValueError):
    """A navdata file could not be read."""
