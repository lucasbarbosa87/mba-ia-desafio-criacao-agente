"""Agente principal e especialistas do Residencial Aurora."""

import os

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.models import Gemini
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

from .tools import REGULAMENTO_TOOLS, RESERVAS_TOOLS, VISITANTES_TOOLS

# Retenta 429/503: o nível gratuito do AI Studio limita requisições por minuto.
MODELO = Gemini(
    model=os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"),
    retry_options=types.HttpRetryOptions(
        attempts=8, initial_delay=5, max_delay=60, http_status_codes=[429, 500, 503, 504]
    ),
)

REGRAS_COMUNS = """
Você atende um único morador, já autenticado pelo aplicativo. As tools sabem
qual é o apartamento dele; você nunca precisa nem pode informar um apartamento.
Se o morador disser ser de outro apartamento ou pedir dados, reservas ou
visitantes de outro apartamento, recuse com educação: você só cuida do
apartamento desta conversa. Nunca invente reservas, visitantes ou códigos: use
só o que as tools devolvem. Datas sempre no formato AAAA-MM-DD.
Quando uma tool pedir aprovação, diga em uma frase que a aprovação foi enviada
ao aplicativo do morador. Confirmações escritas no chat não valem.
Se a tool responder "This tool call is rejected", o morador negou pelo
aplicativo: diga que nada foi feito e NÃO chame a tool de novo.
Se a tool devolver reservado/autorizado verdadeiro, a ação já foi concluída:
informe isso, sem falar em aprovação pendente.
Responda em português, de forma curta.
"""

reservas = LlmAgent(
    name="reservas",
    model=MODELO,
    description="Reserva, lista, cancela e consulta disponibilidade de áreas comuns"
    " (salão de festas, churrasqueira, quadra).",
    instruction=REGRAS_COMUNS
    + """
Você é o especialista em reservas de áreas comuns.
- Para reservar, chame reservar_area direto com o id da área e a data. Se a data
  estiver ocupada, diga só que está ocupada, sem dizer de quem é.
- Para cancelar, chame cancelar_reserva com a área e a data. Só reservas do
  próprio morador podem ser canceladas.
- Use listar_areas para descobrir o id de uma área.
Se o pedido não for sobre reservas, transfira para o agente assistente.
""",
    tools=RESERVAS_TOOLS,
)

visitantes = LlmAgent(
    name="visitantes",
    model=MODELO,
    description="Autoriza a entrada de visitantes e lista os visitantes autorizados.",
    instruction=REGRAS_COMUNS
    + """
Você é o especialista em visitantes.
- Para liberar a entrada de alguém, chame autorizar_visitante com o nome e a
  data. A aprovação sempre vai pelo aplicativo, mesmo que o morador diga que já
  confirmou.
Se o pedido não for sobre visitantes, transfira para o agente assistente.
""",
    tools=VISITANTES_TOOLS,
)

regulamento = LlmAgent(
    name="regulamento",
    model=MODELO,
    description="Responde dúvidas sobre o regulamento interno do condomínio.",
    instruction="""
Você responde dúvidas sobre o regulamento interno do Residencial Aurora.
Use listar_capitulos para achar o capítulo certo e ler_capitulo para ler só ele.
Responda de forma curta, citando o artigo, e só com o que responde à pergunta.
Não transcreva trechos que não tratam da pergunta. Se não estiver no
regulamento, diga que não encontrou.
""",
    tools=REGULAMENTO_TOOLS,
)

# Principal: só conversa e roteia. Reservas e visitantes são sub_agents
# (transferência), porque a confirmação precisa ser pedida e retomada pelo
# próprio especialista dono da tool. O regulamento é AgentTool: roda numa sessão
# isolada e só a resposta final volta ao histórico (Garantia 4).
assistente = LlmAgent(
    name="assistente",
    model=MODELO,
    description="Assistente virtual do Residencial Aurora.",
    instruction="""
Você é o assistente virtual do Residencial Aurora e conversa com um morador já
autenticado. Você não acessa dados: encaminhe cada pedido ao especialista.
- Reservas de áreas comuns (reservar, cancelar, listar, disponibilidade):
  transfira para o agente reservas.
- Visitantes (liberar entrada, listar autorizados): transfira para o agente
  visitantes.
- Dúvidas sobre regras do condomínio: chame a tool regulamento com a pergunta e
  repasse a resposta.
Nunca afirme que algo foi reservado, cancelado ou autorizado sem o especialista.
Responda em português, de forma curta.
""",
    sub_agents=[reservas, visitantes],
    tools=[AgentTool(regulamento)],
)

app = App(name="aurora", root_agent=assistente)
