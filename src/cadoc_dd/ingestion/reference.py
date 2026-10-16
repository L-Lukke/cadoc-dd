"""Entrada opcional preservada para comparação entre competências."""

from dataclasses import dataclass, field

from cadoc_dd.ingestion.periods import normalize_period


@dataclass
class PreviousInput:
    raw: bytes | None = None
    filename: str = "anterior.xml"
    selection: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.selection:
            self.selection = ({"mode": "upload", "status": "selected"} if self.raw is not None else {
                "mode": "none", "status": "missing", "reason": "Documento da competência anterior não informado."
            })


def previous_period(value, period_format="YYYYMM"):
    period = normalize_period(value, period_format)
    year, month = int(period[:4]), int(period[4:])
    if month == 1:
        year, month = year - 1, 12
    else:
        month -= 1
    return f"{year:04d}{month:02d}"
