import json
import time
from concurrent.futures import (
    ThreadPoolExecutor,
    as_completed,
)

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelRequest,
    ToolCallRequest,
    dynamic_prompt,
    wrap_tool_call,
)
from langchain_core.messages import (
    AIMessage,
    ToolMessage,
)

from src.blackboard import (
    BLACKBOARD_TOOLS,
    AgentContext,
    Blackboard,
)
from src.config import model
from src.guardrails import (
    ExecutionBudget,
    GuardrailError,
    sanitize_external_data,
    validate_input,
    validate_tool_call,
)
from src.message_utils import extract_text
from src.prompts import AGENT_PROMPT, ASYMMETRIC_AGENT_PROMPT
from src.report import (
    compact_data,
    generate_report,
)
from src.tools import TOOLS

ALL_TOOLS = TOOLS + BLACKBOARD_TOOLS

FINANCIAL_TOOL_NAMES = {tool.name for tool in TOOLS}

MAX_BOARD_CHARS = 4000

MAX_RECURSION = 20

# Quebra de simetria: cada agente enxerga uma fatia diferente
# das ferramentas e parte de uma perspectiva diferente.
# Não há supervisor: a coordenação continua emergindo do Blackboard.
ASYMMETRIC_PROFILES = [
    {
        "name": "Agent-Mercado",
        "tools": ["get_stock_performance", "get_stock_history"],
        "perspective": (
            "Você investiga o comportamento do preço: retorno, "
            "volatilidade, volume e os pregões com maiores "
            "variações. Seu ponto de partida são os números do ativo."
        ),
    },
    {
        "name": "Agent-Contexto",
        "tools": ["get_financial_news", "get_economic_indicator"],
        "perspective": (
            "Você investiga o contexto: notícias do período e "
            "indicadores econômicos (Selic, IPCA e dólar). Seu ponto "
            "de partida são os acontecimentos externos ao preço."
        ),
    },
    {
        "name": "Agent-Cetico",
        "tools": [],
        "perspective": (
            "Você não coleta dados. Leia as evidências dos outros "
            "agentes, procure contradições, erros de ordem "
            "cronológica e associações sem sustentação, e registre "
            "suas críticas no Blackboard."
        ),
    },
]


@dynamic_prompt
def update_agent_prompt(request: ModelRequest) -> str:

    context = request.runtime.context

    board_content = context.board.read()

    if len(board_content) > MAX_BOARD_CHARS:
        board_content = (
            "[Registros anteriores omitidos]\n" + board_content[-MAX_BOARD_CHARS:]
        )

    board_state = sanitize_external_data(context.board.get_context())

    board_content = sanitize_external_data(board_content)

    base_prompt = ASYMMETRIC_AGENT_PROMPT if context.perspective else AGENT_PROMPT

    perspective = (
        f"\nSUA PERSPECTIVA:\n{context.perspective}\n" if context.perspective else ""
    )

    return f"""
{base_prompt}

AGENTE:
{context.name}
{perspective}
ESTADO DO BLACKBOARD:
<state>
{board_state}
</state>

REGISTROS RECENTES:
<blackboard>
{board_content or "(vazio)"}
</blackboard>

Decida sua próxima contribuição com base
nas informações disponíveis.
"""


def make_tool_message(
    tool_call: dict,
    content: dict,
) -> ToolMessage:

    compact_content = compact_data(content)

    return ToolMessage(
        content=json.dumps(
            compact_content,
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        tool_call_id=tool_call["id"],
        name=tool_call["name"],
    )


@wrap_tool_call
def control_financial_tools(
    request: ToolCallRequest,
    handler,
):

    tool_call = request.tool_call

    tool_name = tool_call["name"]

    arguments = tool_call["args"]

    if tool_name not in FINANCIAL_TOOL_NAMES:
        response = handler(request)

        if tool_name in {
            "read_evidence",
            "read_blackboard",
        } and isinstance(response, ToolMessage):
            if isinstance(response.content, str):
                try:
                    content = json.loads(response.content)

                except json.JSONDecodeError:
                    content = response.content

            else:
                content = response.content

            return make_tool_message(
                tool_call,
                compact_data(content),
            )

        return response

    context = request.runtime.context

    board = context.board

    try:
        board.budget.consume()

    except GuardrailError as error:
        return make_tool_message(
            tool_call,
            {
                "status": "blocked",
                "error": str(error),
            },
        )

    try:
        validate_tool_call(
            tool_name,
            arguments,
        )

    except GuardrailError as error:
        board.budget.register_block()

        print(f"[Guardrails] {context.name}: {error}")

        return make_tool_message(
            tool_call,
            {
                "status": "blocked",
                "error": str(error),
            },
        )

    query = board.begin_query(
        agent_name=context.name,
        tool_name=tool_name,
        arguments=arguments,
    )

    if query["status"] == "cached":
        evidence = query["evidence"]

        print(f"[{context.name}] Reutilizando {evidence['id']}")

        return make_tool_message(
            tool_call,
            {
                "status": "cached",
                "message": ("Consulta já realizada. Utilize a evidência existente."),
                "evidence": evidence,
            },
        )

    if query["status"] == "busy":
        print(f"[{context.name}] Consulta em andamento por {query['owner']}")

        return make_tool_message(
            tool_call,
            {
                "status": "busy",
                "message": (
                    "Outro agente está realizando "
                    "essa consulta. Escolha uma "
                    "atividade complementar."
                ),
                "owner": query["owner"],
            },
        )

    print(f"[{context.name}] Executando {tool_name}")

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

    registered = board.finish_query(
        key=query["key"],
        agent_name=context.name,
        tool_name=tool_name,
        arguments=arguments,
        result=result,
    )

    if registered["status"] == "collected":
        evidence_id = registered["evidence"]["id"]

        print(f"[{context.name}] Evidência {evidence_id} registrada")

    return make_tool_message(
        tool_call,
        registered,
    )


def create_financial_agent(tool_names=None):

    if tool_names is None:
        tools = ALL_TOOLS

    else:
        tools = [
            tool for tool in TOOLS if tool.name in tool_names
        ] + BLACKBOARD_TOOLS

    return create_agent(
        model=model,
        tools=tools,
        context_schema=AgentContext,
        middleware=[
            update_agent_prompt,
            control_financial_tools,
        ],
    )


def get_message_tokens(
    messages: list,
) -> dict:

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


def get_tool_calls(
    messages: list,
) -> list:

    calls = []

    for message in messages:
        if isinstance(message, AIMessage):
            calls.extend(message.tool_calls)

    return calls


def run_agent(
    name: str,
    objective: str,
    board: Blackboard,
    profile: dict | None = None,
) -> dict:

    start_time = time.perf_counter()

    context = AgentContext(
        name=name,
        board=board,
        perspective=profile["perspective"] if profile else "",
    )

    print(f"[{name}] Iniciando investigação.")

    messages = []
    final_analysis = ""

    try:
        agent = create_financial_agent(
            profile["tools"] if profile else None
        )

        for state in agent.stream(
            {
                "messages": [
                    {
                        "role": "user",
                        "content": objective,
                    }
                ],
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
                final_analysis = extract_text(last_message)

                if final_analysis:
                    board.write(
                        name,
                        "CONTRIBUIÇÃO FINAL:\n" + final_analysis[:950],
                    )

        status = "completed"

        error_message = None

        print(f"[{name}] Investigação concluída.")

    except Exception as error:
        status = "error"

        error_message = str(error)

        print(f"[{name}] Erro: {error_message}")

    elapsed_time = time.perf_counter() - start_time

    return {
        "agent": name,
        "status": status,
        "error": error_message,
        "duration": round(elapsed_time, 2),
        "messages": messages,
        "final_analysis": final_analysis,
        "tokens": get_message_tokens(messages),
        "tool_calls": get_tool_calls(messages),
    }


def run_multi_agent(
    objective: str,
    num_agents: int = 3,
    max_workers: int = 2,
    asymmetric: bool = False,
) -> dict:

    objective = validate_input(objective)

    if not 1 <= num_agents <= 5:
        raise ValueError("Utilize entre 1 e 5 agentes.")

    if max_workers < 1:
        raise ValueError("max_workers deve ser maior que zero.")

    start_time = time.perf_counter()

    board = Blackboard()
    board.budget = ExecutionBudget()

    results = []

    print("\n=== INVESTIGAÇÃO MULTIAGENTE ===")

    print(f"Blackboard: {board.id}")
    print(f"Agentes: {num_agents}")
    print(f"Workers: {max_workers}")
    print(f"Objetivo: {objective}\n")

    with ThreadPoolExecutor(
        max_workers=min(
            max_workers,
            num_agents,
        )
    ) as executor:
        if asymmetric:
            profiles = [
                ASYMMETRIC_PROFILES[index % len(ASYMMETRIC_PROFILES)]
                for index in range(num_agents)
            ]

            names = [
                profile["name"]
                if index < len(ASYMMETRIC_PROFILES)
                else f"{profile['name']}-{index + 1}"
                for index, profile in enumerate(profiles)
            ]

        else:
            profiles = [None] * num_agents

            names = [f"Agent-{index + 1}" for index in range(num_agents)]

        futures = [
            executor.submit(
                run_agent,
                names[index],
                objective,
                board,
                profiles[index],
            )
            for index in range(num_agents)
        ]

        for future in as_completed(futures):
            results.append(future.result())

    print("\nConsolidando investigação...")

    report_start = time.perf_counter()

    report = ""

    report_tokens = get_message_tokens([])

    report_error = None

    if board.get_evidences():
        try:
            report_result = generate_report(
                objective=objective,
                evidences=board.get_evidences(),
                agent_notes=board.read(),
            )

            report = report_result["report"]

            report_tokens = report_result["tokens"]

        except Exception as error:
            report_error = str(error)

    else:
        report_error = "Nenhuma evidência financeira foi coletada."

    report_duration = time.perf_counter() - report_start

    input_tokens = report_tokens["input_tokens"]

    output_tokens = report_tokens["output_tokens"]

    for result in results:
        input_tokens += result["tokens"]["input_tokens"]

        output_tokens += result["tokens"]["output_tokens"]

    elapsed_time = time.perf_counter() - start_time

    return {
        "architecture": (
            "multi_agent_asymmetric" if asymmetric else "multi_agent"
        ),
        "asymmetric": asymmetric,
        "objective": objective,
        "blackboard_id": board.id,
        "blackboard_path": str(board.path),
        "evidence_path": str(board.evidence_path),
        "blackboard": board.read(),
        "claims": dict(board.claims),
        "evidences": board.get_evidences(),
        "agents": results,
        "report": report,
        "report_error": report_error,
        "metrics": {
            "duration": round(elapsed_time, 2),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": (input_tokens + output_tokens),
            "tool_calls": sum(len(result["tool_calls"]) for result in results),
            "agents_completed": sum(
                result["status"] == "completed" for result in results
            ),
            "agents_failed": sum(result["status"] == "error" for result in results),
            **board.metrics,
            "report_duration": round(report_duration, 2),
            "report_tokens": report_tokens["total_tokens"],
            "financial_tool_calls": sum(
                call["name"] in FINANCIAL_TOOL_NAMES
                for result in results
                for call in result["tool_calls"]
            ),
            "cross_agent_reads": sum(
                (
                    call["name"] == "read_evidence"
                    and board.get_evidences()
                    .get(
                        call["args"].get("evidence_id", "").upper(),
                        {},
                    )
                    .get("agent")
                    not in (None, result["agent"])
                )
                for result in results
                for call in result["tool_calls"]
            ),
            "financial_calls_by_agent": {
                result["agent"]: sum(
                    call["name"] in FINANCIAL_TOOL_NAMES
                    for call in result["tool_calls"]
                )
                for result in results
            },
            "guardrail_blocks": board.budget.blocked,
            "financial_budget_used": board.budget.calls,
            "financial_budget_limit": board.budget.max_calls,
        },
    }
