"""Conversão de competências para comparação, sem alterar o XML original."""

import re


def normalize_period(value, format="YYYYMM"):
    patterns = {"YYYYMM": r"[0-9]{4}(0[1-9]|1[0-2])", "YYYY-MM": r"[0-9]{4}-(0[1-9]|1[0-2])"}
    if format not in patterns or not re.fullmatch(patterns[format], value or ""):
        raise ValueError("Competência inválida para o formato do pacote.")
    return value.replace("-", "")
