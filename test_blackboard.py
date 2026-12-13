from concurrent.futures import ThreadPoolExecutor

from src.blackboard import Blackboard

board = Blackboard()

arguments = {
    "ticker": "PETR4",
    "start_date": "2026-11-03",
    "end_date": "2026-11-30",
}


print("\n=== TESTE DE CONCORRÊNCIA ===")


def reserve_query(agent):

    return board.begin_query(
        agent_name=agent,
        tool_name="get_stock_performance",
        arguments=arguments,
    )


with ThreadPoolExecutor(
    max_workers=3,
) as executor:
    results = list(
        executor.map(
            reserve_query,
            ["Agent-1", "Agent-2", "Agent-3"],
        )
    )


for result in results:
    print(result)


assert sum(result["status"] == "execute" for result in results) == 1


assert sum(result["status"] == "busy" for result in results) == 2


print("\n=== REGISTRANDO EVIDÊNCIA ===")


key = board.make_query_key(
    "get_stock_performance",
    arguments,
)

owner = board.in_progress[key]

result = board.finish_query(
    key=key,
    agent_name=owner,
    tool_name="get_stock_performance",
    arguments=arguments,
    result={
        "success": True,
        "source": "Fonte simulada",
        "return_percent": -17.51,
    },
)

print(result)

assert result["status"] == "collected"


print("\n=== TESTE DE CACHE ===")


cached = board.begin_query(
    agent_name="Agent-4",
    tool_name="get_stock_performance",
    arguments={
        **arguments,
        "ticker": "petr4.sa",
    },
)

print(cached)

assert cached["status"] == "cached"


print("\n=== CONSULTANDO EVIDÊNCIA ===")

evidence = board.get_evidence("E001")

print(evidence)

assert evidence["success"] is True

assert evidence["evidence"]["data"]["return_percent"] == -17.51


print("\n=== TESTE DE FALHA E NOVA TENTATIVA ===")

failed_arguments = {
    **arguments,
    "ticker": "VALE3",
}

failed_query = board.begin_query(
    "Agent-1",
    "get_stock_performance",
    failed_arguments,
)

assert failed_query["status"] == "execute"

board.finish_query(
    key=failed_query["key"],
    agent_name="Agent-1",
    tool_name="get_stock_performance",
    arguments=failed_arguments,
    result={
        "success": False,
        "error": "Falha simulada",
    },
)

retry = board.begin_query(
    "Agent-2",
    "get_stock_performance",
    failed_arguments,
)

assert retry["status"] == "execute"

board.finish_query(
    key=retry["key"],
    agent_name="Agent-2",
    tool_name="get_stock_performance",
    arguments=failed_arguments,
    result={
        "success": True,
        "source": "Fonte simulada",
    },
)


print("\n=== BLACKBOARD ===")

print(board.read())


print("\n=== MÉTRICAS ===")

print(board.metrics)


print("\nTodos os testes passaram!")
