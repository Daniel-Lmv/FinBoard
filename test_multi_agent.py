from pprint import pprint

from src.multi_agent import run_multi_agent

objective = """
Investigue o desempenho das ações PETR4 entre
3 e 30 de novembro de 2026.

Identifique as principais variações de preço
e investigue possíveis fatores associados ao
comportamento do ativo.

Utilize evidências financeiras e notícias do período.
"""


result = run_multi_agent(
    objective=objective,
    num_agents=2,
    max_workers=2,
)


print("\n=== BLACKBOARD ===")

print(result["blackboard"])


print("\n=== TÓPICOS RESERVADOS ===")

pprint(result["claims"])


print("\n=== ATIVIDADES DOS AGENTES ===")

for agent in result["agents"]:
    print(f"\nAgente: {agent['agent']}")
    print(f"Status: {agent['status']}")
    print(f"Duração: {agent['duration']}s")
    print(f"Tokens: {agent['tokens']}")

    print("\nContribuição final:")

    print(
        agent.get(
            "final_analysis",
            "Nenhuma contribuição registrada.",
        )
    )

    if agent["error"]:
        print(f"Erro: {agent['error']}")

    for call in agent["tool_calls"]:
        print(f"Ferramenta: {call['name']} | Argumentos: {call['args']}")


print("\n=== RELATÓRIO FINAL ===")

print(result["report"])

if result["report_error"]:
    print(result["report_error"])

print("\n=== EVIDÊNCIAS COLETADAS ===")

for evidence_id, evidence in result["evidences"].items():
    print(f"\nEvidência: {evidence_id}")

    print(f"Agente: {evidence['agent']}")

    print(f"Ferramenta: {evidence['tool']}")

    print(f"Fonte: {evidence['source']}")

    print(f"Argumentos: {evidence['arguments']}")


print("\n=== ARQUIVO DE EVIDÊNCIAS ===")

print(result["evidence_path"])

print("\n=== MÉTRICAS ===")

pprint(result["metrics"])


from src.run_log import save_run

print("\nExecução salva em", save_run(result, "teste"))
