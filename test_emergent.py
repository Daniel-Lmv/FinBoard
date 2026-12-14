"""Teste rápido do multiagente emergente (usa a API configurada no .env)."""

import json

from src.emergent import run_emergent

result = run_emergent(
    "Investigue o desempenho da PETR4 entre 3 e 30 de novembro de 2026. "
    "Identifique as principais variações de preço e possíveis fatores "
    "associados utilizando notícias do período.",
    num_agents=3,
)

print("\nStatus:", result["status"])
print("Métricas:", json.dumps(result["metrics"], indent=2, ensure_ascii=False))
print("\nHipóteses:")
for h in result["hypotheses"]:
    print(f"- {h['id']} [{h['status']}] {h['author']}: {h['text']}")
print("\nRelatório:\n", result["report"][:1500])


from src.run_log import save_run

print("\nExecução salva em", save_run(result, "teste"))
