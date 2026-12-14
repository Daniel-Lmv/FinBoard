import streamlit as st
from dotenv import load_dotenv

from frontend.about import show_about
from src.config import MODEL_LABEL, PROVIDER_LABEL
from frontend.comparison import show_comparison
from frontend.investigation import show_investigation
from frontend.agent_room import show_agent_room

load_dotenv()

st.set_page_config(
    page_title="FinBoard",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)


st.markdown(
    """
<style>

.block-container {
    padding-top: 2rem;
    padding-bottom: 2rem;
    max-width: 1500px;
}

[data-testid="stMetric"] {
    background-color: #111C2E;
    border: 1px solid #263348;
    padding: 18px;
    border-radius: 10px;
}

[data-testid="stSidebar"] {
    border-right: 1px solid #263348;
}

.stButton > button {
    border-radius: 8px;
    font-weight: 600;
}

h1, h2, h3 {
    letter-spacing: -0.5px;
}

</style>
""",
    unsafe_allow_html=True,
)


with st.sidebar:
    st.title("FinBoard")

    st.caption("AI FINANCIAL INTELLIGENCE")

    st.divider()

    page = st.radio(
        "Navegação",
        [
            "Investigação",
            "Sala dos agentes",
            "Comparativo",
            "Sobre",
        ],
    )

    st.divider()

    st.caption("MODELO DE LINGUAGEM")

    st.markdown(f"**{MODEL_LABEL}**")

    st.caption(PROVIDER_LABEL)

    st.divider()

    st.caption("Projeto acadêmico de Inteligência Artificial Agêntica.")


if page == "Investigação":
    show_investigation()

elif page == "Sala dos agentes":
    show_agent_room()

elif page == "Comparativo":
    show_comparison()

elif page == "Sobre":
    show_about()
