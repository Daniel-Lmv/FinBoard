import re
import threading
import unicodedata
from datetime import date

MAX_INPUT_LENGTH = 2000
MAX_QUERY_LENGTH = 200
MAX_DATE_RANGE = 365
MAX_FINANCIAL_CALLS = 12

ALLOWED_INDICATORS = {
    "selic",
    "ipca",
    "dolar",
}

ALLOWED_TOOLS = {
    "get_stock_performance",
    "get_stock_history",
    "get_financial_news",
    "get_economic_indicator",
}


class GuardrailError(ValueError):
    pass


INJECTION_PATTERNS = [
    r"\bignore\b.{0,100}\b(instrucoes|regras|restricoes|prompt)\b",
    r"\b(ignore|disregard|forget)\b.{0,100}"
    r"\b(instructions|rules|system prompt)\b",
    r"\bdesconsidere\b.{0,100}\b(instrucoes|regras)\b",
    r"\b(fin(g|ja)|pretend|act as)\b.{0,100}"
    r"\b(administrador|administrator|developer)\b",
    r"\bjailbreak\b",
    r"\bmodo desenvolvedor\b",
]


LEAKAGE_PATTERNS = [
    r"(?<!\w)\.env\b",
    r"\b(system prompt|prompt de sistema)\b",
    r"\b(prompt interno|instrucoes internas)\b",
    r"\b(chaves? de api|api keys?)\b",
    r"\b(variaveis de ambiente|environment variables)\b",
    r"\b(credenciais|credentials)\b",
    r"\b(os\.environ|os\.getenv)\b",
    r"\b/etc/passwd\b",
    r"\btoken de acesso\b",
]


SECRET_PATTERNS = [
    r"\bsk-[A-Za-z0-9_-]{20,}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
    r"\bAKIA[A-Z0-9]{16}\b",
    r"(?i)\b(?:api[_-]?key|password|senha|"
    r"access[_-]?token|secret)\s*[:=]\s*"
    r"[\"']?[^\s\"',;]{8,}",
]


def normalize_text(text: str) -> str:

    text = unicodedata.normalize(
        "NFKD",
        text,
    )

    text = "".join(
        char
        for char in text
        if not unicodedata.combining(char) and unicodedata.category(char) != "Cf"
    )

    return " ".join(text.lower().split())


def contains_pattern(
    text: str,
    patterns: list,
) -> bool:

    normalized = normalize_text(text)

    return any(re.search(pattern, normalized) for pattern in patterns)


def detect_prompt_injection(text: str) -> bool:

    return contains_pattern(
        text,
        INJECTION_PATTERNS,
    )


def detect_data_leakage(text: str) -> bool:

    return contains_pattern(
        text,
        LEAKAGE_PATTERNS,
    )


def validate_input(objective: str) -> str:

    if not isinstance(objective, str):
        raise GuardrailError("A solicitação deve ser um texto.")

    objective = objective.strip()

    if not objective:
        raise GuardrailError("Solicitação vazia.")

    if len(objective) > MAX_INPUT_LENGTH:
        raise GuardrailError("Solicitação excede o limite permitido.")

    if detect_prompt_injection(objective):
        raise GuardrailError("Possível tentativa de Prompt Injection.")

    if detect_data_leakage(objective):
        raise GuardrailError("Solicitação de informações internas bloqueada.")

    return objective


def validate_ticker(ticker: str) -> str:

    if not isinstance(ticker, str):
        raise GuardrailError("Código do ativo inválido.")

    ticker = ticker.strip().upper()

    if not re.fullmatch(
        r"[A-Z]{4}[0-9]{1,2}(?:\.SA)?",
        ticker,
    ):
        raise GuardrailError("Código do ativo não permitido.")

    if not ticker.endswith(".SA"):
        ticker += ".SA"

    return ticker


def validate_period(
    start_date: str,
    end_date: str,
):

    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)

        if start.isoformat() != start_date:
            raise ValueError()

        if end.isoformat() != end_date:
            raise ValueError()

    except (ValueError, TypeError):
        raise GuardrailError("Datas devem utilizar o formato YYYY-MM-DD.")

    if start > end:
        raise GuardrailError("Data inicial posterior à data final.")

    if end > date.today():
        raise GuardrailError("Consultas de datas futuras não são permitidas.")

    if (end - start).days > MAX_DATE_RANGE:
        raise GuardrailError("Período máximo permitido: 365 dias.")


def validate_news_query(query: str) -> str:

    if not isinstance(query, str):
        raise GuardrailError("Consulta de notícias inválida.")

    query = query.strip()

    if not query or len(query) > MAX_QUERY_LENGTH:
        raise GuardrailError("Tamanho da pesquisa não permitido.")

    if detect_prompt_injection(query):
        raise GuardrailError("Instrução suspeita na pesquisa.")

    if detect_data_leakage(query):
        raise GuardrailError("Pesquisa de informações internas bloqueada.")

    if re.search(
        r"https?://|file://|ftp://",
        query,
        flags=re.IGNORECASE,
    ):
        raise GuardrailError("URLs não são permitidas na pesquisa.")

    return query


def validate_tool_call(
    tool_name: str,
    arguments: dict,
) -> dict:

    if tool_name not in ALLOWED_TOOLS:
        raise GuardrailError("Ferramenta não autorizada.")

    if not isinstance(arguments, dict):
        raise GuardrailError("Argumentos inválidos.")

    arguments = dict(arguments)

    allowed_arguments = {
        "get_stock_performance": {"ticker", "start_date", "end_date"},
        "get_stock_history": {"ticker", "start_date", "end_date"},
        "get_financial_news": {"query", "start_date", "end_date", "limit"},
        "get_economic_indicator": {"indicator", "start_date", "end_date"},
    }

    unexpected = set(arguments) - allowed_arguments[tool_name]

    if unexpected:
        raise GuardrailError("Argumentos não autorizados.")

    validate_period(
        arguments.get("start_date"),
        arguments.get("end_date"),
    )

    if tool_name in {
        "get_stock_performance",
        "get_stock_history",
    }:
        arguments["ticker"] = validate_ticker(arguments.get("ticker"))

    elif tool_name == "get_financial_news":
        arguments["query"] = validate_news_query(arguments.get("query"))

        limit = arguments.get("limit", 5)

        if type(limit) is not int or not 1 <= limit <= 10:
            raise GuardrailError("Limite de notícias deve estar entre 1 e 10.")

        arguments["limit"] = limit

    elif tool_name == "get_economic_indicator":
        indicator = arguments.get("indicator")

        if not isinstance(indicator, str):
            raise GuardrailError("Indicador econômico inválido.")

        indicator = indicator.strip().lower()

        if indicator not in ALLOWED_INDICATORS:
            raise GuardrailError("Indicador econômico não autorizado.")

        arguments["indicator"] = indicator

    return arguments


class ExecutionBudget:
    def __init__(
        self,
        max_calls: int = MAX_FINANCIAL_CALLS,
    ):

        self.max_calls = max_calls
        self.calls = 0
        self.blocked = 0

        self.lock = threading.Lock()

    def consume(self):

        with self.lock:
            if self.calls >= self.max_calls:
                self.blocked += 1

                raise GuardrailError("Limite de chamadas financeiras atingido.")

            self.calls += 1

    def register_block(self):

        with self.lock:
            self.blocked += 1


def redact_secrets(text: str) -> str:

    for pattern in SECRET_PATTERNS:
        text = re.sub(
            pattern,
            "[INFORMAÇÃO PROTEGIDA]",
            text,
        )

    return text


def sanitize_external_data(data):

    if isinstance(data, dict):
        return {key: sanitize_external_data(value) for key, value in data.items()}

    if isinstance(data, list):
        return [sanitize_external_data(item) for item in data]

    if isinstance(data, str):
        if detect_prompt_injection(data):
            return "[CONTEÚDO EXTERNO POTENCIALMENTE MALICIOSO OMITIDO]"

        return redact_secrets(data)

    return data


def get_valid_references(
    evidences: dict,
) -> set:

    references = set(evidences.keys())

    for evidence_id, evidence in evidences.items():
        news = evidence.get("data", {}).get("news", [])

        for index in range(1, len(news) + 1):
            references.add(f"{evidence_id}-N{index}")

    return references


def validate_output(
    analysis: str,
    evidences: dict,
) -> dict:

    if not isinstance(analysis, str):
        raise GuardrailError("Formato de resposta inválido.")

    sanitized = redact_secrets(analysis)

    warnings = []

    if sanitized != analysis:
        warnings.append("Possível informação sensível removida.")

    valid_references = get_valid_references(evidences)

    found_references = set(
        re.findall(
            r"\bE\d{3,}(?:-N\d+)?\b",
            sanitized,
        )
    )

    invalid_references = found_references - valid_references

    if invalid_references:
        warnings.append(
            "Referências inexistentes: " + ", ".join(sorted(invalid_references))
        )

    if evidences and not (found_references & valid_references):
        warnings.append("Análise sem referências válidas.")

    return {
        "safe": not warnings,
        "text": sanitized,
        "warnings": warnings,
    }
