"""
Multiagente emergente em duas camadas (VERSÃO ANTIGA, por rodadas).
Mantida só para consulta; o benchmark usa src/emergent.py (versão reativa).

1. Coletores: executam as mesmas coletas do workflow fixo,
   sem decisões do modelo, e publicam as evidências no Blackboard.
2. Enxame: agentes com perspectivas diferentes e SEM ferramentas
   financeiras propõem hipóteses, apoiam ou contestam as hipóteses
   dos outros. A conclusão da investigação é o conjunto de hipóteses
   que o próprio grupo sustenta. Não há supervisor.
"""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Literal

from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, dynamic_prompt
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError

from src import workflow as wf
from src.blackboard import Blackboard, read_evidence
from src.config import model
from src.guardrails import (
    MAX_FINANCIAL_CALLS,
    sanitize_external_data,
    validate_input,
)
from src.message_utils import extract_text
from src.multi_agent import get_message_tokens, get_tool_calls
from src.prompts import EMERGENT_AGENT_PROMPT
from src.report import compact_data, format_evidences, generate_report

MAX_ROUNDS = 3
MAX_AGENT_STEPS = 16
MAX_HYPOTHESES_PER_ROUND = 2
EVIDENCE_PREVIEW_CHARS = 900

SWARM_PROFILES = [
    {
        "name": "Agent-Mercado",
        "perspective": (
            "Você analisa o comportamento do preço: retorno, volatilidade, "
            "volume e os pregões com maiores variações. Proponha hipóteses "
            "que partam dos números do ativo."
        ),
    },
    {
        "name": "Agent-Contexto",
        "perspective": (
            "Você analisa o contexto: notícias e indicadores (Selic, IPCA e "
            "dólar). Proponha hipóteses que relacionem acontecimentos às "
            "variações de preço, respeitando as datas."
        ),
    },
    {
        "name": "Agent-Cetico",
        "perspective": (
            "Seu papel é testar as hipóteses dos outros: procure erros de "
            "data, associações sem sustentação e evidências que contradizem "
            "a hipótese. Só proponha uma hipótese própria se encontrar uma "
            "explicação melhor."
        ),
    },
]


class Arena:
    """Hipóteses e avaliações do enxame, compartilhadas por todos."""

    def __init__(self, board: Blackboard):
        self.board = board
        self.lock = threading.Lock()
        self.hypotheses = {}
        self.events = []
        self.round = 0
        self.proposed_this_round = {}

    def start_round(self, number: int) -> int:
        with self.lock:
            self.round = number
            self.proposed_this_round = {}
            return len(self.events)

    def _valid_refs(self, refs) -> list:
        evidences = self.board.get_evidences()
        clean = []
        for ref in refs or []:
            ref = str(ref).strip().upper()
            if ref.split("-")[0] in evidences and ref not in clean:
                clean.append(ref)
        return clean

    def propose(self, agent: str, text: str, refs) -> str:
        text = " ".join(str(text).split())
        if not text or len(text) > 400:
            return "Hipótese vazia ou longa demais (máximo de 400 caracteres)."
        refs = self._valid_refs(refs)
        if not refs:
            return "Cite ao menos uma evidência existente, como E001 ou E003-N2."
        with self.lock:
            count = self.proposed_this_round.get(agent, 0)
            if count >= MAX_HYPOTHESES_PER_ROUND:
                return (
                    "Limite de hipóteses nesta rodada. "
                    "Avalie as hipóteses dos outros agentes."
                )
            hypothesis_id = f"H{len(self.hypotheses) + 1}"
            self.hypotheses[hypothesis_id] = {
                "id": hypothesis_id,
                "author": agent,
                "text": text,
                "evidences": refs,
                "round": self.round,
                "supports": {},
                "contests": {},
            }
            self.proposed_this_round[agent] = count + 1
            self.events.append(
                {
                    "round": self.round,
                    "agent": agent,
                    "action": "propõe",
                    "hypothesis": hypothesis_id,
                }
            )
        self.board.write(
            agent,
            f"HIPÓTESE {hypothesis_id}: {text} [{', '.join(refs)}]",
        )
        return f"Hipótese {hypothesis_id} registrada."

    def evaluate(
        self,
        agent: str,
        hypothesis_id: str,
        stance: str,
        reason: str,
        refs,
    ) -> str:
        hypothesis_id = str(hypothesis_id).strip().upper()
        reason = " ".join(str(reason).split())
        if stance not in ("apoia", "contesta"):
            return "Use 'apoia' ou 'contesta'."
        if not reason or len(reason) > 300:
            return "Justifique em até 300 caracteres."
        refs = self._valid_refs(refs)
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
            target[agent] = {
                "reason": reason,
                "evidences": refs,
                "round": self.round,
            }
            self.events.append(
                {
                    "round": self.round,
                    "agent": agent,
                    "action": stance,
                    "hypothesis": hypothesis_id,
                }
            )
        self.board.write(agent, f"{stance.upper()} {hypothesis_id}: {reason}")
        return f"Avaliação de {hypothesis_id} registrada."

    def snapshot(self) -> str:
        with self.lock:
            if not self.hypotheses:
                return "(nenhuma hipótese ainda)"
            view = [
                {
                    "id": h["id"],
                    "autor": h["author"],
                    "hipotese": h["text"],
                    "evidencias": h["evidences"],
                    "apoios": [
                        {"agente": a, "motivo": v["reason"]}
                        for a, v in h["supports"].items()
                    ],
                    "contestacoes": [
                        {"agente": a, "motivo": v["reason"]}
                        for a, v in h["contests"].items()
                    ],
                }
                for h in self.hypotheses.values()
            ]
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
        decision.sort(
            key=lambda h: (h["status"] != "sustentada", -h["support_count"])
        )
        return decision


@dataclass
class EmergentContext:
    name: str
    board: Blackboard
    arena: Arena
    perspective: str = ""
    evidence_summary: str = ""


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
    return context.arena.propose(context.name, text, evidence_ids)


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
    return context.arena.evaluate(
        context.name,
        hypothesis_id,
        stance,
        reason,
        evidence_ids,
    )


SWARM_TOOLS = [propose_hypothesis, evaluate_hypothesis, read_evidence]


@dynamic_prompt
def swarm_prompt(request: ModelRequest) -> str:
    context = request.runtime.context
    return f"""
{EMERGENT_AGENT_PROMPT}

AGENTE:
{context.name}

SUA PERSPECTIVA:
{context.perspective}

RODADA:
{context.arena.round} de {MAX_ROUNDS}

EVIDÊNCIAS COLETADAS (prévia; use read_evidence para ver tudo):
<evidences>
{context.evidence_summary}
</evidences>

HIPÓTESES NO QUADRO:
<hypotheses>
{sanitize_external_data(context.arena.snapshot())}
</hypotheses>
"""


def collect_evidences(objective: str) -> dict:
    """Camada de coleta: as mesmas etapas fixas do workflow."""
    state = {
        "objective": objective,
        "investigation_id": "",
        "parameters": {},
        "evidences": {},
        "tool_calls": [],
        "errors": [],
        "executed_nodes": [],
        "external_queries": 0,
        "failed_queries": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "report_tokens": 0,
        "report_duration": 0.0,
        "report": "",
        "report_error": None,
        "error": None,
        "guardrail_blocks": 0,
    }

    state.update(wf.extract_parameters(state))

    if state["error"]:
        return state

    for node in (
        wf.collect_performance,
        wf.collect_history,
        wf.collect_news,
        wf.collect_economic_indicators,
    ):
        state.update(node(state))

    for evidence in state["evidences"].values():
        evidence["agent"] = f"Coletor-{evidence['tool']}"

    return state


def publish_evidences(board: Blackboard, state: dict) -> None:
    with board.lock:
        board.evidences = dict(state["evidences"])
        board.metrics["evidences"] = len(board.evidences)
        board.metrics["external_queries"] = state["external_queries"]
        board.metrics["failed_queries"] = state["failed_queries"]
        board.evidence_path.write_text(
            json.dumps(board.evidences, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    board.write(
        "Coletores",
        "EVIDÊNCIAS PUBLICADAS: " + ", ".join(state["evidences"].keys()),
    )


def summarize_evidences(evidences: dict) -> str:
    lines = []
    for evidence_id, evidence in evidences.items():
        data = compact_data(evidence["data"])
        if evidence["tool"] == "get_financial_news":
            for index, news in enumerate(data.get("news", []), start=1):
                if isinstance(news, dict):
                    news["reference"] = f"{evidence_id}-N{index}"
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
        lines.append(text[:EVIDENCE_PREVIEW_CHARS])
    return sanitize_external_data("\n".join(lines))


def run_swarm_agent(
    profile: dict,
    objective: str,
    board: Blackboard,
    arena: Arena,
    summary: str,
    round_number: int,
) -> dict:
    start_time = time.perf_counter()

    context = EmergentContext(
        name=profile["name"],
        board=board,
        arena=arena,
        perspective=profile["perspective"],
        evidence_summary=summary,
    )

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
                            f"Rodada {round_number}. Contribua com o que só a "
                            "sua perspectiva acrescenta, ou encerre explicando "
                            "o motivo."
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
        # Limite de passos atingido: o que o agente fez continua no quadro.
        pass

    except Exception as error:
        status = "error"
        error_message = str(error)
        print(f"[{profile['name']}] Erro: {error_message}")

    final_analysis = ""
    if messages and isinstance(messages[-1], AIMessage):
        final_analysis = extract_text(messages[-1])

    return {
        "agent": profile["name"],
        "round": round_number,
        "status": status,
        "error": error_message,
        "duration": round(time.perf_counter() - start_time, 2),
        "final_analysis": final_analysis,
        "tokens": get_message_tokens(messages),
        "tool_calls": get_tool_calls(messages),
    }


def format_decision(decision: list) -> str:
    sustained = [h for h in decision if h["status"] == "sustentada"]
    rejected = [h for h in decision if h["status"] != "sustentada"]

    def line(h):
        supporters = ", ".join(h["supports"]) or "nenhum"
        contests = "; ".join(
            f"{agent}: {value['reason']}" for agent, value in h["contests"].items()
        )
        text = (
            f"- {h['id']} ({h['author']}; apoio: {supporters}): "
            f"{h['text']} [{', '.join(h['evidences'])}]"
        )
        if contests:
            text += f" | Contestações: {contests}"
        return text

    parts = ["HIPÓTESES SUSTENTADAS PELO ENXAME:"]
    parts += [line(h) for h in sustained] or ["- nenhuma"]
    parts.append("HIPÓTESES NÃO SUSTENTADAS:")
    parts += [line(h) for h in rejected] or ["- nenhuma"]
    return "\n".join(parts)


def run_emergent(
    objective: str,
    num_agents: int = 3,
    max_rounds: int = MAX_ROUNDS,
) -> dict:
    objective = validate_input(objective)

    if not 2 <= num_agents <= 5:
        raise ValueError("Utilize entre 2 e 5 agentes.")

    start_time = time.perf_counter()

    board = Blackboard()

    print("\n=== INVESTIGAÇÃO MULTIAGENTE EMERGENTE ===")
    print(f"Blackboard: {board.id}")
    print(f"Objetivo: {objective}\n")

    # 1. Camada de coleta
    state = collect_evidences(objective)

    input_tokens = state["input_tokens"]
    output_tokens = state["output_tokens"]

    profiles = [
        {
            **SWARM_PROFILES[index % len(SWARM_PROFILES)],
            "name": (
                SWARM_PROFILES[index]["name"]
                if index < len(SWARM_PROFILES)
                else f"{SWARM_PROFILES[index % len(SWARM_PROFILES)]['name']}-{index + 1}"
            ),
        }
        for index in range(num_agents)
    ]

    agents = {
        profile["name"]: {
            "agent": profile["name"],
            "status": "completed",
            "error": None,
            "duration": 0.0,
            "final_analysis": "",
            "tokens": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
            "tool_calls": [],
        }
        for profile in profiles
    }

    arena = Arena(board)
    rounds_run = 0
    report = ""
    report_error = None
    report_tokens = 0
    report_duration = 0.0
    decision = []

    if state["error"] or not state["evidences"]:
        report_error = state["error"] or "Nenhuma evidência financeira foi coletada."

    else:
        publish_evidences(board, state)

        summary = summarize_evidences(state["evidences"])

        # 2. Enxame emergente, em rodadas
        for round_number in range(1, max_rounds + 1):
            events_before = arena.start_round(round_number)

            print(f"[Enxame] Rodada {round_number}")

            with ThreadPoolExecutor(max_workers=min(3, len(profiles))) as executor:
                futures = [
                    executor.submit(
                        run_swarm_agent,
                        profile,
                        objective,
                        board,
                        arena,
                        summary,
                        round_number,
                    )
                    for profile in profiles
                ]

                for future in as_completed(futures):
                    result = future.result()
                    entry = agents[result["agent"]]
                    entry["duration"] = round(entry["duration"] + result["duration"], 2)
                    entry["tool_calls"].extend(result["tool_calls"])
                    for key in ("input_tokens", "output_tokens", "total_tokens"):
                        entry["tokens"][key] += result["tokens"][key]
                    if result["final_analysis"]:
                        entry["final_analysis"] = result["final_analysis"]
                    if result["status"] == "error":
                        entry["status"] = "error"
                        entry["error"] = result["error"]

            rounds_run = round_number

            # Ninguém agiu nesta rodada: o enxame estabilizou.
            if len(arena.events) == events_before:
                break

        decision = arena.decide()

        notes = format_decision(decision)

        board.write("Enxame", "DECISÃO:\n" + notes[:950])

        report_start = time.perf_counter()

        try:
            report_result = generate_report(
                objective=objective,
                evidences=state["evidences"],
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
                + format_evidences(state["evidences"])
                + "\n\n## Conclusão do enxame\n\n"
                + notes
            )

        report_duration = round(time.perf_counter() - report_start, 2)

    for entry in agents.values():
        input_tokens += entry["tokens"]["input_tokens"]
        output_tokens += entry["tokens"]["output_tokens"]

    agent_list = list(agents.values())

    swarm_tool_calls = sum(len(entry["tool_calls"]) for entry in agent_list)

    evaluations = [e for e in arena.events if e["action"] in ("apoia", "contesta")]

    status = "completed"
    if state["error"] or not state["evidences"]:
        status = "error"
    elif state["errors"] or report_error:
        status = "partial"

    return {
        "architecture": "multi_agent_emergent",
        "investigation_id": board.id,
        "objective": objective,
        "status": status,
        "error": state["error"],
        "parameters": state["parameters"],
        "executed_nodes": state["executed_nodes"]
        + [f"enxame_rodada_{n}" for n in range(1, rounds_run + 1)]
        + ["decisao_do_enxame", "build_report"],
        "errors": state["errors"],
        "blackboard_id": board.id,
        "blackboard_path": str(board.path),
        "evidence_path": str(board.evidence_path),
        "blackboard": board.read(),
        "evidences": state["evidences"],
        "tool_calls": state["tool_calls"],
        "agents": agent_list,
        "hypotheses": decision,
        "swarm_events": list(arena.events),
        "report": report,
        "report_error": report_error,
        "metrics": {
            "duration": round(time.perf_counter() - start_time, 2),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "tool_calls": len(state["tool_calls"]) + swarm_tool_calls,
            "financial_tool_calls": len(state["tool_calls"]),
            "external_queries": state["external_queries"],
            "failed_queries": state["failed_queries"],
            "evidences": len(state["evidences"]),
            "agents_completed": sum(a["status"] == "completed" for a in agent_list),
            "agents_failed": sum(a["status"] == "error" for a in agent_list),
            "rounds": rounds_run,
            "hypotheses_total": len(decision),
            "hypotheses_sustained": sum(
                h["status"] == "sustentada" for h in decision
            ),
            "evaluations": len(evaluations),
            "contestations": sum(e["action"] == "contesta" for e in evaluations),
            "report_duration": report_duration,
            "report_tokens": report_tokens,
            "guardrail_blocks": state["guardrail_blocks"],
            "financial_budget_used": min(len(state["tool_calls"]), MAX_FINANCIAL_CALLS),
            "financial_budget_limit": MAX_FINANCIAL_CALLS,
        },
    }
