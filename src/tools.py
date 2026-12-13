import re
from datetime import datetime, timedelta
from urllib.parse import urlencode

import feedparser
import requests
import yfinance as yf
from langchain_core.tools import tool

ECONOMIC_INDICATORS = {
    "selic": {
        "code": 432,
        "name": "Meta da taxa Selic",
        "unit": "% ao ano",
    },
    "ipca": {
        "code": 433,
        "name": "IPCA",
        "unit": "% ao mês",
    },
    "dolar": {
        "code": 1,
        "name": "Dólar americano - taxa de venda",
        "unit": "BRL/USD",
    },
}


def normalize_ticker(ticker: str) -> str:
    ticker = ticker.strip().upper()

    if not ticker.endswith(".SA"):
        ticker += ".SA"

    if not re.fullmatch(r"[A-Z]{4}\d{1,2}\.SA", ticker):
        raise ValueError("Código de ação inválido.")

    return ticker


def validate_dates(
    start_date: str,
    end_date: str,
    max_days: int = 365,
) -> tuple[datetime, datetime]:

    start = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")

    if start > end:
        raise ValueError("A data inicial deve ser anterior ou igual à final.")

    if end.date() > datetime.now().date():
        raise ValueError("A data final não pode estar no futuro.")

    if (end - start).days > max_days:
        raise ValueError(f"O intervalo máximo é de {max_days} dias.")

    return start, end


def fetch_stock_history(
    ticker: str,
    start_date: str,
    end_date: str,
):
    ticker = normalize_ticker(ticker)

    start, end = validate_dates(
        start_date,
        end_date,
    )

    # O yfinance considera a data final exclusiva.
    end += timedelta(days=1)

    stock = yf.Ticker(ticker)

    history = stock.history(
        start=start.strftime("%Y-%m-%d"),
        end=end.strftime("%Y-%m-%d"),
        interval="1d",
        auto_adjust=True,
        timeout=15,
        raise_errors=True,
    )

    history = history.dropna(subset=["Close"])

    if history.empty:
        raise ValueError(f"Nenhum dado encontrado para {ticker}.")

    return ticker, history


@tool
def get_stock_history(
    ticker: str,
    start_date: str,
    end_date: str,
) -> dict:
    """
    Consulta o histórico diário de preços ajustados
    e volumes de uma ação brasileira.

    Args:
        ticker: Código da ação, como PETR4 ou VALE3.
        start_date: Data inicial no formato YYYY-MM-DD.
        end_date: Data final no formato YYYY-MM-DD.
    """

    try:
        ticker, history = fetch_stock_history(
            ticker,
            start_date,
            end_date,
        )

        records = []

        for date, row in history.iterrows():
            records.append(
                {
                    "date": date.strftime("%Y-%m-%d"),
                    "open": round(float(row["Open"]), 2),
                    "high": round(float(row["High"]), 2),
                    "low": round(float(row["Low"]), 2),
                    "close": round(float(row["Close"]), 2),
                    "volume": int(row["Volume"]),
                }
            )

        return {
            "success": True,
            "source": "Yahoo Finance",
            "ticker": ticker,
            "currency": "BRL",
            "adjusted_prices": True,
            "total_records": len(records),
            "truncated": len(records) > 30,
            "history": records[-30:],
        }

    except Exception as error:
        return {
            "success": False,
            "error": str(error),
        }


@tool
def get_stock_performance(
    ticker: str,
    start_date: str,
    end_date: str,
) -> dict:
    """
    Calcula o desempenho de uma ação brasileira,
    incluindo retorno percentual, volatilidade,
    volume médio e maiores variações diárias.

    Args:
        ticker: Código da ação, como PETR4 ou VALE3.
        start_date: Data inicial no formato YYYY-MM-DD.
        end_date: Data final no formato YYYY-MM-DD.
    """

    try:
        ticker, history = fetch_stock_history(
            ticker,
            start_date,
            end_date,
        )

        if len(history) < 2:
            raise ValueError("São necessários pelo menos dois pregões.")

        close = history["Close"]

        initial_price = float(close.iloc[0])
        final_price = float(close.iloc[-1])

        total_return = (final_price / initial_price - 1) * 100

        daily_returns = close.pct_change().dropna() * 100

        volatility = float(daily_returns.std()) if len(daily_returns) > 1 else None

        best_day = daily_returns.idxmax()
        worst_day = daily_returns.idxmin()

        return {
            "success": True,
            "source": "Yahoo Finance",
            "ticker": ticker,
            "start_date": close.index[0].strftime("%Y-%m-%d"),
            "end_date": close.index[-1].strftime("%Y-%m-%d"),
            "trading_days": len(history),
            "adjusted_prices": True,
            "initial_price": round(initial_price, 2),
            "final_price": round(final_price, 2),
            "return_percent": round(total_return, 2),
            "highest_price": round(float(history["High"].max()), 2),
            "lowest_price": round(float(history["Low"].min()), 2),
            "average_volume": round(float(history["Volume"].mean())),
            "daily_volatility_percent": (
                round(volatility, 2) if volatility is not None else None
            ),
            "best_day": {
                "date": best_day.strftime("%Y-%m-%d"),
                "return_percent": round(float(daily_returns.max()), 2),
            },
            "worst_day": {
                "date": worst_day.strftime("%Y-%m-%d"),
                "return_percent": round(float(daily_returns.min()), 2),
            },
        }

    except Exception as error:
        return {
            "success": False,
            "error": str(error),
        }


@tool
def get_financial_news(
    query: str,
    start_date: str,
    end_date: str,
    limit: int = 5,
) -> dict:
    """
    Busca notícias relacionadas a empresas,
    ativos ou eventos financeiros.

    Args:
        query: Termos da pesquisa, como Petrobras balanço.
        start_date: Data inicial no formato YYYY-MM-DD.
        end_date: Data final no formato YYYY-MM-DD.
        limit: Quantidade máxima de notícias, entre 1 e 10.
    """

    try:
        start, end = validate_dates(
            start_date,
            end_date,
        )

        if not query.strip() or len(query) > 200:
            raise ValueError("Pesquisa inválida.")

        limit = max(1, min(limit, 10))

        before = (end + timedelta(days=1)).strftime("%Y-%m-%d")

        search = f"{query} after:{start_date} before:{before}"

        params = urlencode(
            {
                "q": search,
                "hl": "pt-BR",
                "gl": "BR",
                "ceid": "BR:pt-419",
            }
        )

        url = "https://news.google.com/rss/search?" + params

        response = requests.get(
            url,
            timeout=15,
        )

        response.raise_for_status()

        feed = feedparser.parse(response.content)

        if feed.bozo and not feed.entries:
            raise ValueError("Feed de notícias inválido.")

        news = []

        for entry in feed.entries:
            published = entry.get("published_parsed")

            if not published:
                continue

            published_date = datetime(*published[:6]).date()

            if not start.date() <= published_date <= end.date():
                continue

            news.append(
                {
                    "title": entry.get("title", ""),
                    "publisher": entry.get("source", {}).get("title", "Desconhecido"),
                    "published_at": entry.get("published", ""),
                    "url": entry.get("link", ""),
                }
            )

            if len(news) >= limit:
                break

        return {
            "success": True,
            "source": "Google News RSS",
            "query": query,
            "total_results": len(news),
            "news": news,
        }

    except Exception as error:
        return {
            "success": False,
            "error": str(error),
        }


@tool
def get_economic_indicator(
    indicator: str,
    start_date: str,
    end_date: str,
) -> dict:
    """
    Consulta indicadores econômicos brasileiros
    disponibilizados pelo Banco Central.

    Args:
        indicator: Indicador desejado: selic, ipca ou dolar.
        start_date: Data inicial no formato YYYY-MM-DD.
        end_date: Data final no formato YYYY-MM-DD.
    """

    try:
        indicator = indicator.strip().lower()

        if indicator not in ECONOMIC_INDICATORS:
            raise ValueError("Indicador inválido. Utilize selic, ipca ou dolar.")

        start, end = validate_dates(
            start_date,
            end_date,
        )

        info = ECONOMIC_INDICATORS[indicator]

        url = f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{info['code']}/dados"

        params = {
            "formato": "json",
            "dataInicial": start.strftime("%d/%m/%Y"),
            "dataFinal": end.strftime("%d/%m/%Y"),
        }

        response = requests.get(
            url,
            params=params,
            timeout=15,
        )

        response.raise_for_status()

        data = response.json()

        records = []

        for item in data:
            records.append(
                {
                    "date": datetime.strptime(item["data"], "%d/%m/%Y").strftime(
                        "%Y-%m-%d"
                    ),
                    "value": float(item["valor"]),
                }
            )

        records.sort(key=lambda item: item["date"])

        return {
            "success": True,
            "source": "Banco Central do Brasil",
            "indicator": info["name"],
            "unit": info["unit"],
            "series_code": info["code"],
            "url": response.url,
            "total_records": len(records),
            "first_value": records[0] if records else None,
            "last_value": records[-1] if records else None,
            "truncated": len(records) > 30,
            "history": records[-30:],
        }

    except Exception as error:
        return {
            "success": False,
            "error": str(error),
        }


TOOLS = [
    get_stock_history,
    get_stock_performance,
    get_financial_news,
    get_economic_indicator,
]
