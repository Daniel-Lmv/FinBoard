"""
Multiagente emergente reativo, coordenado pelo blackboard.

1. Coletores: executam as consultas financeiras e publicam cada
   evidência no blackboard assim que ela chega. A fila começa com as
   mesmas consultas do workflow fixo, mas os pedidos do enxame entram
   na fila e, quando apoiados por outro agente, passam na frente.
2. Enxame: agentes com perspectivas diferentes e SEM ferramentas
   financeiras. Cada agente é acionado quando surge no blackboard um
   evento que interessa à sua perspectiva. Ele pode propor, apoiar ou
   contestar hipóteses, relacionar evidências e pedir novas consultas.

Não há supervisor: o que é coletado, em que ordem, e o que vira a
conclusão emerge dos registros que os agentes deixam no blackboard.
A investigação termina quando o blackboard estabiliza (nenhum evento
novo e fila vazia), quando o orçamento acaba ou no limite de ciclos.

Cada evento é repassado a `on_event`, o que permite à interface
mostrar o blackboard ao vivo.
"""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Literal

from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, dynamic_prompt
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError

from src import workflow as wf
from src.blackboard import Blackboard
from src.config import model
from src.guardrails import (
    MAX_FINANCIAL_CALLS,
    ExecutionBudget,
    GuardrailError,
    sanitize_external_data,
    validate_input,
    validate_tool_call,
)
from src.message_utils import extract_text
from src.multi_agent import get_message_tokens, get_tool_calls
from src.prompts import EMERGENT_REACTIVE_PROMPT
from src.report import compact_data, format_evidences, generate_report
from src.tools import (
    get_economic_indicator,
    get_financial_news,
    get_stock_history,
    get_stock_performance,
)

MAX_TICKS = 6
COLLECT_PER_TICK = 3
MAX_AGENT_STEPS = 10
MAX_PROPOSALS_PER_ACTIVATION = 2
MAX_REQUESTS_PER_AGENT = 2
MAX_CLAIMS_PER_ACTIVATION = 2
MAX_NEWS_IN_PROMPT = 12
EVIDENCE_PREVIEW_CHARS = 900

FINANCIAL_TOOLS = {
    tool_.name: tool_
    for tool_ in (
        get_stock_performance,
        get_stock_history,
        get_financial_news,
        get_economic_indicator,
    )
}

REQUEST_KINDS = {
    "desempenho": "get_stock_performance",
    "historico": "get_stock_history",
    "noticias": "get_financial_news",
    "indicador": "get_economic_indicator",
}

STOCK_TOOLS = {"get_stock_performance", "get_stock_history"}
CONTEXT_TOOLS = {"get_financial_news", "get_economic_indicator"}

# Modo padrão (como no notebook 21): agentes idênticos, sem papéis.
# A simetria é quebrada pelo ambiente: quem reserva uma evidência
# primeiro (claim_evidence) fica com ela, e a especialização, se
# houver, aparece no que cada agente acaba fazendo.
IDENTICAL_PERSPECTIVE = (
    "Você é igual aos outros agentes: mesmas ferramentas, mesmas "
    "instruções e nenhum papel definido. Escolha onde contribuir olhando "
    "o blackboard. Use claim_evidence para reservar as evidências que vai "
    "examinar a fundo e prefira as que ninguém reservou. A reserva não "
    "proíbe ninguém de comentar uma evidência: ela só mostra quem está "
    "cuidando dela."
)

ALL_EVIDENCE_TOOLS = STOCK_TOOLS | CONTEXT_TOOLS

# Variante com papéis definidos por nós (run_emergent(roles=True)),
# mantida para comparar especialização imposta × emergente.
ROLE_PROFILES = [
    {
        "name": "Agent-Mercado",
        "perspective": (
            "Você analisa o comportamento do preço: retorno, volatilidade, "
            "volume e os pregões com maiores variações. Proponha hipóteses "
            "que partam dos números do ativo e peça dados de preço quando "
            "um subperíodo precisar ser examinado."
        ),
        # Tipos de evento que acionam o agente. Para evidências,
        # também as ferramentas de origem que interessam.
        "interests": {"hipotese", "contestacao", "relacao", "pedido"},
        "evidence_tools": STOCK_TOOLS,
    },
    {
        "name": "Agent-Contexto",
        "perspective": (
            "Você analisa o contexto: notícias e indicadores (Selic, IPCA e "
            "dólar). Relacione acontecimentos às variações de preço, "
            "respeitando as datas, e peça notícias ou indicadores quando "
            "uma variação importante não tiver explicação no blackboard."
        ),
        "interests": {"hipotese", "contestacao", "relacao", "pedido"},
        "evidence_tools": STOCK_TOOLS | CONTEXT_TOOLS,
    },
    {
        "name": "Agent-Cetico",
        "perspective": (
            "Seu papel é testar o que os outros registram: procure erros de "
            "data, associações sem sustentação e evidências que contradizem "
            "hipóteses ou relações. Quando faltar um dado para refutar ou "
            "confirmar algo, peça-o. Só proponha uma hipótese própria se "
            "encontrar uma explicação melhor."
        ),
        "interests": {"hipotese", "apoio", "relacao", "pedido"},
        "evidence_tools": set(),
    },
]
SWARM_PROFILES = ROLE_PROFILES

EVIDENCE_CATEGORY = {
    "get_stock_performance": "preco",
    "get_stock_history": "preco",
    "get_financial_news": "noticias",
    "get_economic_indicator": "indicadores",
}

# Tipos de evento que os agentes produzem (os demais são do sistema).
AGENT_EVENT_TYPES = {
    "hipotese",
    "apoio",
    "contestacao",
    "relacao",
    "pedido",
    "apoio_pedido",
    "reserva",
}


class ReactiveBoard:
    """Estado compartilhado do enxame: eventos, hipóteses, relações,
    pedidos de investigação e a fila de coleta."""

    def __init__(
        self,
        board: Blackboard,
        parameters: dict,
        on_event: Callable[[dict], None] | None = None,
    ):
        self.board = board
        self.parameters = parameters
        self.on_event = on_event
        self.lock = threading.RLock()
        self.events_path = board.path.with_suffix(".events.jsonl")

        self.events = []
        self.tick = 0
        self.hypotheses = {}
        self.relations = []
        self.requests = {}
        self.seeds = []
        self.queued_keys = set()

        self.proposals = {}
        self.requests_by_agent = {}
        self.claims = {}
        self.claims_tick = {}

    # ----- eventos -------------------------------------------------

    def emit(self, agent: str, kind: str, text: str, **extra) -> dict:
        with self.lock:
            event = {
                "seq": len(self.events) + 1,
                "tick": self.tick,
                "time": datetime.now().strftime("%H:%M:%S"),
                "agent": agent,
                "type": kind,
                "text": text,
                **extra,
            }
            self.events.append(event)

        if kind not in ("agente_ativo", "agente_fim"):
            self.board.write(agent, f"{kind.upper()}: {text}"[:1000])

        with self.lock:
            with self.events_path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")

        if self.on_event is not None:
            try:
                self.on_event(dict(event))
            except Exception as error:
                print(f"[Blackboard] Falha ao repassar evento: {error}")

        return event

    def last_seq(self) -> int:
        with self.lock:
            return len(self.events)

    def events_after(self, seq: int) -> list:
        with self.lock:
            return list(self.events[seq:])

    # ----- referências ---------------------------------------------

    def valid_refs(self, refs) -> list:
        evidences = self.board.get_evidences()
        clean = []
        for ref in refs or []:
            ref = str(ref).strip().upper()
            base = ref.split("-")[0]
            if base not in evidences or ref in clean:
                continue
            if "-N" in ref:
                news = evidences[base]["data"].get("news", [])
                try:
                    index = int(ref.split("-N")[1])
                except ValueError:
                    continue
                if not 1 <= index <= len(news):
                    continue
            clean.append(ref)
        return clean

    # ----- hipóteses -----------------------------------------------

    def propose(self, agent: str, text: str, refs) -> str:
        text = " ".join(str(text).split())
        if not text or len(text) > 400:
            return "Hipótese vazia ou longa demais (máximo de 400 caracteres)."
        refs = self.valid_refs(refs)
        if not refs:
            return "Cite ao menos uma evidência existente, como E001 ou E003-N2."
        with self.lock:
            count = self.proposals.get(agent, 0)
            if count >= MAX_PROPOSALS_PER_ACTIVATION:
                return (
                    "Limite de hipóteses neste acionamento. "
                    "Avalie ou relacione o que já está no blackboard."
                )
            hypothesis_id = f"H{len(self.hypotheses) + 1}"
            self.hypotheses[hypothesis_id] = {
                "id": hypothesis_id,
                "author": agent,
                "text": text,
                "evidences": refs,
                "tick": self.tick,
                "supports": {},
                "contests": {},
            }
            self.proposals[agent] = count + 1
        self.emit(agent, "hipotese", text, id=hypothesis_id, refs=refs)
        return f"Hipótese {hypothesis_id} registrada."

    def evaluate(self, agent, hypothesis_id, stance, reason, refs) -> str:
        hypothesis_id = str(hypothesis_id).strip().upper()
        reason = " ".join(str(reason).split())
        if stance not in ("apoia", "contesta"):
            return "Use 'apoia' ou 'contesta'."
        if not reason or len(reason) > 300:
            return "Justifique em até 300 caracteres."
        refs = self.valid_refs(refs)
        with self.lock:
            hypothesis = self.hypotheses.get(hypothesis_id)
            if hypothesis is None:
                return "Hipótese não encontrada."
            if hypothesis["author"] == agent:
                return "Você não pode avaliar a própria hipótese."
            hypothesis["supports"].pop(agent, None)
            hypothesis["contests"].pop(agent, None)
            target = (
                hypothesis["supports"]
                if stance == "apoia"
                else hypothesis["contests"]
            )
            target[agent] = {"reason": reason, "evidences": refs, "tick": self.tick}
        kind = "apoio" if stance == "apoia" else "contestacao"
        self.emit(agent, kind, reason, target=hypothesis_id, refs=refs)
        return f"Avaliação de {hypothesis_id} registrada."

    # ----- reservas (quebra de simetria pelo ambiente) ---------------

    def claim(self, agent: str, evidence_id: str, reason: str) -> str:
        evidence_id = str(evidence_id).strip().upper().split("-")[0]
        reason = " ".join(str(reason).split())
        if not reason or len(reason) > 300:
            return "Diga em até 300 caracteres o que vai examinar."
        evidences = self.board.get_evidences()
        if evidence_id not in evidences:
            return "Evidência não encontrada."
        # Conferir e reservar juntos, sem outra thread no meio.
        with self.lock:
            owner = self.claims.get(evidence_id)
            if owner == agent:
                return f"{evidence_id} já está reservada para você."
            if owner is not None:
                return f"{evidence_id} já está reservada por {owner}."
            count = self.claims_tick.get(agent, 0)
            if count >= MAX_CLAIMS_PER_ACTIVATION:
                return "Limite de reservas neste acionamento. Trabalhe no que já reservou."
            self.claims[evidence_id] = agent
            self.claims_tick[agent] = count + 1
        self.emit(
            agent,
            "reserva",
            reason,
            target=evidence_id,
            refs=[evidence_id],
            tool=evidences[evidence_id].get("tool"),
        )
        return f"{evidence_id} está reservada para você."

    # ----- relações ------------------------------------------------

    def link(self, agent, source, target, relation, reason) -> str:
        if relation not in ("coincide", "reforca", "contradiz"):
            return "Use 'coincide', 'reforca' ou 'contradiz'."
        reason = " ".join(str(reason).split())
        if not reason or len(reason) > 300:
            return "Justifique em até 300 caracteres."
        refs = self.valid_refs([source, target])
        if len(refs) != 2:
            return "Informe duas evidências diferentes e existentes."
        with self.lock:
            for existing in self.relations:
                if set(existing["refs"]) == set(refs) and existing["relation"] == relation:
                    return f"Relação já registrada por {existing['agent']}."
            relation_id = f"R{len(self.relations) + 1}"
            self.relations.append(
                {
                    "id": relation_id,
                    "agent": agent,
                    "refs": refs,
                    "relation": relation,
                    "reason": reason,
                    "tick": self.tick,
                }
            )
        self.emit(
            agent,
            "relacao",
            reason,
            id=relation_id,
            refs=refs,
            relation=relation,
        )
        return f"Relação {relation_id} registrada."

    # ----- pedidos de investigação ---------------------------------

    def _describe(self, tool_name: str, arguments: dict) -> str:
        period = f"{arguments['start_date']} a {arguments['end_date']}"
        if tool_name == "get_financial_news":
            return f"notícias '{arguments['query']}' ({period})"
        if tool_name == "get_economic_indicator":
            return f"indicador {arguments['indicator']} ({period})"
        label = "desempenho" if tool_name == "get_stock_performance" else "histórico"
        return f"{label} de {arguments['ticker']} ({period})"

    def request(self, agent, kind, start_date, end_date, reason, query, indicator) -> str:
        reason = " ".join(str(reason).split())
        if not reason or len(reason) > 300:
            return "Justifique o pedido em até 300 caracteres."
        tool_name = REQUEST_KINDS.get(kind)
        if tool_name is None:
            return "Tipo de pedido inválido."

        arguments = {"start_date": start_date, "end_date": end_date}
        if tool_name in STOCK_TOOLS:
            # O enxame investiga apenas o ativo do objetivo.
            arguments["ticker"] = self.parameters["ticker"]
        elif tool_name == "get_financial_news":
            arguments["query"] = query or self.parameters["news_query"]
            arguments["limit"] = 5
        else:
            arguments["indicator"] = indicator

        try:
            arguments = validate_tool_call(tool_name, arguments)
        except GuardrailError as error:
            self.emit(agent, "pedido_recusado", f"{kind}: {error}")
            return f"Pedido recusado pelos guardrails: {error}"

        key = self.board.make_query_key(tool_name, arguments)
        with self.lock:
            if key in self.board.cache:
                return (
                    "Esse dado já está no blackboard como "
                    f"{self.board.cache[key]}."
                )
            for existing in self.requests.values():
                if existing["key"] == key:
                    return (
                        f"Já existe o pedido {existing['id']}. "
                        "Use support_request para apoiá-lo."
                    )
            if key in self.queued_keys:
                return "Esse dado já está na fila dos coletores."
            count = self.requests_by_agent.get(agent, 0)
            if count >= MAX_REQUESTS_PER_AGENT:
                return "Você já fez o máximo de pedidos. Apoie os pedidos dos outros."
            request_id = f"P{len(self.requests) + 1}"
            description = self._describe(tool_name, arguments)
            self.requests[request_id] = {
                "id": request_id,
                "author": agent,
                "tool": tool_name,
                "arguments": arguments,
                "key": key,
                "reason": reason,
                "description": description,
                "supporters": {},
                "status": "pendente",
                "evidence": None,
                "seq": len(self.events) + 1,
            }
            self.requests_by_agent[agent] = count + 1
        self.emit(
            agent,
            "pedido",
            f"{description}: {reason}",
            id=request_id,
            description=description,
            tool=tool_name,
        )
        return f"Pedido {request_id} registrado. Ele será atendido conforme o apoio do grupo."

    def support_request(self, agent, request_id, reason) -> str:
        request_id = str(request_id).strip().upper()
        reason = " ".join(str(reason).split())
        if not reason or len(reason) > 300:
            return "Justifique em até 300 caracteres."
        with self.lock:
            request = self.requests.get(request_id)
            if request is None:
                return "Pedido não encontrado."
            if request["author"] == agent:
                return "Você não pode apoiar o próprio pedido."
            if request["status"] != "pendente":
                return f"O pedido já está {request['status']}."
            request["supporters"][agent] = reason
        self.emit(agent, "apoio_pedido", reason, target=request_id)
        return f"Apoio ao pedido {request_id} registrado."

    # ----- fila de coleta ------------------------------------------

    def add_seed(self, tool_name: str, arguments: dict) -> None:
        key = self.board.make_query_key(tool_name, arguments)
        with self.lock:
            self.seeds.append({"tool": tool_name, "arguments": arguments, "key": key})
            self.queued_keys.add(key)

    def next_jobs(self, limit: int) -> list:
        """Prioridade emergente: pedidos apoiados por outro agente,
        depois a coleta inicial, depois os pedidos sem apoio."""
        with self.lock:
            pending = [r for r in self.requests.values() if r["status"] == "pendente"]
            supported = sorted(
                (r for r in pending if r["supporters"]),
                key=lambda r: (-len(r["supporters"]), r["seq"]),
            )
            unsupported = sorted(
                (r for r in pending if not r["supporters"]),
                key=lambda r: r["seq"],
            )
            jobs = []
            for request in supported:
                if len(jobs) == limit:
                    break
                request["status"] = "em coleta"
                jobs.append({**request, "request": request["id"]})
            while self.seeds and len(jobs) < limit:
                jobs.append({**self.seeds.pop(0), "request": None})
            for request in unsupported:
                if len(jobs) == limit:
                    break
                request["status"] = "em coleta"
                jobs.append({**request, "request": request["id"]})
            return jobs

    def has_pending_jobs(self) -> bool:
        with self.lock:
            return bool(self.seeds) or any(
                r["status"] == "pendente" for r in self.requests.values()
            )

    def finish_request(self, request_id, status, evidence_id=None) -> None:
        if request_id is None:
            return
        with self.lock:
            request = self.requests[request_id]
            request["status"] = status
            request["evidence"] = evidence_id

    def cancel_pending(self, reason: str) -> None:
        with self.lock:
            pending = [r for r in self.requests.values() if r["status"] == "pendente"]
            for request in pending:
                request["status"] = "não atendido"
        for request in pending:
            self.emit(
                "Coletores",
                "pedido_nao_atendido",
                f"{request['description']}: {reason}",
                target=request["id"],
            )

    # ----- visões para os agentes e o relatório --------------------

    def state_view(self) -> str:
        with self.lock:
            view = {
                "hipoteses": [
                    {
                        "id": h["id"],
                        "autor": h["author"],
                        "hipotese": h["text"],
                        "evidencias": h["evidences"],
                        "apoios": {a: v["reason"] for a, v in h["supports"].items()},
                        "contestacoes": {a: v["reason"] for a, v in h["contests"].items()},
                    }
                    for h in self.hypotheses.values()
                ],
                "relacoes": [
                    {
                        "id": r["id"],
                        "agente": r["agent"],
                        "evidencias": r["refs"],
                        "relacao": r["relation"],
                        "motivo": r["reason"],
                    }
                    for r in self.relations
                ],
                "pedidos": [
                    {
                        "id": r["id"],
                        "autor": r["author"],
                        "dado": r["description"],
                        "motivo": r["reason"],
                        "apoios": list(r["supporters"]),
                        "status": r["status"],
                        "evidencia": r["evidence"],
                    }
                    for r in self.requests.values()
                ],
                "reservas": dict(self.claims),
                "coleta_inicial_pendente": [
                    self._describe(s["tool"], s["arguments"]) for s in self.seeds
                ],
            }
        return json.dumps(view, ensure_ascii=False, indent=1)

    def decide(self) -> list:
        """Sustentada: apoio de outro agente e mais apoios (autor
        incluído) do que contestações."""
        decision = []
        with self.lock:
            for h in self.hypotheses.values():
                support = 1 + len(h["supports"])
                contest = len(h["contests"])
                sustained = len(h["supports"]) >= 1 and support > contest
                decision.append(
                    {
                        **h,
                        "support_count": support,
                        "contest_count": contest,
                        "status": "sustentada" if sustained else "não sustentada",
                    }
                )
        decision.sort(key=lambda h: (h["status"] != "sustentada", -h["support_count"]))
        return decision


@dataclass
class EmergentContext:
    name: str
    board: Blackboard
    swarm: ReactiveBoard
    perspective: str = ""
    news: list = field(default_factory=list)
    budget_left: int = 0


@tool
def propose_hypothesis(
    text: str,
    evidence_ids: list[str],
    runtime: ToolRuntime[EmergentContext],
) -> str:
    """
    Propõe uma hipótese sobre um fator associado ao comportamento
    do ativo. Cite as evidências que a sustentam, como E001 ou E003-N2.
    """
    context = runtime.context
    return context.swarm.propose(context.name, text, evidence_ids)


@tool
def evaluate_hypothesis(
    hypothesis_id: str,
    stance: Literal["apoia", "contesta"],
    reason: str,
    evidence_ids: list[str],
    runtime: ToolRuntime[EmergentContext],
) -> str:
    """
    Apoia ou contesta a hipótese de outro agente, com uma
    justificativa curta e as evidências usadas.
    """
    context = runtime.context
    return context.swarm.evaluate(context.name, hypothesis_id, stance, reason, evidence_ids)


@tool
def link_evidences(
    source_id: str,
    target_id: str,
    relation: Literal["coincide", "reforca", "contradiz"],
    reason: str,
    runtime: ToolRuntime[EmergentContext],
) -> str:
    """
    Registra uma relação entre duas evidências, como uma notícia
    (E003-N2) que coincide com o pior pregão (E001).
    """
    context = runtime.context
    return context.swarm.link(context.name, source_id, target_id, relation, reason)


@tool
def request_investigation(
    kind: Literal["desempenho", "historico", "noticias", "indicador"],
    start_date: str,
    end_date: str,
    reason: str,
    runtime: ToolRuntime[EmergentContext],
    query: str = "",
    indicator: Literal["", "selic", "ipca", "dolar"] = "",
) -> str:
    """
    Pede aos coletores um dado que falta para testar uma hipótese.
    Datas no formato YYYY-MM-DD. Para notícias, informe query;
    para indicador, informe selic, ipca ou dolar. Desempenho e
    histórico são sempre do ativo investigado.
    """
    context = runtime.context
    return context.swarm.request(
        context.name, kind, start_date, end_date, reason, query, indicator
    )


@tool
def support_request(
    request_id: str,
    reason: str,
    runtime: ToolRuntime[EmergentContext],
) -> str:
    """
    Apoia o pedido de investigação de outro agente (como P1).
    Pedidos apoiados são atendidos antes dos demais.
    """
    context = runtime.context
    return context.swarm.support_request(context.name, request_id, reason)


@tool
def read_evidence(
    evidence_id: str,
    runtime: ToolRuntime[EmergentContext],
) -> dict:
    """
    Consulta os dados originais de uma evidência do blackboard.

    Args:
        evidence_id: Identificador, como E001.
    """
    result = runtime.context.board.get_evidence(evidence_id.split("-")[0])
    return sanitize_external_data(result)


@tool
def claim_evidence(
    evidence_id: str,
    reason: str,
    runtime: ToolRuntime[EmergentContext],
) -> str:
    """
    Reserva uma evidência (como E002) para você examinar a fundo,
    para os outros agentes saberem quem está cuidando dela. Cada
    evidência só pode ser reservada por um agente. Diga o que vai examinar.
    """
    context = runtime.context
    return context.swarm.claim(context.name, evidence_id, reason)


SWARM_TOOLS = [
    claim_evidence,
    propose_hypothesis,
    evaluate_hypothesis,
    link_evidences,
    request_investigation,
    support_request,
    read_evidence,
]


def summarize_evidence(evidence_id: str, evidence: dict) -> str:
    data = compact_data(evidence["data"])
    if evidence["tool"] == "get_financial_news":
        news = data.get("news", [])[:MAX_NEWS_IN_PROMPT]
        for index, item in enumerate(news, start=1):
            if isinstance(item, dict):
                item["reference"] = f"{evidence_id}-N{index}"
                item.pop("summary", None)
        data["news"] = news
        limit = EVIDENCE_PREVIEW_CHARS * 2
    else:
        limit = EVIDENCE_PREVIEW_CHARS
    text = json.dumps(
        {
            "id": evidence_id,
            "tool": evidence["tool"],
            "arguments": evidence["arguments"],
            "data": data,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return text[:limit]


def format_new_events(events: list) -> str:
    if not events:
        return "(nada novo)"
    lines = []
    for event in events:
        if event["type"] in ("agente_ativo", "agente_fim", "ciclo"):
            continue
        label = event.get("id") or event.get("target") or ""
        lines.append(f"- [{event['agent']}] {event['type']} {label}: {event['text']}")
    return "\n".join(lines) or "(nada novo)"


@dynamic_prompt
def swarm_prompt(request: ModelRequest) -> str:
    context = request.runtime.context
    swarm = context.swarm
    evidences = swarm.board.get_evidences()
    summary = "\n".join(
        summarize_evidence(evidence_id, evidence)
        for evidence_id, evidence in evidences.items()
    )
    return f"""
{EMERGENT_REACTIVE_PROMPT}

AGENTE:
{context.name}

SUA PERSPECTIVA:
{context.perspective}

PARÂMETROS DA INVESTIGAÇÃO:
{json.dumps(swarm.parameters, ensure_ascii=False)}

CICLO:
{swarm.tick} de {MAX_TICKS}. Orçamento de consultas restante: {context.budget_left}

NOVIDADES DESDE O SEU ÚLTIMO ACIONAMENTO:
<news>
{sanitize_external_data(format_new_events(context.news))}
</news>

EVIDÊNCIAS NO BLACKBOARD (prévia; use read_evidence para ver tudo):
<evidences>
{sanitize_external_data(summary) or "(nenhuma ainda)"}
</evidences>

ESTADO DO BLACKBOARD:
<board>
{sanitize_external_data(swarm.state_view())}
</board>
"""


def activation_reason(profile: dict, events: list) -> list:
    """Eventos novos, de outros agentes, que interessam ao perfil."""
    relevant = []
    for event in events:
        if event["agent"] == profile["name"]:
            continue
        if event["type"] == "evidencia":
            if event.get("tool") in profile["evidence_tools"]:
                relevant.append(event)
        elif event["type"] in profile["interests"]:
            relevant.append(event)
    return relevant


def run_swarm_agent(
    profile: dict,
    objective: str,
    board: Blackboard,
    swarm: ReactiveBoard,
    news: list,
    budget_left: int,
    trigger: list,
) -> dict:
    start_time = time.perf_counter()

    context = EmergentContext(
        name=profile["name"],
        board=board,
        swarm=swarm,
        perspective=profile["perspective"],
        news=news,
        budget_left=budget_left,
    )

    reasons = ", ".join(
        sorted({f"{e['type']} {e.get('id') or e.get('target') or ''}".strip() for e in trigger})
    )
    swarm.emit(profile["name"], "agente_ativo", f"acionado por: {reasons}")

    agent = create_agent(
        model=model,
        tools=SWARM_TOOLS,
        context_schema=EmergentContext,
        middleware=[swarm_prompt],
    )

    messages = []
    status = "completed"
    error_message = None

    try:
        for state in agent.stream(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            f"Objetivo da investigação: {objective}\n"
                            "Há novidades no blackboard. Reaja com o que você "
                            "pode acrescentar ao que já está lá, ou encerre "
                            "explicando o motivo."
                        ),
                    }
                ]
            },
            context=context,
            config={"recursion_limit": MAX_AGENT_STEPS},
            stream_mode="values",
        ):
            messages = state.get("messages", [])

    except GraphRecursionError:
        # Limite de passos atingido: o que o agente fez continua no blackboard.
        pass

    except Exception as error:
        status = "error"
        error_message = str(error)
        print(f"[{profile['name']}] Erro: {error_message}")

    final_analysis = ""
    if messages and isinstance(messages[-1], AIMessage):
        final_analysis = extract_text(messages[-1])

    swarm.emit(
        profile["name"],
        "agente_fim",
        (final_analysis or ("falha" if status == "error" else "concluiu"))[:300],
    )

    return {
        "agent": profile["name"],
        "status": status,
        "error": error_message,
        "duration": round(time.perf_counter() - start_time, 2),
        "final_analysis": final_analysis,
        "tokens": get_message_tokens(messages),
        "tool_calls": get_tool_calls(messages),
    }


def execute_job(job: dict, board: Blackboard, swarm: ReactiveBoard, budget: ExecutionBudget, counters: dict) -> None:
    tool_name = job["tool"]
    arguments = job["arguments"]
    collector = f"Coletor-{tool_name}"
    description = swarm._describe(tool_name, arguments)
    origin = f" (pedido {job['request']})" if job["request"] else ""

    counters["tool_calls"].append({"name": tool_name, "args": arguments})

    try:
        budget.consume()
        arguments = validate_tool_call(tool_name, arguments)
    except GuardrailError as error:
        counters["guardrail_blocks"] += 1
        counters["errors"].append({"tool": tool_name, "arguments": arguments, "error": str(error)})
        swarm.finish_request(job["request"], "recusado")
        swarm.emit(collector, "falha", f"{description}{origin}: {error}", target=job["request"])
        return

    swarm.emit(collector, "coleta", f"buscando {description}{origin}", target=job["request"])

    query = board.begin_query(collector, tool_name, arguments)
    if query["status"] == "cached":
        evidence_id = query["evidence"]["id"]
        swarm.finish_request(job["request"], "atendido", evidence_id)
        return
    if query["status"] == "busy":
        swarm.finish_request(job["request"], "pendente")
        return

    try:
        result = FINANCIAL_TOOLS[tool_name].invoke(arguments)
        if not isinstance(result, dict):
            result = {"success": False, "error": "Resultado financeiro inválido."}
    except Exception as error:
        result = {"success": False, "error": str(error)}

    outcome = board.finish_query(query["key"], collector, tool_name, arguments, result)

    if outcome["status"] != "collected":
        counters["errors"].append(
            {"tool": tool_name, "arguments": arguments, "error": result.get("error", "Erro desconhecido.")}
        )
        swarm.finish_request(job["request"], "falhou")
        swarm.emit(
            collector,
            "falha",
            f"{description}{origin}: {result.get('error', 'erro desconhecido')}"[:300],
            target=job["request"],
        )
        return

    evidence = outcome["evidence"]
    swarm.finish_request(job["request"], "atendido", evidence["id"])
    swarm.emit(
        collector,
        "evidencia",
        f"{description}{origin}",
        id=evidence["id"],
        tool=tool_name,
        target=job["request"],
    )


def format_decision(decision: list, swarm: ReactiveBoard) -> str:
    sustained = [h for h in decision if h["status"] == "sustentada"]
    rejected = [h for h in decision if h["status"] != "sustentada"]

    def line(h):
        supporters = ", ".join(h["supports"]) or "nenhum"
        contests = "; ".join(f"{agent}: {value['reason']}" for agent, value in h["contests"].items())
        text = f"- {h['id']} ({h['author']}; apoio: {supporters}): {h['text']} [{', '.join(h['evidences'])}]"
        if contests:
            text += f" | Contestações: {contests}"
        return text

    parts = ["HIPÓTESES SUSTENTADAS PELO ENXAME:"]
    parts += [line(h) for h in sustained] or ["- nenhuma"]
    parts.append("HIPÓTESES NÃO SUSTENTADAS:")
    parts += [line(h) for h in rejected] or ["- nenhuma"]
    if swarm.relations:
        parts.append("RELAÇÕES ENTRE EVIDÊNCIAS:")
        parts += [
            f"- {r['refs'][0]} {r['relation']} {r['refs'][1]}: {r['reason']}"
            for r in swarm.relations
        ]
    return "\n".join(parts)


def build_profiles(num_agents: int, roles: bool = False) -> list:
    if not roles:
        return [
            {
                "name": f"Agent-{index + 1}",
                "perspective": IDENTICAL_PERSPECTIVE,
                "interests": {"hipotese", "apoio", "contestacao", "relacao", "pedido"},
                "evidence_tools": ALL_EVIDENCE_TOOLS,
            }
            for index in range(num_agents)
        ]
    profiles = []
    for index in range(num_agents):
        base = SWARM_PROFILES[index % len(SWARM_PROFILES)]
        name = base["name"] if index < len(SWARM_PROFILES) else f"{base['name']}-{index + 1}"
        profiles.append({**base, "name": name})
    return profiles


def measure_specialization(events: list, evidences: dict, names: list) -> dict:
    """Como o summary do notebook 21: quantas ações de cada agente caem
    em cada tipo de evidência (preço, notícias, indicadores).
    O índice é a média, entre os agentes que agiram, da fração das ações
    no tipo dominante (1/3 = espalhado; 1 = cada um no seu)."""
    table = {name: {"preco": 0, "noticias": 0, "indicadores": 0} for name in names}
    for event in events:
        agent = event.get("agent")
        if agent not in table or event["type"] not in AGENT_EVENT_TYPES:
            continue
        categories = set()
        if event.get("tool") in EVIDENCE_CATEGORY:
            categories.add(EVIDENCE_CATEGORY[event["tool"]])
        for ref in event.get("refs") or []:
            tool_name = evidences.get(str(ref).split("-")[0], {}).get("tool")
            if tool_name in EVIDENCE_CATEGORY:
                categories.add(EVIDENCE_CATEGORY[tool_name])
        for category in categories:
            table[agent][category] += 1
    shares = [max(c.values()) / sum(c.values()) for c in table.values() if sum(c.values())]
    dominant = {
        name: max(c, key=c.get) if sum(c.values()) else None
        for name, c in table.items()
    }
    return {
        "table": table,
        "dominant": dominant,
        "index": round(sum(shares) / len(shares), 2) if shares else None,
    }


def run_emergent(
    objective: str,
    num_agents: int = 3,
    max_ticks: int = MAX_TICKS,
    on_event: Callable[[dict], None] | None = None,
    roles: bool = False,
) -> dict:
    """roles=False (padrão): agentes idênticos, como no notebook 21.
    roles=True: Agent-Mercado, Agent-Contexto e Agent-Cetico."""
    objective = validate_input(objective)

    if not 2 <= num_agents <= 5:
        raise ValueError("Utilize entre 2 e 5 agentes.")

    start_time = time.perf_counter()

    board = Blackboard()

    print("\n=== INVESTIGAÇÃO MULTIAGENTE EMERGENTE (REATIVA) ===")
    print(f"Blackboard: {board.id}")
    print(f"Objetivo: {objective}\n")

    # Parâmetros: mesma extração do workflow fixo.
    state = wf.extract_parameters(
        {
            "objective": objective,
            "executed_nodes": [],
            "input_tokens": 0,
            "output_tokens": 0,
        }
    )
    parameters = state.get("parameters", {})
    input_tokens = state["input_tokens"]
    output_tokens = state["output_tokens"]

    swarm = ReactiveBoard(board, parameters, on_event=on_event)
    profiles = build_profiles(num_agents, roles)

    agents = {
        profile["name"]: {
            "agent": profile["name"],
            "status": "completed",
            "error": None,
            "duration": 0.0,
            "activations": 0,
            "final_analysis": "",
            "tokens": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
            "tool_calls": [],
        }
        for profile in profiles
    }

    counters = {"tool_calls": [], "errors": [], "guardrail_blocks": 0}
    budget = ExecutionBudget(MAX_FINANCIAL_CALLS)
    last_seen = {profile["name"]: 0 for profile in profiles}
    executed_nodes = list(state["executed_nodes"])
    ticks_run = 0
    stop_reason = ""
    report = ""
    report_error = None
    report_tokens = 0
    report_duration = 0.0
    decision = []

    swarm.emit(
        "Sistema",
        "inicio",
        objective[:300],
        agents=[p["name"] for p in profiles],
        parameters=parameters,
    )

    if state.get("error"):
        report_error = state["error"]
        swarm.emit("Sistema", "fim", f"Parâmetros inválidos: {state['error']}")

    else:
        p = parameters
        period = {"start_date": p["start_date"], "end_date": p["end_date"]}
        swarm.add_seed("get_stock_performance", {"ticker": p["ticker"], **period})
        swarm.add_seed("get_stock_history", {"ticker": p["ticker"], **period})
        swarm.add_seed("get_financial_news", {"query": p["news_query"], **period, "limit": 10})
        for indicator in ("selic", "ipca", "dolar"):
            swarm.add_seed("get_economic_indicator", {"indicator": indicator, **period})

        for tick in range(1, max_ticks + 1):
            with swarm.lock:
                swarm.tick = tick
                swarm.proposals = {}
                swarm.claims_tick = {}
            ticks_run = tick
            executed_nodes.append(f"ciclo_{tick}")
            swarm.emit("Sistema", "ciclo", f"Ciclo {tick}")
            print(f"[Enxame] Ciclo {tick}")

            # 1. Coletores atendem a fila (prioridade definida pelo enxame).
            budget_left = MAX_FINANCIAL_CALLS - budget.calls
            jobs = swarm.next_jobs(min(COLLECT_PER_TICK, budget_left))
            for job in jobs:
                execute_job(job, board, swarm, budget, counters)

            # 2. Agentes acionados pelo que é novo e lhes interessa.
            activations = []
            for profile in profiles:
                news = swarm.events_after(last_seen[profile["name"]])
                trigger = activation_reason(profile, news)
                if trigger:
                    activations.append((profile, news, trigger))
                last_seen[profile["name"]] = swarm.last_seq()

            agent_events_before = sum(
                e["type"] in AGENT_EVENT_TYPES for e in swarm.events_after(0)
            )

            if activations:
                budget_left = MAX_FINANCIAL_CALLS - budget.calls
                with ThreadPoolExecutor(max_workers=min(3, len(activations))) as executor:
                    futures = [
                        executor.submit(
                            run_swarm_agent,
                            profile,
                            objective,
                            board,
                            swarm,
                            news,
                            budget_left,
                            trigger,
                        )
                        for profile, news, trigger in activations
                    ]
                    for future in futures:
                        result = future.result()
                        entry = agents[result["agent"]]
                        entry["activations"] += 1
                        entry["duration"] = round(entry["duration"] + result["duration"], 2)
                        entry["tool_calls"].extend(result["tool_calls"])
                        for key in ("input_tokens", "output_tokens", "total_tokens"):
                            entry["tokens"][key] += result["tokens"][key]
                        if result["final_analysis"]:
                            entry["final_analysis"] = result["final_analysis"]
                        if result["status"] == "error":
                            entry["status"] = "error"
                            entry["error"] = result["error"]

            agent_events_after = sum(
                e["type"] in AGENT_EVENT_TYPES for e in swarm.events_after(0)
            )
            budget_left = MAX_FINANCIAL_CALLS - budget.calls

            # 3. Critérios de parada.
            if budget_left <= 0 and swarm.has_pending_jobs():
                swarm.cancel_pending("orçamento de consultas esgotado")
            if not swarm.has_pending_jobs() and agent_events_after == agent_events_before:
                stop_reason = "blackboard estável"
                break
        else:
            stop_reason = "limite de ciclos"
            if swarm.has_pending_jobs():
                swarm.cancel_pending("limite de ciclos atingido")

        evidences = board.get_evidences()

        if not evidences:
            report_error = "Nenhuma evidência financeira foi coletada."
        else:
            decision = swarm.decide()
            notes = format_decision(decision, swarm)
            sustained = sum(h["status"] == "sustentada" for h in decision)
            swarm.emit(
                "Sistema",
                "decisao",
                f"{sustained} de {len(decision)} hipóteses sustentadas ({stop_reason})",
                sustained=[h["id"] for h in decision if h["status"] == "sustentada"],
            )
            executed_nodes += ["decisao_do_enxame", "build_report"]

            report_start = time.perf_counter()
            try:
                report_result = generate_report(
                    objective=objective,
                    evidences=evidences,
                    agent_notes=notes,
                )
                report = report_result["report"]
                report_tokens = report_result["tokens"]["total_tokens"]
                input_tokens += report_result["tokens"]["input_tokens"]
                output_tokens += report_result["tokens"]["output_tokens"]
            except Exception as error:
                report_error = str(error)
                report = (
                    "# Relatório de investigação financeira\n\n"
                    f"## Objetivo\n\n{objective}\n\n"
                    "## Evidências coletadas\n\n"
                    + format_evidences(evidences)
                    + "\n\n## Conclusão do enxame\n\n"
                    + notes
                )
            report_duration = round(time.perf_counter() - report_start, 2)

        swarm.emit("Sistema", "fim", "Relatório gerado." if report else "Investigação encerrada.")

    for entry in agents.values():
        input_tokens += entry["tokens"]["input_tokens"]
        output_tokens += entry["tokens"]["output_tokens"]

    agent_list = list(agents.values())
    evidences = board.get_evidences()
    swarm_tool_calls = sum(len(entry["tool_calls"]) for entry in agent_list)
    events = swarm.events_after(0)
    requests = list(swarm.requests.values())

    specialization = measure_specialization(events, evidences, [p["name"] for p in profiles])

    status = "completed"
    if state.get("error") or not evidences:
        status = "error"
    elif counters["errors"] or report_error:
        status = "partial"

    return {
        "architecture": "multi_agent_emergent",
        "investigation_id": board.id,
        "objective": objective,
        "status": status,
        "error": state.get("error"),
        "parameters": parameters,
        "executed_nodes": executed_nodes,
        "errors": counters["errors"],
        "blackboard_id": board.id,
        "blackboard_path": str(board.path),
        "evidence_path": str(board.evidence_path),
        "events_path": str(swarm.events_path),
        "blackboard": board.read(),
        "board_events": events,
        "evidences": evidences,
        "tool_calls": counters["tool_calls"],
        "agents": agent_list,
        "hypotheses": decision,
        "relations": list(swarm.relations),
        "requests": requests,
        "swarm_events": [e for e in events if e["type"] in AGENT_EVENT_TYPES],
        "stop_reason": stop_reason,
        "roles": roles,
        "claims": dict(swarm.claims),
        "specialization": specialization,
        "report": report,
        "report_error": report_error,
        "metrics": {
            "duration": round(time.perf_counter() - start_time, 2),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "tool_calls": len(counters["tool_calls"]) + swarm_tool_calls,
            "financial_tool_calls": len(counters["tool_calls"]),
            "external_queries": board.metrics["external_queries"],
            "failed_queries": board.metrics["failed_queries"],
            "evidences": len(evidences),
            "agents_completed": sum(a["status"] == "completed" for a in agent_list),
            "agents_failed": sum(a["status"] == "error" for a in agent_list),
            "rounds": ticks_run,
            "activations": sum(a["activations"] for a in agent_list),
            "hypotheses_total": len(decision),
            "hypotheses_sustained": sum(h["status"] == "sustentada" for h in decision),
            "evaluations": sum(e["type"] in ("apoio", "contestacao") for e in events),
            "contestations": sum(e["type"] == "contestacao" for e in events),
            "relations": len(swarm.relations),
            "requests": len(requests),
            "requests_served": sum(r["status"] == "atendido" for r in requests),
            "claims": len(swarm.claims),
            "specialization_index": specialization["index"],
            "report_duration": report_duration,
            "report_tokens": report_tokens,
            "guardrail_blocks": counters["guardrail_blocks"],
            "financial_budget_used": min(budget.calls, MAX_FINANCIAL_CALLS),
            "financial_budget_limit": MAX_FINANCIAL_CALLS,
        },
    }
