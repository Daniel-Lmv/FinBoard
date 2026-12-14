import json
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from langchain.tools import ToolRuntime, tool


class Blackboard:
    def __init__(self):

        self.id = uuid4().hex

        self.path = Path(f"data/blackboards/{self.id}.txt")

        self.evidence_path = Path(f"data/blackboards/{self.id}.json")

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.path.write_text("", encoding="utf-8")

        self.claims = {}
        self.evidences = {}

        self.cache = {}
        self.in_progress = {}

        self.lock = threading.Lock()

        self.metrics = {
            "external_queries": 0,
            "cache_hits": 0,
            "blocked_queries": 0,
            "failed_queries": 0,
            "evidences": 0,
        }

    def _append(self, agent_name: str, text: str):

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with self.path.open("a", encoding="utf-8") as file:
            file.write(f"[{timestamp}] [{agent_name}]\n{text}\n\n")

    def read(self) -> str:

        with self.lock:
            return self.path.read_text(encoding="utf-8")

    def write(self, agent_name: str, text: str) -> str:

        text = text.strip()

        if not text:
            return "Registro vazio."

        if len(text) > 1000:
            return "Limite de 1000 caracteres por registro."

        with self.lock:
            self._append(
                agent_name,
                f"ANÁLISE:\n{text}",
            )

        return "Análise registrada."

    def claim(self, agent_name: str, topic: str) -> str:

        topic = " ".join(topic.lower().split())

        if not topic or len(topic) > 150:
            return "Tópico inválido."

        with self.lock:
            owner = self.claims.get(topic)

            if owner == agent_name:
                return f"Você já reservou '{topic}'."

            if owner is not None:
                return (
                    f"RESERVA NEGADA: '{topic}' "
                    f"pertence ao agente {owner}. "
                    "Escolha outra atividade."
                )

            self.claims[topic] = agent_name

            self._append(
                agent_name,
                f"RESERVA: {topic}",
            )

        return f"Tópico '{topic}' reservado."

    def make_query_key(
        self,
        tool_name: str,
        arguments: dict,
    ) -> str:

        normalized = {}

        for key, value in arguments.items():
            if isinstance(value, str):
                value = " ".join(value.strip().split())

                if key == "ticker":
                    value = value.upper()

                    if not value.endswith(".SA"):
                        value += ".SA"

                elif key in ("query", "indicator"):
                    value = value.lower()

            normalized[key] = value

        if tool_name == "get_financial_news":
            normalized.setdefault("limit", 5)

        return json.dumps(
            {
                "tool": tool_name,
                "arguments": normalized,
            },
            sort_keys=True,
            ensure_ascii=False,
        )

    def begin_query(
        self,
        agent_name: str,
        tool_name: str,
        arguments: dict,
    ) -> dict:

        key = self.make_query_key(
            tool_name,
            arguments,
        )

        with self.lock:
            if key in self.cache:
                evidence_id = self.cache[key]

                self.metrics["cache_hits"] += 1

                self._append(
                    agent_name,
                    f"REUTILIZAÇÃO: {evidence_id}",
                )

                return {
                    "status": "cached",
                    "key": key,
                    "evidence": self.evidences[evidence_id],
                }

            if key in self.in_progress:
                self.metrics["blocked_queries"] += 1

                return {
                    "status": "busy",
                    "key": key,
                    "owner": self.in_progress[key],
                }

            self.in_progress[key] = agent_name

            self.metrics["external_queries"] += 1

            return {
                "status": "execute",
                "key": key,
            }

    def finish_query(
        self,
        key: str,
        agent_name: str,
        tool_name: str,
        arguments: dict,
        result: dict,
    ) -> dict:

        with self.lock:
            self.in_progress.pop(key, None)

            if not result.get("success", False):
                self.metrics["failed_queries"] += 1

                self._append(
                    agent_name,
                    (f"FALHA: {tool_name}\n{result.get('error', 'Erro desconhecido')}"),
                )

                return {
                    "status": "error",
                    "result": result,
                }

            evidence_id = f"E{len(self.evidences) + 1:03d}"

            evidence = {
                "id": evidence_id,
                "agent": agent_name,
                "tool": tool_name,
                "arguments": arguments,
                "timestamp": datetime.now().isoformat(),
                "source": result.get("source"),
                "data": result,
            }

            self.evidences[evidence_id] = evidence

            self.cache[key] = evidence_id

            self.metrics["evidences"] += 1

            self._append(
                agent_name,
                (
                    f"EVIDÊNCIA: {evidence_id}\n"
                    f"Ferramenta: {tool_name}\n"
                    f"Fonte: {evidence['source']}\n"
                    f"Parâmetros: "
                    f"{json.dumps(arguments, ensure_ascii=False)}"
                ),
            )

            self.evidence_path.write_text(
                json.dumps(
                    self.evidences,
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            return {
                "status": "collected",
                "evidence": evidence,
            }

    def get_evidence(
        self,
        evidence_id: str,
    ) -> dict:

        with self.lock:
            evidence_id = evidence_id.strip().upper()

            if evidence_id not in self.evidences:
                return {
                    "success": False,
                    "error": "Evidência não encontrada.",
                }

            return {
                "success": True,
                "evidence": self.evidences[evidence_id],
            }

    def get_evidences(self) -> dict:

        with self.lock:
            return dict(self.evidences)

    def get_context(self) -> str:

        with self.lock:
            context = {
                "claims": self.claims,
                "queries_in_progress": [
                    {
                        "query": json.loads(key),
                        "agent": agent,
                    }
                    for key, agent in self.in_progress.items()
                ],
                "available_evidences": [
                    {
                        "id": evidence["id"],
                        "agent": evidence["agent"],
                        "tool": evidence["tool"],
                        "arguments": evidence["arguments"],
                    }
                    for evidence in self.evidences.values()
                ],
            }

            return json.dumps(
                context,
                ensure_ascii=False,
                indent=2,
            )


@dataclass
class AgentContext:
    name: str
    board: Blackboard

    history: list = field(default_factory=list)

    perspective: str = ""


@tool
def read_blackboard(
    runtime: ToolRuntime[AgentContext],
) -> str:
    """
    Consulta os registros e análises do Blackboard.
    """

    return runtime.context.board.read() or "(vazio)"


@tool
def write_blackboard(
    text: str,
    runtime: ToolRuntime[AgentContext],
) -> str:
    """
    Registra uma análise, hipótese ou contradição.
    Referencie as evidências utilizando seus IDs,
    como E001 ou E002.
    """

    agent = runtime.context

    return agent.board.write(
        agent.name,
        text,
    )


@tool
def claim_topic(
    topic: str,
    runtime: ToolRuntime[AgentContext],
) -> str:
    """
    Reserva um tópico específico de investigação.
    Caso a reserva seja negada, escolha outra atividade.
    """

    agent = runtime.context

    return agent.board.claim(
        agent.name,
        topic,
    )


@tool
def read_evidence(
    evidence_id: str,
    runtime: ToolRuntime[AgentContext],
) -> dict:
    """
    Consulta os dados originais de uma evidência
    coletada por qualquer agente.

    Args:
        evidence_id: Identificador, como E001.
    """

    return runtime.context.board.get_evidence(evidence_id)


BLACKBOARD_TOOLS = [
    read_blackboard,
    write_blackboard,
    claim_topic,
    read_evidence,
]
