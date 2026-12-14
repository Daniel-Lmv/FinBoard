import json
import os

import pandas as pd
import plotly.express as px
import streamlit as st

from src.guardrails import GuardrailError

ARCHITECTURES = {
    "Workflow fixo": "workflow",
    "Agente único": "single_agent",
    "Multiagente": "multi_agent",
}


EXAMPLE = (
    "Investigue o desempenho das ações PETR4 "
    "entre 3 e 30 de novembro de 2026. "
    "Identifique as principais variações "
    "de preço e possíveis fatores associados "
    "ao comportamento do ativo."
)


def execute_investigation(
    architecture,
    objective,
    num_agents,
):

    if architecture == "workflow":
        from src.workflow import run_workflow

        return run_workflow(objective)

    if architecture == "single_agent":
        from src.single_agent import run_single_agent

        return run_single_agent(objective)

    if architecture == "multi_agent":
        from src.multi_agent import run_multi_agent

        return run_multi_agent(
            objective=objective,
            num_agents=num_agents,
            max_workers=min(num_agents, 2),
        )

    raise ValueError("Arquitetura inválida.")


def get_evidences_by_tool(
    result,
    tool_name,
):

    return [
        evidence
        for evidence in result.get("evidences", {}).values()
        if evidence["tool"] == tool_name
    ]


def format_brl(value):

    return f"R$ {value:,.2f}".replace(",", "@").replace(".", ",").replace("@", ".")


def show_financial_metrics(result):

    evidences = get_evidences_by_tool(
        result,
        "get_stock_performance",
    )

    if not evidences:
        st.info("Não foram coletados dados de desempenho do ativo.")

        return

    for evidence in evidences:
        data = evidence["data"]

        st.subheader(data["ticker"])

        col1, col2, col3, col4 = st.columns(4)

        col1.metric(
            "Preço inicial",
            format_brl(data["initial_price"]),
        )

        col2.metric(
            "Preço final",
            format_brl(data["final_price"]),
            delta=(f"{data['return_percent']:.2f}%"),
        )

        col3.metric(
            "Volatilidade diária",
            f"{data['daily_volatility_percent']:.2f}%",
        )

        col4.metric(
            "Pregões",
            data["trading_days"],
        )

        col1, col2 = st.columns(2)

        best = data["best_day"]
        worst = data["worst_day"]

        col1.metric(
            "Melhor pregão",
            best["date"],
            delta=(f"{best['return_percent']:.2f}%"),
        )

        col2.metric(
            "Pior pregão",
            worst["date"],
            delta=(f"{worst['return_percent']:.2f}%"),
        )


def show_price_history(result):

    evidences = get_evidences_by_tool(
        result,
        "get_stock_history",
    )

    if not evidences:
        st.caption("A arquitetura não coletou o histórico diário de preços.")

        return

    for evidence in evidences:
        data = evidence["data"]

        df = pd.DataFrame(data["history"])

        if df.empty:
            continue

        df["date"] = pd.to_datetime(df["date"])

        df = df.sort_values("date")

        st.subheader("Histórico de preços")

        fig = px.line(
            df,
            x="date",
            y="close",
            markers=True,
            labels={
                "date": "Data",
                "close": "Fechamento (R$)",
            },
        )

        fig.update_traces(
            line_color="#38BDF8",
            line_width=2.5,
        )

        fig.update_layout(
            template="plotly_dark",
            paper_bgcolor="#0B1120",
            plot_bgcolor="#111C2E",
            margin=dict(
                l=10,
                r=10,
                t=20,
                b=10,
            ),
            height=380,
            hovermode="x unified",
        )

        st.plotly_chart(
            fig,
            use_container_width=True,
        )

        if data.get("truncated"):
            st.caption("Histórico limitado aos últimos registros disponíveis.")

        fig_volume = px.bar(
            df,
            x="date",
            y="volume",
            labels={
                "date": "Data",
                "volume": "Volume",
            },
        )

        fig_volume.update_traces(marker_color="#2563EB")

        fig_volume.update_layout(
            template="plotly_dark",
            paper_bgcolor="#0B1120",
            plot_bgcolor="#111C2E",
            height=230,
            margin=dict(
                l=10,
                r=10,
                t=20,
                b=10,
            ),
        )

        st.plotly_chart(
            fig_volume,
            use_container_width=True,
        )


def show_economic_indicators(result):

    evidences = get_evidences_by_tool(
        result,
        "get_economic_indicator",
    )

    if not evidences:
        return

    st.subheader("Contexto econômico")

    cols = st.columns(min(len(evidences), 3))

    for index, evidence in enumerate(evidences):
        data = evidence["data"]

        last = data.get("last_value")

        if not last:
            continue

        value = last["value"]

        unit = data["unit"]

        cols[index % len(cols)].metric(
            data["indicator"],
            f"{value} {unit}",
        )

        cols[index % len(cols)].caption(f"Referência: {last['date']}")


def show_news(result):

    evidences = get_evidences_by_tool(
        result,
        "get_financial_news",
    )

    if not evidences:
        st.info("Nenhuma notícia foi coletada.")

        return

    displayed_urls = set()

    for evidence in evidences:
        for index, news in enumerate(
            evidence["data"]["news"],
            start=1,
        ):
            url = news.get("url", "")

            if url in displayed_urls:
                continue

            if url:
                displayed_urls.add(url)

            with st.container(border=True):
                st.markdown(f"**{news['title']}**")

                st.caption(f"{news['publisher']} | {news['published_at']}")

                st.caption(f"Evidência: {evidence['id']}-N{index}")

                if url.startswith(("https://", "http://")):
                    st.link_button(
                        "Ler notícia",
                        url,
                    )


def show_evidences(result):

    evidences = result.get("evidences", {})

    for evidence_id, evidence in evidences.items():
        label = f"{evidence_id} — {evidence['tool']}"

        with st.expander(label):
            st.write(
                "Fonte:",
                evidence.get("source"),
            )

            st.write(
                "Responsável:",
                evidence.get("agent"),
            )

            st.json(evidence)


def show_execution(result):

    metrics = result.get("metrics", {})

    cols = st.columns(4)

    cols[0].metric(
        "Latência",
        f"{metrics.get('duration', 0):.2f}s",
    )

    cols[1].metric(
        "Tokens",
        f"{metrics.get('total_tokens', 0):,}",
    )

    cols[2].metric(
        "Consultas externas",
        metrics.get("external_queries", 0),
    )

    cols[3].metric(
        "Guardrail blocks",
        metrics.get("guardrail_blocks", 0),
    )

    cost = (metrics.get("input_tokens", 0) * 0.75 + metrics.get("output_tokens", 0) * 4.50) / 1_000_000
    st.metric("Custo estimado (US$)", f"{cost:.4f}")
    st.caption("Estimativa pelas tarifas configuradas no benchmark, sem desconto de cache.")

    st.subheader("Consumo de tokens")

    token_df = pd.DataFrame(
        {
            "Tipo": [
                "Entrada",
                "Saída",
            ],
            "Tokens": [
                metrics.get("input_tokens", 0),
                metrics.get("output_tokens", 0),
            ],
        }
    )

    fig = px.bar(
        token_df,
        x="Tipo",
        y="Tokens",
        color="Tipo",
        text_auto=True,
        color_discrete_sequence=[
            "#38BDF8",
            "#2563EB",
        ],
    )

    fig.update_layout(
        template="plotly_dark",
        showlegend=False,
        height=300,
    )

    st.plotly_chart(
        fig,
        use_container_width=True,
    )

    if result.get("executed_nodes"):
        st.subheader("Nós executados")

        for index, node in enumerate(
            result["executed_nodes"],
            start=1,
        ):
            st.write(f"{index}. {node}")

    if result.get("agents"):
        st.subheader("Atividade dos agentes")

        for agent in result["agents"]:
            with st.expander(agent["agent"]):
                st.write(
                    "Status:",
                    agent["status"],
                )

                st.write(
                    "Duração:",
                    agent["duration"],
                )

                st.write(agent.get("final_analysis", ""))

                if agent.get("error"):
                    st.error("O agente apresentou uma falha de execução.")

                st.json(agent.get("tool_calls", []))

    elif result.get("tool_calls"):
        st.subheader("Ferramentas utilizadas")

        st.json(result["tool_calls"])

    if result.get("blackboard"):
        st.subheader("Blackboard")

        st.code(
            result["blackboard"],
            language="text",
        )

    with st.expander("Métricas completas"):
        st.json(metrics)


def show_analysis(result):

    report = result.get("report", "")

    marker = "## Análise e interpretação"

    if marker in report:
        analysis = report.split(
            marker,
            1,
        )[1]

        st.markdown(
            analysis,
            unsafe_allow_html=False,
        )

    else:
        st.info("A interpretação não está disponível.")


def show_investigation():

    st.title("Investigação financeira")

    st.caption(
        "Investigue eventos financeiros utilizando "
        "diferentes arquiteturas de Inteligência Artificial."
    )

    with st.sidebar:
        st.subheader("Configuração")

        architecture_label = st.selectbox(
            "Arquitetura",
            list(ARCHITECTURES.keys()),
        )

        num_agents = 2

        if architecture_label == "Multiagente":
            num_agents = st.slider(
                "Número de agentes",
                min_value=2,
                max_value=5,
                value=2,
            )

        st.caption(
            "Cada investigação consulta fontes externas e utiliza o GPT-5.4 Mini pela API da OpenAI."
        )

    objective = st.text_area(
        "O que deseja investigar?",
        value=EXAMPLE,
        height=140,
        max_chars=2000,
    )

    live_enabled = os.getenv("ENABLE_LIVE_INFERENCE", "false").lower() == "true"

    if not live_enabled:
        st.info(
            "A aplicação está em modo de demonstração. "
            "Os resultados das investigações anteriores "
            "estão disponíveis na página Comparativo."
        )

    run_button = st.button(
        "Iniciar investigação",
        type="primary",
        use_container_width=True,
        disabled=not live_enabled,
    )

    if run_button:
        st.session_state.pop(
            "investigation_result",
            None,
        )

        try:
            with st.spinner("Coletando e analisando evidências..."):
                result = execute_investigation(
                    architecture=ARCHITECTURES[architecture_label],
                    objective=objective,
                    num_agents=num_agents,
                )

            st.session_state["investigation_result"] = result

        except GuardrailError as error:
            st.warning(str(error))

        except Exception:
            st.error(
                "Não foi possível concluir "
                "a investigação. Verifique "
                "a conexão com o modelo."
            )

    result = st.session_state.get("investigation_result")

    if not result:
        return

    st.divider()

    st.caption(f"Arquitetura executada: {result.get('architecture', '')}")

    if result.get("error"):
        st.error("A investigação apresentou uma falha.")

    if result.get("report_error"):
        st.warning("A consolidação do relatório não foi concluída.")

    if result.get("status") == "partial" or result.get("metrics", {}).get("failed_queries", 0):
        st.warning("Algumas consultas não foram concluídas.")

    if result.get("metrics", {}).get("agents_failed", 0):
        st.warning("Um ou mais agentes apresentaram falhas.")

    show_financial_metrics(result)

    show_price_history(result)

    show_economic_indicators(result)

    st.divider()

    tabs = st.tabs(
        [
            "Análise",
            "Notícias",
            "Evidências",
            "Execução",
        ]
    )

    with tabs[0]:
        show_analysis(result)

    with tabs[1]:
        show_news(result)

    with tabs[2]:
        show_evidences(result)

    with tabs[3]:
        show_execution(result)

    st.divider()

    col1, col2 = st.columns(2)

    col1.download_button(
        "Baixar relatório",
        data=result.get("report", ""),
        file_name="finboard_relatorio.md",
        mime="text/markdown",
        use_container_width=True,
    )

    col2.download_button(
        "Baixar evidências",
        data=json.dumps(
            result.get("evidences", {}),
            ensure_ascii=False,
            indent=2,
        ),
        file_name="finboard_evidencias.json",
        mime="application/json",
        use_container_width=True,
    )

    st.caption(
        "Ferramenta de investigação acadêmica. "
        "Não fornece recomendações de investimento."
    )
