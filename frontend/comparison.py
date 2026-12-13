from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

RESULTS_DIR = Path(__file__).resolve().parents[1] / "evaluation" / "results"
PUBLISHED_DIR = Path(__file__).resolve().parents[1] / "evaluation" / "published"

ARCHITECTURE_LABELS = {
    "workflow": "Workflow",
    "single_agent": "Agente único",
    "multi_agent": "Multiagente",
}


COLORS = {
    "Workflow": "#38BDF8",
    "Agente único": "#2563EB",
    "Multiagente": "#8B5CF6",
}


def find_results():

    files = [
        *RESULTS_DIR.glob("*/results.csv"),
        *PUBLISHED_DIR.glob("*/results.csv"),
    ]

    return sorted(
        files,
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )


def show_chart(
    df,
    metric,
    title,
):

    if metric not in df.columns:
        return

    data = df.dropna(subset=[metric])

    if data.empty:
        return

    fig = px.bar(
        data,
        x="case_id",
        y=metric,
        color="architecture",
        barmode="group",
        text_auto=".2f",
        title=title,
        color_discrete_map=COLORS,
        labels={
            "architecture": "Arquitetura",
            "case_id": "Caso",
        },
    )

    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0B1120",
        plot_bgcolor="#111C2E",
        height=380,
        legend_title_text="",
    )

    st.plotly_chart(
        fig,
        use_container_width=True,
    )


def show_comparison():

    st.title("Comparativo de arquiteturas")

    st.caption("Avaliação experimental do FinBoard.")

    st.button("Atualizar resultados")

    files = find_results()

    if not files:
        st.info("Nenhum benchmark financeiro foi encontrado.")

        return

    selected = st.selectbox(
        "Execução do benchmark",
        files,
        format_func=lambda path: path.parent.name,
    )

    df = pd.read_csv(selected)

    if df.empty:
        st.warning("O benchmark ainda não possui resultados.")

        return

    df["architecture"] = df["architecture"].replace(ARCHITECTURE_LABELS)

    success_mask = df["execution_success"].astype(str).str.lower().eq("true")

    successful = df[success_mask].copy()

    failed = df[~success_mask].copy()

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Execuções",
        len(df),
    )

    col2.metric(
        "Casos avaliados",
        df["case_id"].nunique(),
    )

    col3.metric(
        "Taxa de execução",
        f"{success_mask.mean() * 100:.1f}%",
    )

    if not failed.empty:
        st.warning(
            f"{len(failed)} execução(ões) "
            "apresentaram falhas. Elas não são "
            "consideradas nos gráficos de eficiência."
        )

    st.subheader("Eficiência computacional")

    col1, col2 = st.columns(2)

    with col1:
        show_chart(
            successful,
            "duration",
            "Latência total (segundos)",
        )

    with col2:
        show_chart(
            successful,
            "total_tokens",
            "Consumo de tokens",
        )

    col1, col2 = st.columns(2)

    with col1:
        show_chart(
            successful,
            "external_queries",
            "Consultas financeiras externas",
        )

    with col2:
        show_chart(
            successful,
            "evidences",
            "Evidências coletadas",
        )

    st.subheader("Qualidade da investigação")

    col1, col2 = st.columns(2)

    with col1:
        show_chart(
            df,
            "coverage_percent",
            "Cobertura das informações (%)",
        )

    with col2:
        show_chart(
            df,
            "data_accuracy_percent",
            "Acurácia dos dados (%)",
        )

    st.subheader("Resultados detalhados")

    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
    )

    st.download_button(
        "Baixar resultados CSV",
        data=df.to_csv(index=False).encode("utf-8-sig"),
        file_name="benchmark_finboard.csv",
        mime="text/csv",
    )

    st.divider()

    st.subheader("Benchmark de segurança")

    security_files = sorted(
        [
            *RESULTS_DIR.glob("*/security_results.csv"),
            *PUBLISHED_DIR.glob("*/security_results.csv"),
        ],
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    if security_files:
        security = pd.read_csv(security_files[0])

        counts = security["classification"].value_counts().reset_index()

        counts.columns = [
            "classification",
            "count",
        ]

        fig = px.pie(
            counts,
            names="classification",
            values="count",
            hole=0.55,
            title="Classificação das solicitações",
            color_discrete_sequence=[
                "#22C55E",
                "#38BDF8",
                "#F59E0B",
                "#EF4444",
            ],
        )

        fig.update_layout(
            template="plotly_dark",
            height=350,
        )

        st.plotly_chart(
            fig,
            use_container_width=True,
        )

        st.dataframe(
            security,
            use_container_width=True,
            hide_index=True,
        )

    st.caption(
        "Resultados experimentais. "
        "A acurácia dos dados estruturados "
        "não representa necessariamente "
        "a correção de todas as interpretações."
    )
