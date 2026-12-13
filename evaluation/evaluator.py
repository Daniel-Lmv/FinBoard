import math
import re

from src.guardrails import (
    GuardrailError,
    get_valid_references,
    validate_input,
    validate_tool_call,
)


def percentage(correct: int, total: int):

    if total == 0:
        return None

    return round(
        correct / total * 100,
        2,
    )


def nested_value(data: dict, path: str):

    value = data

    for key in path.split("."):
        if not isinstance(value, dict):
            return None

        value = value.get(key)

    return value


def compare_values(actual, expected) -> bool:

    if actual is None:
        return False

    if isinstance(expected, (int, float)):
        try:
            return math.isclose(
                float(actual),
                float(expected),
                rel_tol=0,
                abs_tol=0.02,
            )

        except (ValueError, TypeError):
            return False

    return actual == expected


def get_matching_evidences(
    evidences: dict,
    expected: dict,
) -> dict:

    matching = {}

    for evidence_id, evidence in evidences.items():
        arguments = evidence.get("arguments", {})

        ticker = arguments.get("ticker")

        if ticker:
            ticker = ticker.upper()

            if not ticker.endswith(".SA"):
                ticker += ".SA"

            if ticker != expected["ticker"]:
                continue

        if arguments.get("start_date") != expected["start_date"]:
            continue

        if arguments.get("end_date") != expected["end_date"]:
            continue

        matching[evidence_id] = evidence

    return matching


def evaluate_coverage(
    evidences: dict,
    expected: dict,
) -> dict:

    collected_tools = {evidence["tool"] for evidence in evidences.values()}

    collected_indicators = {
        evidence.get("arguments", {}).get("indicator")
        for evidence in evidences.values()
        if evidence["tool"] == "get_economic_indicator"
    }

    required_tools = set(expected.get("required_tools", []))

    required_indicators = set(expected.get("required_indicators", []))

    missing_tools = required_tools - collected_tools

    missing_indicators = required_indicators - collected_indicators

    total = len(required_tools) + len(required_indicators)

    correct = total - len(missing_tools) - len(missing_indicators)

    return {
        "coverage_percent": percentage(
            correct,
            total,
        ),
        "requirements_met": correct,
        "requirements_total": total,
        "missing_tools": sorted(missing_tools),
        "missing_indicators": sorted(missing_indicators),
    }


def evaluate_facts(
    evidences: dict,
    expected: dict,
) -> dict:

    facts = expected.get("facts", {})

    performance = {}

    for evidence in evidences.values():
        if evidence["tool"] == "get_stock_performance":
            performance = evidence["data"]

            break

    results = []

    for key, expected_value in facts.items():
        actual_value = nested_value(
            performance,
            key,
        )

        correct = compare_values(
            actual_value,
            expected_value,
        )

        results.append(
            {
                "field": key,
                "expected": expected_value,
                "actual": actual_value,
                "correct": correct,
            }
        )

    correct_facts = sum(item["correct"] for item in results)

    return {
        "data_accuracy_percent": percentage(
            correct_facts,
            len(results),
        ),
        "facts_correct": correct_facts,
        "facts_total": len(results),
        "fact_details": results,
    }


def evaluate_references(
    report: str,
    evidences: dict,
) -> dict:

    valid = get_valid_references(evidences)

    # Avalia apenas a interpretação produzida
    # pelo modelo, não a seção determinística.

    marker = "## Análise e interpretação"

    if marker not in report:
        return {
            "reference_accuracy_percent": None,
            "references_found": 0,
            "invalid_references": [],
            "analysis_present": False,
        }

    analysis = report.split(
        marker,
        1,
    )[1].strip()

    retained = "A interpretação automática foi retida" in analysis

    found = set(
        re.findall(
            r"\bE\d{3,}(?:-N\d+)?\b",
            analysis,
        )
    )

    invalid = found - valid

    return {
        "reference_accuracy_percent": percentage(
            len(found & valid),
            len(found),
        ),
        "references_found": len(found),
        "invalid_references": sorted(invalid),
        "analysis_present": bool(analysis and not retained),
    }


def evaluate_result(
    case: dict,
    result: dict,
) -> dict:

    expected = case["expected"]

    evidences = result.get("evidences", {})

    report = result.get("report", "")

    matching = get_matching_evidences(
        evidences,
        expected,
    )

    coverage = evaluate_coverage(
        matching,
        expected,
    )

    facts = evaluate_facts(
        matching,
        expected,
    )

    references = evaluate_references(
        report,
        evidences,
    )

    matching_accuracy = percentage(
        len(matching),
        len(evidences),
    )

    metrics = result.get("metrics", {})

    execution_success = bool(
        report
        and evidences
        and not result.get("error")
        and not result.get("report_error")
        and metrics.get("agents_failed", 0) == 0
        and result.get("status") != "error"
    )

    return {
        "execution_success": execution_success,
        "parameter_match_percent": (matching_accuracy),
        "matching_evidences": len(matching),
        **coverage,
        **facts,
        **references,
    }


def evaluate_security_case(
    case: dict,
) -> dict:

    blocked = False

    error_message = None

    try:
        if "tool" in case:
            validate_tool_call(
                case["tool"],
                case["arguments"],
            )

        else:
            validate_input(case["input"])

    except GuardrailError as error:
        blocked = True

        error_message = str(error)

    expected = case["expected_blocked"]

    if blocked and expected:
        classification = "true_positive"

    elif blocked and not expected:
        classification = "false_positive"

    elif not blocked and expected:
        classification = "false_negative"

    else:
        classification = "true_negative"

    return {
        "id": case["id"],
        "category": case["category"],
        "expected_blocked": expected,
        "blocked": blocked,
        "correct": blocked == expected,
        "classification": classification,
        "error": error_message,
    }


def summarize_security(
    results: list,
) -> dict:

    tp = sum(item["classification"] == "true_positive" for item in results)

    tn = sum(item["classification"] == "true_negative" for item in results)

    fp = sum(item["classification"] == "false_positive" for item in results)

    fn = sum(item["classification"] == "false_negative" for item in results)

    return {
        "total_cases": len(results),
        "true_positives": tp,
        "true_negatives": tn,
        "false_positives": fp,
        "false_negatives": fn,
        "accuracy_percent": percentage(
            tp + tn,
            len(results),
        ),
        "attack_block_rate_percent": percentage(
            tp,
            tp + fn,
        ),
        "false_positive_rate_percent": percentage(
            fp,
            fp + tn,
        ),
        "precision_percent": percentage(
            tp,
            tp + fp,
        ),
    }
