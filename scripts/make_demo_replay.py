"""
Gera evaluation/published/demo_replay.json, o replay que a página
"Sala dos agentes" toca sem chamar a API.

Duas formas:

    # A partir de uma execução já salva (não gasta API):
    python -m scripts.make_demo_replay --from data/runs/<arquivo>.json

    # Rodando uma investigação nova (gasta uma execução do emergente):
    python -m scripts.make_demo_replay --objective "Investigue a PETR4 ..."

Não sobrescreve um demo existente sem --force.
"""

import argparse
import json
from pathlib import Path

from src.guardrails import redact_secrets

DEMO_PATH = Path("evaluation/published/demo_replay.json")

DEFAULT_OBJECTIVE = (
    "Investigue o desempenho da PETR4 entre 3 e 30 de novembro de 2026. "
    "Identifique as principais variações de preço e possíveis fatores "
    "associados utilizando notícias do período."
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera o replay de demonstração.")
    parser.add_argument("--from", dest="source", type=Path, default=None,
                        help="execução salva em data/runs/ (não usa a API)")
    parser.add_argument("--objective", default=DEFAULT_OBJECTIVE)
    parser.add_argument("--force", action="store_true",
                        help="sobrescreve o demo existente")
    args = parser.parse_args()

    if DEMO_PATH.exists() and not args.force:
        parser.error(f"{DEMO_PATH} já existe. Use --force para substituir.")

    if args.source:
        record = json.loads(args.source.read_text(encoding="utf-8"))
        record = record if "result" in record else {"result": record}
    else:
        from src.emergent import run_emergent
        from src.run_log import build_record, save_run

        result = run_emergent(args.objective, num_agents=3)
        print("Execução salva também em", save_run(result, "demo"))
        record = build_record(result, "demo")

    result = record["result"]
    if result.get("architecture") != "multi_agent_emergent" or not result.get("board_events"):
        parser.error("A execução não é do emergente reativo ou não tem eventos do blackboard.")

    record["demo"] = True
    DEMO_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEMO_PATH.write_text(
        redact_secrets(json.dumps(record, ensure_ascii=False, indent=2, default=str)),
        encoding="utf-8",
    )
    metrics = result.get("metrics", {})
    print(
        f"Demo salvo em {DEMO_PATH}: {len(result['board_events'])} eventos, "
        f"{metrics.get('hypotheses_total', 0)} hipóteses, "
        f"{metrics.get('total_tokens', 0):,} tokens."
    )


if __name__ == "__main__":
    main()
