import json

from src.config import model
from src.guardrails import (
    redact_secrets,
    sanitize_external_data,
    validate_output,
)
from src.message_utils import extract_text
from src.prompts import REPORT_PROMPT


def compact_data(data):

    if isinstance(data, dict):
        return {key: compact_data(value) for key, value in data.items() if key != "url"}

    if isinstance(data, list):
        return [compact_data(item) for item in data]

    return sanitize_external_data(data)


def compact_evidences(evidences: dict) -> dict:

    return {
        evidence_id: {
            "tool": evidence["tool"],
            "source": evidence["source"],
            "data": compact_data(evidence["data"]),
        }
        for evidence_id, evidence in evidences.items()
    }


def format_stock_performance(
    evidence_id: str,
    data: dict,
) -> str:

    best = data["best_day"]
    worst = data["worst_day"]

    return f"""
### Desempenho de {data["ticker"]} [{evidence_id}]

- Período: {data["start_date"]} a {data["end_date"]}
- Pregões: {data["trading_days"]}
- Preço inicial ajustado: R$ {data["initial_price"]:.2f}
- Preço final ajustado: R$ {data["final_price"]:.2f}
- Retorno acumulado: {data["return_percent"]:.2f}%
- Maior preço do período: R$ {data["highest_price"]:.2f}
- Menor preço do período: R$ {data["lowest_price"]:.2f}
- Volatilidade diária: {data["daily_volatility_percent"]}%
- Volume médio diário: {data["average_volume"]} ações
- Melhor pregão: {best["date"]} ({best["return_percent"]}%)
- Pior pregão: {worst["date"]} ({worst["return_percent"]}%)

Fonte: {data["source"]}
"""


def format_stock_history(
    evidence_id: str,
    data: dict,
) -> str:

    lines = [
        f"### Histórico de {data['ticker']} [{evidence_id}]",
        "",
        "| Data | Abertura | Máxima | Mínima | Fechamento | Volume |",
        "|---|---:|---:|---:|---:|---:|",
    ]

    for item in data["history"]:
        lines.append(
            f"| {item['date']} "
            f"| {item['open']:.2f} "
            f"| {item['high']:.2f} "
            f"| {item['low']:.2f} "
            f"| {item['close']:.2f} "
            f"| {item['volume']} |"
        )

    if data.get("truncated"):
        lines.append("\nHistórico limitado aos últimos registros.")

    lines.append(f"\nFonte: {data['source']}")

    return "\n".join(lines)


def format_news(
    evidence_id: str,
    data: dict,
) -> str:

    lines = [
        f"### Notícias financeiras [{evidence_id}]",
        "",
        f"Pesquisa: {data['query']}",
        "",
    ]

    if not data["news"]:
        lines.append("Nenhuma notícia encontrada.")

    for index, news in enumerate(data["news"], start=1):
        reference = f"{evidence_id}-N{index}"

        lines.extend(
            [
                f"**{reference} — {news['title']}**",
                "",
                f"- Veículo: {news['publisher']}",
                f"- Publicação: {news['published_at']}",
                f"- [Acessar notícia]({news['url']})",
                "",
            ]
        )

    lines.append(
        "Observação: foram coletados títulos e metadados, "
        "não o conteúdo integral das notícias."
    )

    return "\n".join(lines)


def format_economic_indicator(
    evidence_id: str,
    data: dict,
) -> str:

    first = data.get("first_value")
    last = data.get("last_value")

    lines = [
        f"### {data['indicator']} [{evidence_id}]",
        "",
        f"- Unidade: {data['unit']}",
        f"- Registros: {data['total_records']}",
    ]

    if first and last:
        lines.extend(
            [
                f"- Valor inicial: {first['value']} ({first['date']})",
                f"- Valor final: {last['value']} ({last['date']})",
            ]
        )

    else:
        lines.append("- Nenhum valor disponível.")

    lines.extend(
        [
            f"- Fonte: {data['source']}",
            f"- [Consultar fonte]({data['url']})",
        ]
    )

    return "\n".join(lines)


def format_evidences(evidences: dict) -> str:

    sections = []

    formatters = {
        "get_stock_performance": format_stock_performance,
        "get_stock_history": format_stock_history,
        "get_financial_news": format_news,
        "get_economic_indicator": format_economic_indicator,
    }

    for evidence_id, evidence in evidences.items():
        tool_name = evidence["tool"]
        data = evidence["data"]

        formatter = formatters.get(tool_name)

        if formatter:
            sections.append(formatter(evidence_id, data))

    return "\n\n".join(sections)


def generate_report(
    objective: str,
    evidences: dict,
    agent_notes: str = "",
) -> dict:

    compact = compact_evidences(evidences)

    # Identifica individualmente as notícias para que
    # o modelo possa referenciá-las sem copiar URLs.
    for evidence_id, evidence in compact.items():
        if evidence["tool"] == "get_financial_news":
            for index, news in enumerate(
                evidence["data"]["news"],
                start=1,
            ):
                news["reference"] = f"{evidence_id}-N{index}"

    context = json.dumps(
        compact,
        ensure_ascii=False,
        separators=(",", ":"),
    )

    response = model.invoke(
        [
            {
                "role": "system",
                "content": REPORT_PROMPT,
            },
            {
                "role": "user",
                "content": f"""
OBJETIVO:
{objective}

EVIDÊNCIAS:
{context}

CONTRIBUIÇÕES DOS AGENTES:
{sanitize_external_data(agent_notes[-2500:])}

Produza apenas a interpretação das evidências.
""",
            },
        ]
    )

    # Extrai o texto retornado pelo modelo.
    response_text = extract_text(response)

    if not response_text:
        raise ValueError("O modelo não retornou conteúdo textual.")

    validation = validate_output(
        response_text,
        evidences,
    )

    analysis = validation["text"]

    security_warnings = validation["warnings"]

    if security_warnings:
        print("[Guardrails] " + " | ".join(security_warnings))

        analysis = (
            "A interpretação automática foi retida "
            "por não atender às verificações de saída. "
            "As evidências originais permanecem disponíveis."
        )

    facts = format_evidences(evidences)

    report = (
        "# Relatório de investigação financeira\n\n"
        f"## Objetivo\n\n{objective}\n\n"
        f"## Evidências coletadas\n\n{facts}\n\n"
        f"## Análise e interpretação\n\n{analysis}"
    )

    report = redact_secrets(report)

    usage = response.usage_metadata or {}

    input_tokens = usage.get("input_tokens", 0)
    output_tokens = usage.get("output_tokens", 0)

    return {
        "report": report,
        "analysis": analysis,
        "security_warnings": security_warnings,
        "tokens": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
    }
