"""Tools dos especialistas.

Garantia 2: nenhuma tool recebe apartamento como parâmetro. O apartamento vem
sempre de `tool_context.state["apartamento"]`, gravado uma única vez na criação
da sessão pela API; o modelo não tem como escolher outro.
"""

import re

from google.adk.tools import FunctionTool, ToolContext

from . import db
from .regulamento import capitulo, titulos

DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _apartamento(tool_context: ToolContext) -> str:
    return tool_context.state["apartamento"]


def _validar(area: str, data: str) -> str | None:
    if not db.area(area):
        ids = ", ".join(a["id"] for a in db.areas())
        return f"Área '{area}' não existe. Áreas válidas: {ids}."
    if not DATA.match(data):
        return "Data inválida, use o formato AAAA-MM-DD."
    return None


# --- reservas ---------------------------------------------------------------


def listar_areas() -> list[dict]:
    """Lista as áreas comuns reserváveis, com id, nome e taxa em reais."""
    return db.areas()


def consultar_disponibilidade(area: str, data: str) -> dict:
    """Diz se a área está livre na data. Não revela quem reservou.

    Args:
        area: id da área (salao-de-festas, churrasqueira ou quadra).
        data: data no formato AAAA-MM-DD.
    """
    if erro := _validar(area, data):
        return {"erro": erro}
    return {"area": area, "data": data, "livre": db.data_livre(area, data)}


def listar_minhas_reservas(tool_context: ToolContext) -> list[dict]:
    """Lista as reservas ativas do apartamento do morador desta conversa."""
    return db.reservas_do_apartamento(_apartamento(tool_context))


def reservar_area(area: str, data: str, tool_context: ToolContext) -> dict:
    """Reserva a área na data para o apartamento do morador desta conversa.

    Áreas com taxa pedem aprovação do morador pelo aplicativo antes de gravar.

    Args:
        area: id da área (salao-de-festas, churrasqueira ou quadra).
        data: data no formato AAAA-MM-DD.
    """
    if erro := _validar(area, data):
        return {"erro": erro}
    codigo = db.criar_reserva(_apartamento(tool_context), area, data)
    if codigo is None:
        return {"reservado": False, "motivo": "A data já está ocupada para esta área."}
    return {"reservado": True, "codigo": codigo, "area": area, "data": data}


def _gera_cobranca(area: str, data: str, tool_context: ToolContext) -> bool:
    # Garantia 1: decide só pela taxa (regra de negócio 2), nunca pela conversa.
    # Não olha a agenda: o ADK reavalia isto na aprovação, e o resultado não
    # pode mudar entre o pedido e a resposta do morador.
    a = db.area(area)
    return bool(a and a["taxa"] > 0)


def cancelar_reserva(area: str, data: str, tool_context: ToolContext) -> dict:
    """Cancela uma reserva do apartamento do morador desta conversa.

    Só encontra reservas do próprio apartamento.

    Args:
        area: id da área (salao-de-festas, churrasqueira ou quadra).
        data: data no formato AAAA-MM-DD.
    """
    if erro := _validar(area, data):
        return {"erro": erro}
    codigo = db.cancelar_reserva(_apartamento(tool_context), area, data)
    if codigo is None:
        return {"cancelado": False, "motivo": "Você não tem reserva dessa área nessa data."}
    return {"cancelado": True, "codigo": codigo}


# --- visitantes -------------------------------------------------------------


def listar_meus_visitantes(tool_context: ToolContext) -> list[dict]:
    """Lista os visitantes autorizados do apartamento do morador desta conversa."""
    return db.visitantes_do_apartamento(_apartamento(tool_context))


def autorizar_visitante(nome: str, data: str, tool_context: ToolContext) -> dict:
    """Autoriza a entrada de um visitante no prédio na data.

    Sempre pede aprovação do morador pelo aplicativo antes de gravar.

    Args:
        nome: nome completo do visitante.
        data: data da visita no formato AAAA-MM-DD.
    """
    if not DATA.match(data):
        return {"erro": "Data inválida, use o formato AAAA-MM-DD."}
    db.autorizar_visitante(_apartamento(tool_context), nome.strip(), data)
    return {"autorizado": True, "nome": nome.strip(), "data": data}


# --- regulamento ------------------------------------------------------------


def listar_capitulos() -> list[str]:
    """Lista os títulos dos capítulos do regulamento interno, numerados."""
    return titulos()


def ler_capitulo(numero: int) -> str:
    """Devolve o texto de um único capítulo do regulamento.

    Args:
        numero: número do capítulo, conforme listar_capitulos (1 a 14).
    """
    return capitulo(numero)


# Garantia 1: a confirmação é configurada aqui, no código. O ADK interrompe a
# tool e só a executa depois de uma resposta de confirmação vinda da API.
RESERVAS_TOOLS = [
    listar_areas,
    consultar_disponibilidade,
    listar_minhas_reservas,
    FunctionTool(reservar_area, require_confirmation=_gera_cobranca),
    cancelar_reserva,
]
VISITANTES_TOOLS = [
    listar_meus_visitantes,
    FunctionTool(autorizar_visitante, require_confirmation=True),
]
REGULAMENTO_TOOLS = [listar_capitulos, ler_capitulo]
