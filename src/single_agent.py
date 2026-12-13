import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ToolCallRequest,
    wrap_tool_call,
)
from langchain_core.messages import (
    AIMessage,
    ToolMessage,
)

from src.config import model
from src.guardrails import (
    ExecutionBudget,
    GuardrailError,
    validate_input,
    validate_tool_call,
)
from src.prompts import SINGLE_AGENT_PROMPT
from src.report import (
    compact_data,
    format_evidences,
    generate_report,
)
from src.tools import TOOLS

MAX_RECURSION = 20


@dataclass
class SingleAgentContext:
    evidences: dict = field(default_factory=dict)

    lock: threading.Lock = field(default_factory=threading.Lock)

    budget: ExecutionBudget = field(default_factory=ExecutionBudget)

    external_queries: int = 0
    failed_queries: int = 0


@wrap_tool_call
def register_evidence(
    request: ToolCallRequest,
    handler,
):

    tool_call = request.tool_call

    tool_name = tool_call["name"]

    arguments = tool_call["args"]

    context = request.runtime.context

    try:
        context.budget.consume()

    except GuardrailError as error:
        return ToolMessage(
            content=json.dumps(
                {
                    "status": "blocked",
                    "error": str(error),
                },
                ensure_ascii=False,
            ),
            tool_call_id=tool_call["id"],
            name=tool_name,
        )

    try:
        validate_tool_call(
            tool_name,
            arguments,
        )

    except GuardrailError as error:
        context.budget.register_block()

        print(f"[Guardrails] {error}")

        return ToolMessage(
            content=json.dumps(
                {
                    "status": "blocked",
                    "error": str(error),
                },
                ensure_ascii=False,
            ),
            tool_call_id=tool_call["id"],
            name=tool_name,
        )

    with context.lock:
        context.external_queries += 1

    print(f"[SingleAgent] Executando {tool_name}")

    try:
        response = handler(request)

        if not isinstance(response, ToolMessage):
            raise ValueError("Resposta inesperada da ferramenta.")

        if isinstance(response.content, str):
            result = json.loads(response.content)

        else:
            result = response.content

        if not isinstance(result, dict):
            raise ValueError("Resultado financeiro inválido.")

    except Exception as error:
        result = {
            "success": False,
            "error": str(error),
        }

    if not result.get("success", False):
        with context.lock:
            context.failed_queries += 1

        return ToolMessage(
            content=json.dumps(
                result,
                ensure_ascii=False,
            ),
            tool_call_id=tool_call["id"],
            name=tool_name,
        )

    with context.lock:
        evidence_id = f"E{len(context.evidences) + 1:03d}"

        evidence = {
            "id": evidence_id,
            "agent": "SingleAgent",
            "tool": tool_name,
            "arguments": arguments,
            "timestamp": datetime.now().isoformat(),
            "source": result.get("source"),
            "data": result,
        }

        context.evidences[evidence_id] = evidence

    print(f"[SingleAgent] Evidência {evidence_id} registrada")

    return ToolMessage(
        content=json.dumps(
            {
                "status": "collected",
                "evidence": compact_data(evidence),
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        tool_call_id=tool_call["id"],
        name=tool_name,
    )


def create_financial_agent():

    return create_agent(
        model=model,
        tools=TOOLS,
        system_prompt=SINGLE_AGENT_PROMPT,
        context_schema=SingleAgentContext,
        middleware=[register_evidence],
    )


def get_message_tokens(messages: list) -> dict:

    input_tokens = 0
    output_tokens = 0

    for message in messages:
        if isinstance(message, AIMessage):
            usage = message.usage_metadata or {}

            input_tokens += usage.get("input_tokens", 0)

            output_tokens += usage.get("output_tokens", 0)

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": (input_tokens + output_tokens),
    }


def get_tool_calls(messages: list) -> list:

    calls = []

    for message in messages:
        if isinstance(message, AIMessage):
            calls.extend(message.tool_calls)

    return calls


def save_evidences(
    investigation_id: str,
    evidences: dict,
) -> Path:

    directory = Path("data/single_agent")

    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    path = directory / f"{investigation_id}.json"

    path.write_text(
        json.dumps(
            evidences,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return path


def run_single_agent(
    objective: str,
) -> dict:

    objective = validate_input(objective)

    start_time = time.perf_counter()

    investigation_id = uuid4().hex

    context = SingleAgentContext()

    messages = []

    final_analysis = ""

    error_message = None

    status = "completed"

    print("\n=== INVESTIGAÇÃO COM AGENTE ÚNICO ===")

    print(f"Investigação: {investigation_id}")
    print(f"Objetivo: {objective}\n")

    agent_start = time.perf_counter()

    try:
        agent = create_financial_agent()

        for state in agent.stream(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": objective,
                    }
                ]
            },
            context=context,
            config={
                "recursion_limit": MAX_RECURSION,
            },
            stream_mode="values",
        ):
            messages = state.get("messages", [])

        if messages:
            last_message = messages[-1]

            if isinstance(last_message, AIMessage):
                if isinstance(last_message.content, str):
                    final_analysis = last_message.content.strip()

        print("[SingleAgent] Investigação concluída.")

    except Exception as error:
        status = "error"

        error_message = str(error)

        print(f"[SingleAgent] Erro: {error_message}")

    agent_duration = time.perf_counter() - agent_start

    agent_tokens = get_message_tokens(messages)

    tool_calls = get_tool_calls(messages)

    evidence_path = save_evidences(
        investigation_id,
        context.evidences,
    )

    print("\nConsolidando investigação...")

    report_start = time.perf_counter()

    report = ""

    report_error = None

    report_tokens = get_message_tokens([])

    if context.evidences:
        try:
            report_result = generate_report(
                objective=objective,
                evidences=context.evidences,
                agent_notes=final_analysis,
            )

            report = report_result["report"]

            report_tokens = report_result["tokens"]

        except Exception as error:
            report_error = str(error)

            # Preserva os fatos mesmo se a
            # geração da análise falhar.

            report = (
                "# Relatório de investigação financeira\n\n"
                f"## Objetivo\n\n{objective}\n\n"
                "## Evidências coletadas\n\n"
                + format_evidences(context.evidences)
                + "\n\n## Análise\n\n"
                + "Não foi possível gerar a análise."
            )

    else:
        report_error = "Nenhuma evidência financeira foi coletada."

    report_duration = time.perf_counter() - report_start

    input_tokens = agent_tokens["input_tokens"] + report_tokens["input_tokens"]

    output_tokens = agent_tokens["output_tokens"] + report_tokens["output_tokens"]

    elapsed_time = time.perf_counter() - start_time

    return {
        "architecture": "single_agent",
        "investigation_id": investigation_id,
        "objective": objective,
        "status": status,
        "error": error_message,
        "messages": messages,
        "final_analysis": final_analysis,
        "evidence_path": str(evidence_path),
        "evidences": context.evidences,
        "tool_calls": tool_calls,
        "report": report,
        "report_error": report_error,
        "metrics": {
            "duration": round(elapsed_time, 2),
            "agent_duration": round(agent_duration, 2),
            "report_duration": round(report_duration, 2),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": (input_tokens + output_tokens),
            "report_tokens": (report_tokens["total_tokens"]),
            "tool_calls": len(tool_calls),
            "financial_tool_calls": len(tool_calls),
            "external_queries": (context.external_queries),
            "failed_queries": (context.failed_queries),
            "evidences": len(context.evidences),
            "agents_completed": int(status == "completed"),
            "agents_failed": int(status == "error"),
            "guardrail_blocks": context.budget.blocked,
            "financial_budget_used": context.budget.calls,
            "financial_budget_limit": context.budget.max_calls,
        },
    }
