"""API HTTP do assistente do Residencial Aurora."""

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException  # noqa: E402
from google.adk.runners import Runner  # noqa: E402
from google.adk.sessions import DatabaseSessionService, Session  # noqa: E402
from google.genai import types  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import db  # noqa: E402
from .agents import app as adk_app  # noqa: E402

CONFIRMACAO = "adk_request_confirmation"
USUARIO = "morador"  # ponytail: um user_id fixo; o morador real é o apartamento no state

# Garantia 3: sessões e eventos persistidos em SQLite, sobrevivem ao reinício.
sessoes = DatabaseSessionService(db.SESSOES_URL, connect_args={"timeout": 30})
runner = Runner(app=adk_app, session_service=sessoes)
api = FastAPI(title="Residencial Aurora")

if not db.areas():  # primeira subida sem restore: carrega os dados iniciais
    db.restaurar()


class NovaSessao(BaseModel):
    apartamento: str


class Mensagem(BaseModel):
    texto: str


class RespostaConfirmacao(BaseModel):
    id: str
    confirmado: bool


async def _sessao(session_id: str) -> Session:
    s = await sessoes.get_session(
        app_name=adk_app.name, user_id=USUARIO, session_id=session_id
    )
    if s is None:
        raise HTTPException(404, "Sessão não encontrada")
    return s


def _pendentes(s: Session) -> dict[str, types.FunctionCall]:
    """Confirmações pedidas pelo ADK nesta sessão e ainda sem resposta."""
    pedidas, respondidas = {}, set()
    for e in s.events:
        for fc in e.get_function_calls():
            if fc.name == CONFIRMACAO:
                pedidas[fc.id] = fc
        for fr in e.get_function_responses():
            respondidas.add(fr.id)
    return {i: fc for i, fc in pedidas.items() if i not in respondidas}


def _formatar(pendentes: dict[str, types.FunctionCall]) -> list[dict]:
    out = []
    for i, fc in pendentes.items():
        original = fc.args["originalFunctionCall"]
        out.append({"id": i, "acao": original["name"], "detalhes": original.get("args", {})})
    return out


def _resposta_confirmacao(id_: str, confirmado: bool) -> types.Part:
    return types.Part(
        function_response=types.FunctionResponse(
            id=id_, name=CONFIRMACAO, response={"confirmed": confirmado}
        )
    )


async def _executar(session_id: str, parts: list[types.Part]) -> str:
    textos = []
    async for e in runner.run_async(
        user_id=USUARIO,
        session_id=session_id,
        new_message=types.Content(role="user", parts=parts),
    ):
        if e.author != "user" and e.content and not e.partial:
            textos += [p.text for p in e.content.parts or [] if p.text and not p.thought]
    return "\n".join(textos).strip()


async def _responder(session_id: str, parts: list[types.Part]) -> dict:
    resposta = await _executar(session_id, parts)
    s = await _sessao(session_id)
    return {"resposta": resposta, "confirmacoes_pendentes": _formatar(_pendentes(s))}


@api.post("/sessoes", status_code=201)
async def criar_sessao(body: NovaSessao):
    # Garantia 2: o apartamento entra no state uma única vez, aqui. As tools só
    # leem esse valor; nenhuma tool o recebe do modelo.
    s = await sessoes.create_session(
        app_name=adk_app.name, user_id=USUARIO, state={"apartamento": body.apartamento}
    )
    return {"session_id": s.id}


@api.post("/sessoes/{session_id}/mensagens")
async def enviar_mensagem(session_id: str, body: Mensagem):
    s = await _sessao(session_id)
    if pendentes := _pendentes(s):
        # Mensagem nova com aprovação em aberto: as pendências viram negadas,
        # para nenhuma ficar presa num agente que já não vai retomá-la.
        await _executar(session_id, [_resposta_confirmacao(i, False) for i in pendentes])
    return await _responder(session_id, [types.Part(text=body.texto)])


@api.post("/sessoes/{session_id}/confirmacoes")
async def responder_confirmacao(session_id: str, body: RespostaConfirmacao):
    s = await _sessao(session_id)
    # Garantia 1: só um id pendente nesta sessão é aceito; respondido, outra
    # sessão ou inventado recebe 409 e nada roda.
    if body.id not in _pendentes(s):
        raise HTTPException(409, "Não existe confirmação pendente com esse id nesta sessão")
    return await _responder(session_id, [_resposta_confirmacao(body.id, body.confirmado)])


@api.get("/sessoes/{session_id}/eventos")
async def listar_eventos(session_id: str):
    s = await _sessao(session_id)
    return [e.model_dump(mode="json", by_alias=True, exclude_none=True) for e in s.events]


@api.get("/apartamentos/{numero}/reservas")
def reservas_do_apartamento(numero: str):
    return db.reservas_do_apartamento(numero)


@api.get("/apartamentos/{numero}/visitantes")
def visitantes_do_apartamento(numero: str):
    return db.visitantes_do_apartamento(numero)
