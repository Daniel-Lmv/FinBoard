from pprint import pprint

from src.tools import (
    get_economic_indicator,
    get_financial_news,
    get_stock_history,
    get_stock_performance,
)

print("\n=== HISTÓRICO DE PREÇOS ===")

pprint(
    get_stock_history.invoke(
        {
            "ticker": "PETR4",
            "start_date": "2026-11-03",
            "end_date": "2026-11-13",
        }
    )
)


print("\n=== DESEMPENHO DO ATIVO ===")

pprint(
    get_stock_performance.invoke(
        {
            "ticker": "PETR4",
            "start_date": "2026-11-03",
            "end_date": "2026-11-30",
        }
    )
)


print("\n=== NOTÍCIAS FINANCEIRAS ===")

pprint(
    get_financial_news.invoke(
        {
            "query": "Petrobras",
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
            "limit": 5,
        }
    )
)


print("\n=== INDICADORES ECONÔMICOS ===")

pprint(
    get_economic_indicator.invoke(
        {
            "indicator": "selic",
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
        }
    )
)
