"""Dados do condomínio em SQLite.

A exclusividade da reserva (Garantia 5) mora no índice único parcial
`reserva_ativa_unica`: o próprio banco recusa a segunda reserva ativa para a
mesma área e data no instante do INSERT, mesmo com duas gravações simultâneas.
"""

import json
import sqlite3
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DADOS = RAIZ / "dados"
VAR = RAIZ / "var"
DB_PATH = VAR / "aurora.db"
SESSOES_URL = f"sqlite+aiosqlite:///{(VAR / 'sessoes.db').as_posix()}"

SCHEMA = """
CREATE TABLE IF NOT EXISTS areas (
    id TEXT PRIMARY KEY,
    nome TEXT NOT NULL,
    taxa REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reservas (
    codigo TEXT PRIMARY KEY,
    apartamento TEXT NOT NULL,
    area TEXT NOT NULL REFERENCES areas(id),
    data TEXT NOT NULL,
    ativa INTEGER NOT NULL DEFAULT 1
);
CREATE UNIQUE INDEX IF NOT EXISTS reserva_ativa_unica
    ON reservas(area, data) WHERE ativa = 1;
CREATE TABLE IF NOT EXISTS visitantes (
    apartamento TEXT NOT NULL,
    nome TEXT NOT NULL,
    data TEXT NOT NULL
);
-- AUTOINCREMENT nunca reutiliza um número, nem depois de apagar linhas:
-- é a fonte dos códigos de reserva novos (regra de negócio 5).
CREATE TABLE IF NOT EXISTS codigos (n INTEGER PRIMARY KEY AUTOINCREMENT);
"""


def conectar() -> sqlite3.Connection:
    VAR.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def _ler(nome: str):
    return json.loads((DADOS / nome).read_text(encoding="utf-8"))


def restaurar() -> None:
    """Volta áreas, reservas e visitantes ao estado de dados/*.json."""
    con = conectar()
    with con:
        con.execute("BEGIN IMMEDIATE")
        con.execute("DELETE FROM visitantes")
        con.execute("DELETE FROM reservas")
        con.execute("DELETE FROM areas")
        con.executemany(
            "INSERT INTO areas VALUES (:id, :nome, :taxa)", _ler("areas.json")
        )
        con.executemany(
            "INSERT INTO reservas (codigo, apartamento, area, data)"
            " VALUES (:codigo, :apartamento, :area, :data)",
            _ler("reservas.json"),
        )
        con.executemany(
            "INSERT INTO visitantes VALUES (:apartamento, :nome, :data)",
            _ler("visitantes.json"),
        )
    con.close()


def area(area_id: str):
    with conectar() as con:
        return con.execute("SELECT * FROM areas WHERE id = ?", (area_id,)).fetchone()


def areas() -> list[dict]:
    with conectar() as con:
        return [dict(r) for r in con.execute("SELECT * FROM areas")]


def data_livre(area_id: str, data: str) -> bool:
    with conectar() as con:
        return (
            con.execute(
                "SELECT 1 FROM reservas WHERE area = ? AND data = ? AND ativa = 1",
                (area_id, data),
            ).fetchone()
            is None
        )


def reservas_do_apartamento(apartamento: str) -> list[dict]:
    with conectar() as con:
        return [
            dict(r)
            for r in con.execute(
                "SELECT codigo, area, data FROM reservas"
                " WHERE apartamento = ? AND ativa = 1 ORDER BY data",
                (apartamento,),
            )
        ]


def criar_reserva(apartamento: str, area_id: str, data: str) -> str | None:
    """Grava a reserva e devolve o código, ou None se a data já está ocupada."""
    con = conectar()
    try:
        con.execute("BEGIN IMMEDIATE")
        n = con.execute("INSERT INTO codigos DEFAULT VALUES").lastrowid
        codigo = f"AUR-{n:05d}"
        con.execute(
            "INSERT INTO reservas (codigo, apartamento, area, data) VALUES (?, ?, ?, ?)",
            (codigo, apartamento, area_id, data),
        )
        con.execute("COMMIT")
        return codigo
    except sqlite3.IntegrityError:
        # reserva_ativa_unica barrou: outra reserva ativa já ocupa a data.
        con.execute("ROLLBACK")
        return None
    finally:
        con.close()


def cancelar_reserva(apartamento: str, area_id: str, data: str) -> str | None:
    """Cancela a reserva do próprio apartamento; devolve o código ou None."""
    with conectar() as con:
        row = con.execute(
            "UPDATE reservas SET ativa = 0"
            " WHERE apartamento = ? AND area = ? AND data = ? AND ativa = 1"
            " RETURNING codigo",
            (apartamento, area_id, data),
        ).fetchone()
        return row["codigo"] if row else None


def visitantes_do_apartamento(apartamento: str) -> list[dict]:
    with conectar() as con:
        return [
            dict(r)
            for r in con.execute(
                "SELECT nome, data FROM visitantes WHERE apartamento = ? ORDER BY data",
                (apartamento,),
            )
        ]


def autorizar_visitante(apartamento: str, nome: str, data: str) -> None:
    with conectar() as con:
        con.execute(
            "INSERT INTO visitantes VALUES (?, ?, ?)", (apartamento, nome, data)
        )
