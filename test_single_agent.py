from pprint import pprint

from src.single_agent import run_single_agent

objective = """
Investigue o desempenho das ações PETR4 entre
3 e 30 de novembro de 2026.

Identifique as principais variações de preço
e investigue possíveis fatores associados ao
comportamento do ativo.

Utilize evidências financeiras e notícias do período.
"""


result = run_single_agent(
    objective=objective,
)


print("\n=== STATUS ===")

print(result["status"])

if result["error"]:
    print(result["error"])


print("\n=== ATIVIDADES DO AGENTE ===")

for call in result["tool_calls"]:
    print(f"Ferramenta: {call['name']} | Argumentos: {call['args']}")


print("\n=== ANÁLISE DO AGENTE ===")

print(result["final_analysis"])


print("\n=== RELATÓRIO FINAL ===")

print(result["report"])

if result["report_error"]:
    print(result["report_error"])


print("\n=== EVIDÊNCIAS COLETADAS ===")

for evidence_id, evidence in result["evidences"].items():
    print(f"\nEvidência: {evidence_id}")

    print(f"Ferramenta: {evidence['tool']}")

    print(f"Fonte: {evidence['source']}")

    print(f"Argumentos: {evidence['arguments']}")


print("\n=== ARQUIVO DE EVIDÊNCIAS ===")

print(result["evidence_path"])


print("\n=== MÉTRICAS ===")

pprint(result["metrics"])


from src.run_log import save_run

print("\nExecução salva em", save_run(result, "teste"))
