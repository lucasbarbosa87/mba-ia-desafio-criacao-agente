"""Regulamento fatiado por capítulo (Garantia 4): nada devolve o texto inteiro."""

import re
from functools import cache

from .db import DADOS


@cache
def _capitulos() -> list[str]:
    texto = (DADOS / "regulamento.md").read_text(encoding="utf-8")
    return [c.strip() for c in re.split(r"(?m)^(?=## )", texto) if c.startswith("## ")]


def titulos() -> list[str]:
    return [f"{i}. {c.splitlines()[0][3:]}" for i, c in enumerate(_capitulos(), 1)]


def capitulo(numero: int) -> str:
    caps = _capitulos()
    if not 1 <= numero <= len(caps):
        return f"Capítulo inexistente. Use um número de 1 a {len(caps)}."
    return caps[numero - 1]
