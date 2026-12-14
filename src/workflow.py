import json
import time
from datetime import datetime
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

from langgraph.graph import (
    END,
    START,
    StateGraph,
)
from pydantic import BaseModel

from src.config import STRUCTURED_OUTPUT_METHOD, model
from src.guardrails import (
    MAX_FINANCIAL_CALLS,
    GuardrailError,
    validate_input,
    validate_tool_call,
)
from src.prompts import WORKFLOW_PROMPT
from src.report import (
    format_evidences,
    generate_report,
)
from src.tools import (
    get_economic_indicator,
    get_financial_news,
    get_stock_history,
    get_stock_performance,
    normalize_ticker,
    validate_dates,
)


class InvestigationParams(BaseModel):
    ticker: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    news_query: str | None = None


class WorkflowState(TypedDict):
    objective: str

    investigation_id: str

    parameters: dict
    evidences: dict

    tool_calls: list
    errors: list
    executed_nodes: list

    external_queries: int
    failed_queries: int

    input_tokens: int
    output_tokens: int

    report_tokens: int
    report_duration: float

    report: str
    report_error: str | None

    error: str | None

    guardrail_blocks: int


def extract_parameters(
    state: WorkflowState,
) -> dict:

    print("[Workflow] Extraindo parâmetros.")

    nodes = state["executed_nodes"] + ["extract_parameters"]

    input_tokens = state["input_tokens"]
    output_tokens = state["output_tokens"]

    try:
        structured_model = model.with_structured_output(
            InvestigationParams,
            method=STRUCTURED_OUTPUT_METHOD,
            include_raw=True,
        )

        response = structured_model.invoke(
            [
                {
                    "role": "system",
                    "content": WORKFLOW_PROMPT,
                },
                {
                    "role": "user",
                    "content": state["objective"],
                },
            ]
        )

        raw_message = response["raw"]

        usage = raw_message.usage_metadata or {}

        input_tokens += usage.get("input_tokens", 0)

        output_tokens += usage.get("output_tokens", 0)

        parsed = response["parsed"]

        if parsed is None:
            raise ValueError("Não foi possível extrair os parâmetros.")

        params = parsed.model_dump()

        required = [
            "ticker",
            "start_date",
            "end_date",
        ]

        missing = [key for key in required if not params.get(key)]

        if missing:
            raise ValueError("Parâmetros ausentes: " + ", ".join(missing))

        params["ticker"] = normalize_ticker(params["ticker"])

        validate_dates(
            params["start_date"],
            params["end_date"],
        )

        if not params["news_query"]:
            params["news_query"] = params["ticker"].removesuffix(".SA")

        params["news_query"] = params["news_query"].strip()

        if len(params["news_query"]) > 200:
            raise ValueError("Consulta de notícias muito longa.")

        print(f"[Workflow] Parâmetros: {params}")

        return {
            "parameters": params,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "executed_nodes": nodes,
            "error": None,
        }

    except Exception as error:
        return {
            "error": str(error),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "executed_nodes": nodes,
        }


def execute_tool(
    state: WorkflowState,
    tool,
    arguments: dict,
) -> dict:

    tool_name = tool.name

    print(f"[Workflow] Executando {tool_name}")

    evidences = dict(state["evidences"])

    tool_calls = list(state["tool_calls"])

    errors = list(state["errors"])

    external_queries = state["external_queries"]

    guardrail_blocks = state["guardrail_blocks"]

    failed_queries = state["failed_queries"]

    tool_calls.append(
        {
            "name": tool_name,
            "args": arguments,
        }
    )

    try:
        if len(tool_calls) > MAX_FINANCIAL_CALLS:
            raise GuardrailError("Limite de chamadas financeiras atingido.")

        arguments = validate_tool_call(
            tool_name,
            arguments,
        )

        external_queries += 1

        result = tool.invoke(arguments)

        if not isinstance(result, dict):
            raise ValueError("Resultado financeiro inválido.")

        if not result.get("success", False):
            raise ValueError(
                result.get(
                    "error",
                    "Erro desconhecido.",
                )
            )

        evidence_id = f"E{len(evidences) + 1:03d}"

        evidence = {
            "id": evidence_id,
            "agent": "Workflow",
            "tool": tool_name,
            "arguments": arguments,
            "timestamp": datetime.now().isoformat(),
            "source": result.get("source"),
            "data": result,
        }

        evidences[evidence_id] = evidence

        print(f"[Workflow] Evidência {evidence_id} registrada")

    except GuardrailError as error:
        guardrail_blocks += 1

        errors.append(
            {
                "tool": tool_name,
                "arguments": arguments,
                "error": str(error),
            }
        )

        print(f"[Guardrails] {tool_name}: {error}")

    except Exception as error:
        failed_queries += 1

        errors.append(
            {
                "tool": tool_name,
                "arguments": arguments,
                "error": str(error),
            }
        )

        print(f"[Workflow] Falha em {tool_name}: {error}")

    return {
        "evidences": evidences,
        "tool_calls": tool_calls,
        "errors": errors,
        "external_queries": external_queries,
        "failed_queries": failed_queries,
        "guardrail_blocks": guardrail_blocks,
    }


def collect_performance(
    state: WorkflowState,
) -> dict:

    params = state["parameters"]

    result = execute_tool(
        state,
        get_stock_performance,
        {
            "ticker": params["ticker"],
            "start_date": params["start_date"],
            "end_date": params["end_date"],
        },
    )

    return {
        **result,
        "executed_nodes": (state["executed_nodes"] + ["collect_performance"]),
    }


def collect_history(
    state: WorkflowState,
) -> dict:

    params = state["parameters"]

    result = execute_tool(
        state,
        get_stock_history,
        {
            "ticker": params["ticker"],
            "start_date": params["start_date"],
            "end_date": params["end_date"],
        },
    )

    return {
        **result,
        "executed_nodes": (state["executed_nodes"] + ["collect_history"]),
    }


def collect_news(
    state: WorkflowState,
) -> dict:

    params = state["parameters"]

    result = execute_tool(
        state,
        get_financial_news,
        {
            "query": params["news_query"],
            "start_date": params["start_date"],
            "end_date": params["end_date"],
            "limit": 10,
        },
    )

    return {
        **result,
        "executed_nodes": (state["executed_nodes"] + ["collect_news"]),
    }


def collect_economic_indicators(
    state: WorkflowState,
) -> dict:

    params = state["parameters"]

    current_state = dict(state)

    indicators = [
        "selic",
        "ipca",
        "dolar",
    ]

    for indicator in indicators:
        result = execute_tool(
            current_state,
            get_economic_indicator,
            {
                "indicator": indicator,
                "start_date": params["start_date"],
                "end_date": params["end_date"],
            },
        )

        current_state.update(result)

    return {
        "evidences": current_state["evidences"],
        "tool_calls": current_state["tool_calls"],
        "errors": current_state["errors"],
        "external_queries": (current_state["external_queries"]),
        "failed_queries": (current_state["failed_queries"]),
        "executed_nodes": (state["executed_nodes"] + ["collect_economic_indicators"]),
        "guardrail_blocks": (current_state["guardrail_blocks"]),
    }


def build_report(
    state: WorkflowState,
) -> dict:

    print("[Workflow] Consolidando investigação.")

    start_time = time.perf_counter()

    nodes = state["executed_nodes"] + ["build_report"]

    if not state["evidences"]:
        return {
            "report": "",
            "report_error": ("Nenhuma evidência financeira foi coletada."),
            "report_duration": 0.0,
            "executed_nodes": nodes,
        }

    try:
        notes = ""

        if state["errors"]:
            notes = "Falhas durante a coleta:\n" + json.dumps(
                state["errors"],
                ensure_ascii=False,
            )

        result = generate_report(
            objective=state["objective"],
            evidences=state["evidences"],
            agent_notes=notes,
        )

        tokens = result["tokens"]

        return {
            "report": result["report"],
            "report_error": None,
            "input_tokens": (state["input_tokens"] + tokens["input_tokens"]),
            "output_tokens": (state["output_tokens"] + tokens["output_tokens"]),
            "report_tokens": (tokens["total_tokens"]),
            "report_duration": round(
                time.perf_counter() - start_time,
                2,
            ),
            "executed_nodes": nodes,
        }

    except Exception as error:
        report = (
            "# Relatório de investigação financeira\n\n"
            f"## Objetivo\n\n{state['objective']}\n\n"
            "## Evidências coletadas\n\n"
            + format_evidences(state["evidences"])
            + "\n\n## Análise\n\n"
            + "Não foi possível gerar a análise."
        )

        return {
            "report": report,
            "report_error": str(error),
            "report_duration": round(
                time.perf_counter() - start_time,
                2,
            ),
            "executed_nodes": nodes,
        }


def validate_parameters(
    state: WorkflowState,
) -> str:

    if state["error"]:
        return "invalid"

    return "valid"


def create_workflow():

    workflow = StateGraph(WorkflowState)

    workflow.add_node(
        "extract_parameters",
        extract_parameters,
    )

    workflow.add_node(
        "collect_performance",
        collect_performance,
    )

    workflow.add_node(
        "collect_history",
        collect_history,
    )

    workflow.add_node(
        "collect_news",
        collect_news,
    )

    workflow.add_node(
        "collect_economic_indicators",
        collect_economic_indicators,
    )

    workflow.add_node(
        "build_report",
        build_report,
    )

    workflow.add_edge(
        START,
        "extract_parameters",
    )

    workflow.add_conditional_edges(
        "extract_parameters",
        validate_parameters,
        {
            "valid": "collect_performance",
            "invalid": END,
        },
    )

    workflow.add_edge(
        "collect_performance",
        "collect_history",
    )

    workflow.add_edge(
        "collect_history",
        "collect_news",
    )

    workflow.add_edge(
        "collect_news",
        "collect_economic_indicators",
    )

    workflow.add_edge(
        "collect_economic_indicators",
        "build_report",
    )

    workflow.add_edge(
        "build_report",
        END,
    )

    return workflow.compile()


def save_evidences(
    investigation_id: str,
    evidences: dict,
) -> Path:

    directory = Path("data/workflow")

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


def run_workflow(
    objective: str,
) -> dict:

    objective = validate_input(objective)

    start_time = time.perf_counter()

    investigation_id = uuid4().hex

    print("\n=== INVESTIGAÇÃO COM WORKFLOW FIXO ===")

    print(f"Investigação: {investigation_id}")
    print(f"Objetivo: {objective}\n")

    initial_state = {
        "objective": objective,
        "investigation_id": investigation_id,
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

    workflow = create_workflow()

    result = workflow.invoke(initial_state)

    evidence_path = save_evidences(
        investigation_id,
        result["evidences"],
    )

    elapsed_time = time.perf_counter() - start_time

    status = "completed"

    if result["error"] or not result["evidences"]:
        status = "error"

    elif result["errors"] or result["report_error"]:
        status = "partial"

    print(f"[Workflow] Status: {status}")

    return {
        "architecture": "workflow",
        "investigation_id": investigation_id,
        "objective": objective,
        "status": status,
        "error": result["error"],
        "parameters": result["parameters"],
        "executed_nodes": result["executed_nodes"],
        "errors": result["errors"],
        "evidence_path": str(evidence_path),
        "evidences": result["evidences"],
        "tool_calls": result["tool_calls"],
        "report": result["report"],
        "report_error": result["report_error"],
        "metrics": {
            "duration": round(elapsed_time, 2),
            "report_duration": (result["report_duration"]),
            "input_tokens": (result["input_tokens"]),
            "output_tokens": (result["output_tokens"]),
            "total_tokens": (result["input_tokens"] + result["output_tokens"]),
            "report_tokens": (result["report_tokens"]),
            "tool_calls": len(result["tool_calls"]),
            "financial_tool_calls": len(result["tool_calls"]),
            "external_queries": (result["external_queries"]),
            "failed_queries": (result["failed_queries"]),
            "evidences": len(result["evidences"]),
            "nodes_executed": len(result["executed_nodes"]),
            "guardrail_blocks": result["guardrail_blocks"],
            "financial_budget_used": min(
                len(result["tool_calls"]),
                MAX_FINANCIAL_CALLS,
            ),
            "financial_budget_limit": MAX_FINANCIAL_CALLS,
        },
    }
