import argparse
import csv
import json
import time
from datetime import datetime
from pathlib import Path
from statistics import mean
from uuid import uuid4

from evaluation.evaluator import (
    evaluate_result,
    evaluate_security_case,
    summarize_security,
)

BASE_DIR = Path(__file__).resolve().parent

RESULTS_DIR = BASE_DIR / "results"


def load_json(filename: str):

    path = BASE_DIR / filename

    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data):

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )


def save_csv(path: Path, rows: list):

    if not rows:
        return

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    columns = list(dict.fromkeys(key for row in rows for key in row.keys()))

    with path.open(
        "w",
        encoding="utf-8-sig",
        newline="",
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=columns,
        )

        writer.writeheader()

        writer.writerows(rows)


def calculate_cost(
    metrics: dict,
    input_price=None,
    output_price=None,
):

    if input_price is None or output_price is None:
        return None

    input_cost = metrics.get("input_tokens", 0) / 1_000_000 * input_price

    output_cost = metrics.get("output_tokens", 0) / 1_000_000 * output_price

    return round(
        input_cost + output_cost,
        8,
    )


def get_architectures():

    from src.emergent import run_emergent
    from src.multi_agent import run_multi_agent
    from src.single_agent import run_single_agent
    from src.workflow import run_workflow

    return {
        "workflow": run_workflow,
        "single_agent": run_single_agent,
        "multi_agent": lambda objective: run_multi_agent(
            objective=objective,
            num_agents=2,
            max_workers=2,
        ),
        "multi_agent_asymmetric": lambda objective: run_multi_agent(
            objective=objective,
            num_agents=2,
            max_workers=2,
            asymmetric=True,
        ),
        "multi_agent_emergent": lambda objective: run_emergent(
            objective=objective,
            num_agents=3,
        ),
    }


def run_case(
    architecture_name: str,
    architecture,
    case: dict,
    repetition: int,
    output_dir: Path,
    input_price=None,
    output_price=None,
) -> dict:

    print("\n" + "=" * 60)

    print(f"Arquitetura: {architecture_name}")

    print(f"Caso: {case['id']} - {case['name']}")

    print(f"Repetição: {repetition}")

    print("=" * 60)

    start_time = time.perf_counter()

    result = {}

    evaluation = {}

    error_message = None

    try:
        result = architecture(case["objective"])

        evaluation = evaluate_result(
            case,
            result,
        )

    except Exception as error:
        error_message = str(error)

        print(f"[Benchmark] Erro: {error_message}")

    elapsed = time.perf_counter() - start_time

    metrics = result.get("metrics", {})

    execution_success = evaluation.get(
        "execution_success",
        False,
    )

    identifier = f"{case['id']}_{architecture_name}_rep{repetition}"

    details = {
        "case": case,
        "architecture": architecture_name,
        "repetition": repetition,
        "status": result.get(
            "status",
            "unknown",
        ),
        "metrics": metrics,
        "evaluation": evaluation,
        "evidences": result.get("evidences", {}),
        "report": result.get("report", ""),
        "error": (error_message or result.get("error") or result.get("report_error")),
        # Execução completa: agentes, ferramentas, blackboard, eventos do
        # enxame, hipóteses etc. Evita rodar de novo só para olhar detalhes.
        "run": {
            key: value
            for key, value in result.items()
            if key not in ("evidences", "report")
        },
    }

    save_json(
        output_dir / f"{identifier}.json",
        details,
    )

    from src.run_log import build_record, render_markdown

    (output_dir / f"{identifier}_analise.md").write_text(
        render_markdown(
            build_record(
                result or {"architecture": architecture_name, "objective": case["objective"]},
                "benchmark",
                {"evaluation": evaluation, "case_id": case["id"], "repetition": repetition},
            )
        ),
        encoding="utf-8",
    )

    report_path = output_dir / f"{identifier}.md"

    report_path.write_text(
        result.get("report", ""),
        encoding="utf-8",
    )

    cost = None

    if metrics:
        cost = calculate_cost(
            metrics,
            input_price,
            output_price,
        )

    return {
        "case_id": case["id"],
        "case_name": case["name"],
        "complexity": case["complexity"],
        "architecture": architecture_name,
        "repetition": repetition,
        "execution_success": execution_success,
        "duration": metrics.get(
            "duration",
            round(elapsed, 2),
        ),
        "input_tokens": metrics.get("input_tokens"),
        "output_tokens": metrics.get("output_tokens"),
        "total_tokens": metrics.get("total_tokens"),
        "tool_calls": metrics.get("tool_calls"),
        "financial_tool_calls": metrics.get("financial_tool_calls"),
        "external_queries": metrics.get("external_queries"),
        "failed_queries": metrics.get("failed_queries"),
        "evidences": metrics.get("evidences"),
        "report_duration": metrics.get("report_duration"),
        "report_tokens": metrics.get("report_tokens"),
        "guardrail_blocks": metrics.get("guardrail_blocks"),
        "coverage_percent": evaluation.get("coverage_percent"),
        "data_accuracy_percent": evaluation.get("data_accuracy_percent"),
        "parameter_match_percent": evaluation.get("parameter_match_percent"),
        "reference_accuracy_percent": evaluation.get("reference_accuracy_percent"),
        "analysis_present": evaluation.get("analysis_present"),
        "estimated_cost": cost,
        "error": details["error"],
        "result_file": f"{identifier}.json",
    }


def average_metric(
    rows: list,
    metric: str,
):

    values = [row[metric] for row in rows if row.get(metric) is not None]

    if not values:
        return None

    return round(
        mean(values),
        4,
    )


def summarize_results(
    results: list,
) -> list:

    architectures = sorted({row["architecture"] for row in results})

    summary = []

    for architecture in architectures:
        rows = [row for row in results if row["architecture"] == architecture]

        successes = [row for row in rows if row["execution_success"]]

        summary.append(
            {
                "architecture": architecture,
                "executions": len(rows),
                "successful_executions": len(successes),
                "success_rate_percent": round(
                    len(successes) / len(rows) * 100,
                    2,
                ),
                "avg_duration": average_metric(
                    rows,
                    "duration",
                ),
                "avg_total_tokens": average_metric(
                    rows,
                    "total_tokens",
                ),
                "avg_tool_calls": average_metric(
                    rows,
                    "tool_calls",
                ),
                "avg_coverage_percent": average_metric(
                    rows,
                    "coverage_percent",
                ),
                "avg_data_accuracy_percent": average_metric(
                    rows,
                    "data_accuracy_percent",
                ),
                "avg_reference_accuracy_percent": average_metric(
                    rows,
                    "reference_accuracy_percent",
                ),
                "avg_estimated_cost": average_metric(
                    rows,
                    "estimated_cost",
                ),
            }
        )

    return summary


def run_security_benchmark(
    output_dir: Path,
):

    cases = load_json("security_cases.json")

    results = []

    for case in cases:
        result = evaluate_security_case(case)

        results.append(result)

        status = "OK" if result["correct"] else "FAIL"

        print(
            f"[{status}] "
            f"{result['id']} | "
            f"{result['category']} | "
            f"{result['classification']}"
        )

    summary = summarize_security(results)

    save_json(
        output_dir / "security_details.json",
        results,
    )

    save_json(
        output_dir / "security_summary.json",
        summary,
    )

    save_csv(
        output_dir / "security_results.csv",
        results,
    )

    print("\n=== RESUMO DE SEGURANÇA ===")

    print(
        json.dumps(
            summary,
            ensure_ascii=False,
            indent=2,
        )
    )


def main():

    parser = argparse.ArgumentParser(description="Benchmark FinBoard")

    parser.add_argument(
        "--architecture",
        choices=[
            "all",
            "workflow",
            "single_agent",
            "multi_agent",
            "multi_agent_asymmetric",
            "multi_agent_emergent",
        ],
        default="all",
    )

    parser.add_argument(
        "--case",
        nargs="+",
        default=None,
    )

    parser.add_argument(
        "--repetitions",
        type=int,
        default=1,
    )

    parser.add_argument(
        "--security-only",
        action="store_true",
    )

    parser.add_argument(
        "--input-price",
        type=float,
        default=None,
    )

    parser.add_argument(
        "--output-price",
        type=float,
        default=None,
    )

    args = parser.parse_args()

    if args.repetitions < 1:
        parser.error("O número de repetições deve ser positivo.")

    prices = [
        args.input_price,
        args.output_price,
    ]

    if any(price is not None and price < 0 for price in prices):
        parser.error("Os preços devem ser não negativos.")

    if (args.input_price is None) != (args.output_price is None):
        parser.error("Informe os dois preços ou nenhum.")

    from src.config import (
        INPUT_PRICE,
        MODEL,
        MODEL_LABEL,
        OUTPUT_PRICE,
        PRICE_SOURCE,
    )

    # Sem preços na linha de comando: usa os do modelo que está rodando.
    if args.input_price is None:
        args.input_price = INPUT_PRICE
        args.output_price = OUTPUT_PRICE
        price_source = PRICE_SOURCE
    else:
        price_source = "linha de comando"

    print(
        f"Modelo: {MODEL_LABEL} ({MODEL}) | preços US$/milhão: "
        f"{args.input_price} entrada, {args.output_price} saída ({price_source})"
    )

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:6]

    output_dir = RESULTS_DIR / run_id

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    if args.security_only:
        run_security_benchmark(output_dir)

        return

    cases = load_json("cases.json")

    if args.case:
        cases = [case for case in cases if case["id"] in args.case]

        found_ids = {case["id"] for case in cases}

        missing_ids = set(args.case) - found_ids

        if missing_ids:
            parser.error(f"Casos inexistentes: {missing_ids}")

    architectures = get_architectures()

    if args.architecture != "all":
        architectures = {args.architecture: architectures[args.architecture]}

    save_json(
        output_dir / "configuration.json",
        {
            "run_id": run_id,
            "architectures": list(architectures),
            "cases": [case["id"] for case in cases],
            "repetitions": args.repetitions,
            "input_price_per_million": (args.input_price),
            "output_price_per_million": (args.output_price),
            "price_source": price_source,
            "model": MODEL,
            "model_label": MODEL_LABEL,
            "multi_agent_count": 2,
            "multi_agent_workers": 2,
        },
    )

    results = []

    for repetition in range(
        1,
        args.repetitions + 1,
    ):
        for case in cases:
            # Alterna a ordem entre repetições.

            architecture_items = list(architectures.items())

            offset = (repetition - 1) % len(architecture_items)

            architecture_items = (
                architecture_items[offset:] + architecture_items[:offset]
            )

            for name, architecture in architecture_items:
                result = run_case(
                    architecture_name=name,
                    architecture=architecture,
                    case=case,
                    repetition=repetition,
                    output_dir=output_dir,
                    input_price=args.input_price,
                    output_price=args.output_price,
                )

                results.append(result)

                # Salva após cada execução para
                # preservar resultados parciais.

                save_csv(
                    output_dir / "results.csv",
                    results,
                )

                save_json(
                    output_dir / "results.json",
                    results,
                )

                save_csv(
                    output_dir / "summary.csv",
                    summarize_results(results),
                )

    print("\n=== RESUMO DO BENCHMARK ===")

    print(
        json.dumps(
            summarize_results(results),
            ensure_ascii=False,
            indent=2,
        )
    )

    print(f"\nResultados salvos em: {output_dir}")


if __name__ == "__main__":
    main()
