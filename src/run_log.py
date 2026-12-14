"""
Registro completo de cada execução.

Toda investigação gasta tokens; este módulo guarda tudo o que ela
produziu para que os números e o comportamento dos agentes possam ser
revistos sem rodar de novo: modelo e preços usados, custo, métricas,
parâmetros, nós executados, chamadas de ferramenta, atividade de cada
agente (tokens, ferramentas, análise final), blackboard, eventos do
enxame, hipóteses, relações, pedidos, evidências e relatório.

Arquivos em data/runs/ (fora do git, como o resto de data/): um .json
completo e um .md legível só com o qualitativo (análises, hipóteses,
contestações, relações, pedidos, relatório e blackboard).
"""

import json
from datetime import datetime
from pathlib import Path

from src.config import INPUT_PRICE, MODEL, MODEL_LABEL, OUTPUT_PRICE, PRICE_SOURCE
from src.guardrails import redact_secrets

RUNS_DIR = Path("data/runs")


def estimate_cost(metrics: dict, input_price=INPUT_PRICE, output_price=OUTPUT_PRICE) -> float:
    return round(
        (
            metrics.get("input_tokens", 0) * input_price
            + metrics.get("output_tokens", 0) * output_price
        )
        / 1_000_000,
        6,
    )


def build_record(result: dict, source: str, extra: dict | None = None) -> dict:
    metrics = result.get("metrics", {}) or {}
    return {
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "source": source,
        "model": MODEL,
        "model_label": MODEL_LABEL,
        "input_price_per_million": INPUT_PRICE,
        "output_price_per_million": OUTPUT_PRICE,
        "price_source": PRICE_SOURCE,
        "estimated_cost": estimate_cost(metrics),
        **(extra or {}),
        "result": result,
    }


def _quote(text) -> str:
    text = str(text or "").strip()
    return "\n".join(f"> {line}" for line in text.splitlines()) if text else "> (vazio)"


def render_markdown(record: dict) -> str:
    """Versão legível só do que é qualitativo: o que foi analisado,
    concluído, contestado e por quê."""
    result = record.get("result", {})
    metrics = result.get("metrics", {}) or {}
    lines = [
        f"# Execução {result.get('architecture', '')} ({record.get('source', '')})",
        "",
        f"- Salva em: {record.get('saved_at')}",
        f"- Modelo: {record.get('model_label')} ({record.get('model')})",
        f"- Status: {result.get('status')}",
        f"- Tokens: {metrics.get('total_tokens', 0):,} | Latência: {metrics.get('duration', 0)} s"
        f" | Custo estimado: US$ {record.get('estimated_cost')}",
        "",
        "## Objetivo",
        "",
        _quote(result.get("objective")),
        "",
    ]

    if record.get("evaluation"):
        lines += ["## Avaliação do benchmark", "", "```json",
                  json.dumps(record["evaluation"], ensure_ascii=False, indent=2, default=str),
                  "```", ""]

    if result.get("parameters"):
        lines += ["## Parâmetros extraídos", "", "```json",
                  json.dumps(result["parameters"], ensure_ascii=False, indent=2), "```", ""]

    if result.get("hypotheses"):
        lines += ["## Hipóteses do enxame", ""]
        for h in result["hypotheses"]:
            lines.append(
                f"### {h['id']} — {h.get('status', '')} ({h['author']}) "
                f"[{', '.join(h.get('evidences', []))}]"
            )
            lines += ["", _quote(h["text"]), ""]
            for agent, value in h.get("supports", {}).items():
                lines.append(f"- 👍 **{agent}:** {value['reason']}")
            for agent, value in h.get("contests", {}).items():
                lines.append(f"- ✋ **{agent}:** {value['reason']}")
            lines.append("")

    if result.get("relations"):
        lines += ["## Relações entre evidências", ""]
        for r in result["relations"]:
            lines.append(
                f"- **{r['refs'][0]} {r['relation']} {r['refs'][1]}** ({r['agent']}): {r['reason']}"
            )
        lines.append("")

    if result.get("requests"):
        lines += ["## Pedidos de investigação", ""]
        for r in result["requests"]:
            supporters = ", ".join(r.get("supporters", {})) or "nenhum"
            lines.append(
                f"- **{r['id']}** ({r['author']}, apoio: {supporters}) — {r['description']}: "
                f"{r['reason']} → {r['status']}"
                + (f" ({r['evidence']})" if r.get("evidence") else "")
            )
        lines.append("")

    specialization = result.get("specialization")
    if specialization:
        mode = "papéis definidos (roles=True)" if result.get("roles") else "agentes idênticos"
        lines += [
            "## Especialização",
            "",
            f"Modo: {mode}. Ações de cada agente por tipo de evidência "
            f"(índice {specialization.get('index')}: 1/3 = espalhado, 1 = cada um no seu).",
            "",
            "| Agente | Preço | Notícias | Indicadores | Dominante |",
            "|---|---:|---:|---:|---|",
        ]
        for name, counts in specialization.get("table", {}).items():
            lines.append(
                f"| {name} | {counts['preco']} | {counts['noticias']} | "
                f"{counts['indicadores']} | {specialization['dominant'].get(name) or '-'} |"
            )
        if result.get("claims"):
            claims = ", ".join(f"{e} → {a}" for e, a in result["claims"].items())
            lines += ["", f"Reservas: {claims}"]
        lines.append("")

    if result.get("agents"):
        lines += ["## Análise final de cada agente", ""]
        for agent in result["agents"]:
            tokens = agent.get("tokens", {}).get("total_tokens", 0)
            lines.append(f"### {agent['agent']} ({agent.get('status')}, {tokens:,} tokens)")
            lines += ["", _quote(agent.get("final_analysis")), ""]
    elif result.get("final_analysis"):
        lines += ["## Análise final do agente", "", _quote(result["final_analysis"]), ""]

    if result.get("errors") or result.get("report_error") or result.get("error"):
        lines += ["## Falhas", "", "```json",
                  json.dumps({"error": result.get("error"),
                              "report_error": result.get("report_error"),
                              "errors": result.get("errors")},
                             ensure_ascii=False, indent=2, default=str),
                  "```", ""]

    lines += ["## Relatório", "", result.get("report") or "(sem relatório)", ""]

    if result.get("blackboard"):
        lines += ["## Blackboard (registro completo)", "", "```text",
                  result["blackboard"].strip(), "```", ""]

    return redact_secrets("\n".join(lines))


def save_run(result: dict, source: str, extra: dict | None = None) -> Path:
    """Grava a execução inteira e devolve o caminho do arquivo."""
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    architecture = result.get("architecture", "desconhecida")
    run_id = str(result.get("investigation_id") or result.get("blackboard_id") or "")[:8]
    path = RUNS_DIR / f"{stamp}_{architecture}_{source}_{run_id or 'sem-id'}.json"
    record = build_record(result, source, extra)
    text = json.dumps(record, ensure_ascii=False, indent=2, default=str)
    path.write_text(redact_secrets(text), encoding="utf-8")
    path.with_suffix(".md").write_text(render_markdown(record), encoding="utf-8")
    return path
