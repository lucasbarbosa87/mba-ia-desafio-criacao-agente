# Residencial Aurora: assistente virtual

API em Python com Google ADK. O morador conversa com um assistente que reserva áreas comuns, cancela reservas, autoriza visitantes e tira dúvidas sobre o regulamento. As regras críticas estão no código, não no prompt.

```
src/aurora/
  api.py          rotas FastAPI, Runner, confirmações, sessões persistidas
  agents.py       agente principal e especialistas
  tools.py        tools dos especialistas
  db.py           dados do condomínio em SQLite, restauração
  regulamento.py  regulamento fatiado por capítulo
dados/            estado inicial (intocado)
var/              aurora.db (dados) e sessoes.db (sessões ADK), fora do Git
```

## Arquitetura

| Agente | Responsabilidade | Como é acionado | Tools |
|---|---|---|---|
| `assistente` (principal) | Conversa e encaminha cada pedido. Não acessa dados, não tem o regulamento nas instruções. | Raiz do `App`, recebe toda mensagem nova. | `regulamento` (AgentTool) |
| `reservas` | Disponibilidade, listar, reservar e cancelar reservas de áreas comuns. | `sub_agents` do principal (transferência). | `listar_areas`, `consultar_disponibilidade`, `listar_minhas_reservas`, `reservar_area`, `cancelar_reserva` |
| `visitantes` | Listar e autorizar visitantes. | `sub_agents` do principal (transferência). | `listar_meus_visitantes`, `autorizar_visitante` |
| `regulamento` | Responde dúvidas sobre o regulamento. | `AgentTool` do principal. | `listar_capitulos`, `ler_capitulo` |

Por que cada forma de acionamento:

- **`reservas` e `visitantes` como sub-agentes (transferência):** são eles que chamam as tools que pedem confirmação. Com a transferência, o pedido de confirmação (`adk_request_confirmation`) fica gravado na sessão com o especialista como autor. Quando a resposta chega pela rota de confirmações, o Runner escolhe como agente a rodar o último autor transferível (`_agent_router.find_agent_to_run`), que é o especialista dono da tool. O processador de confirmação desse especialista executa a tool aprovada. Num `AgentTool`, a execução roda numa sessão em memória separada e a resposta não teria como voltar ao agente certo.
- **`regulamento` como `AgentTool`:** o `AgentTool` roda o especialista num `Runner` próprio com `InMemorySessionService`. O capítulo lido pela tool fica nessa sessão descartável, e só a resposta final, curta, volta ao histórico da sessão do morador. Assim o texto do regulamento não acompanha as mensagens seguintes.

## Garantias

### Garantia 1: cobrança ou acesso só com confirmação

- `src/aurora/tools.py`, no fim do arquivo:
  ```python
  FunctionTool(reservar_area, require_confirmation=_gera_cobranca),
  FunctionTool(autorizar_visitante, require_confirmation=True),
  ```
  `_gera_cobranca` decide só pela taxa da área no banco (regra de negócio 2). Autorizar visitante (regra de negócio 3) sempre pede confirmação. Reservar a quadra (taxa 0) e cancelar não pedem.
- O ADK interrompe a tool antes de executá-la e grava na sessão uma chamada `adk_request_confirmation`. A tool só roda quando chega um `FunctionResponse` com esse id. Nada que o morador escreva no chat produz esse `FunctionResponse`. Só a API produz, em `_resposta_confirmacao`.
- `src/aurora/api.py`, `_pendentes`: as pendências são calculadas a partir dos eventos gravados na sessão, ou seja, as chamadas `adk_request_confirmation` ainda sem resposta. `responder_confirmacao` devolve `409` para qualquer id fora dessa lista: inexistente, de outra sessão ou já respondido. Como a resposta fica gravada como evento, o mesmo id nunca é aceito duas vezes e a ação executa uma vez só.
- Mensagem nova com pendência em aberto: `enviar_mensagem` nega as pendências antes de processar o texto (`_resposta_confirmacao(i, False)`). Nada executa sem aprovação e nenhuma pendência fica presa.

### Garantia 2: cada sessão pertence a um apartamento

- `src/aurora/api.py`, `criar_sessao`: `state={"apartamento": body.apartamento}` é gravado uma única vez, na criação da sessão.
- `src/aurora/tools.py`, `_apartamento`: `return tool_context.state["apartamento"]`. Nenhuma tool tem parâmetro de apartamento, então o modelo não tem onde passar outro. Nenhuma tool escreve no state.
- `src/aurora/db.py`: todas as consultas e gravações de reservas e visitantes filtram por esse apartamento (`WHERE apartamento = ?`). `cancelar_reserva` só encontra reservas do próprio apartamento.
- `consultar_disponibilidade` e a recusa de `reservar_area` devolvem só livre ou ocupada, sem código nem apartamento. Dado de outro apartamento nunca entra em resposta de tool, e por isso não chega ao modelo nem aos eventos.

### Garantia 3: nada se perde no reinício

- `src/aurora/api.py`: `DatabaseSessionService(db.SESSOES_URL, ...)` grava sessões e eventos em `var/sessoes.db` (SQLite com `aiosqlite`). A mesma sessão continua depois de reiniciar, inclusive uma confirmação pedida antes do reinício e aprovada depois (testado).
- `src/aurora/db.py`: reservas e visitantes ficam em `var/aurora.db`. A API só restaura os dados sozinha na primeira subida, quando o banco está vazio.
- Códigos de reserva: a tabela `codigos` usa `AUTOINCREMENT`, que nunca reaproveita um número, e reservas canceladas continuam na tabela (`ativa = 0`). Os códigos novos (`AUR-00001`, ...) nunca repetem os dos dados iniciais (`RSV-*`) nem uns aos outros (regra de negócio 5).

### Garantia 4: o regulamento é consultado, não carregado

- `src/aurora/agents.py`: a instrução do `assistente` não contém o regulamento. Ele só tem `tools=[AgentTool(regulamento)]`.
- `src/aurora/regulamento.py`: o arquivo é fatiado por capítulo (`## `). `ler_capitulo(numero)` devolve um único capítulo e não existe tool que devolva o texto inteiro.
- O capítulo lido fica na sessão em memória do `AgentTool` (ver Arquitetura). Na sessão do morador entram só a chamada à tool `regulamento`, com a pergunta, e a resposta curta do especialista.

### Garantia 5: dois moradores, uma reserva

- `src/aurora/db.py`, `SCHEMA`:
  ```sql
  CREATE UNIQUE INDEX IF NOT EXISTS reserva_ativa_unica
      ON reservas(area, data) WHERE ativa = 1;
  ```
  Esse índice único parcial faz o próprio SQLite recusar uma segunda reserva ativa para a mesma área e data no instante do `INSERT`, mesmo com duas aprovações simultâneas. O SQLite serializa as escritas e a segunda falha na constraint.
- `criar_reserva`: o `INSERT` roda dentro de `BEGIN IMMEDIATE`. O `sqlite3.IntegrityError` vira `None`, e a tool responde `{"reservado": False, "motivo": "A data já está ocupada para esta área."}`. É uma resposta normal: a rota responde `200` e não há erro de servidor.
- Não há "conferir antes de gravar": a exclusividade vem só da constraint. `_gera_cobranca` também não olha a agenda, porque o ADK reavalia essa função na aprovação e o resultado não pode mudar entre o pedido e a resposta.

## Como rodar

Pré-requisitos: Python 3.12+ e [uv](https://docs.astral.sh/uv/). Não há serviço externo: o armazenamento é SQLite em `var/`.

1. Configure a chave:
   ```bash
   cp .env.example .env
   ```
   | Variável | Valor |
   |---|---|
   | `GOOGLE_API_KEY` | chave do Google AI Studio |
   | `GOOGLE_GENAI_USE_VERTEXAI` | `FALSE` |
   | `GEMINI_MODEL` | opcional, padrão `gemini-3.1-flash-lite` |

2. Instale:
   ```bash
   uv sync
   ```

3. Restaure os dados. O comando volta reservas e visitantes ao estado de `dados/` e apaga as sessões. Rode com a API parada:
   ```bash
   uv run aurora-restore
   ```

4. Suba a API em `http://localhost:8000`:
   ```bash
   uv run aurora-api
   ```

O nível gratuito do AI Studio limita requisições por minuto. O modelo está configurado para retentar `429` e `503` com espera exponencial (`retry_options` em `agents.py`), então algumas respostas podem demorar.
