from src.config import MODEL_LABEL, PROVIDER_LABEL
import streamlit as st


def show_about():

    st.title("Sobre o FinBoard")

    st.markdown("""
    O **FinBoard** é um sistema de investigação
    financeira baseado em Inteligência Artificial.

    Seu objetivo é coletar, organizar e interpretar
    evidências financeiras para auxiliar na
    compreensão de eventos associados ao
    comportamento de ativos brasileiros.

    O projeto compara três arquiteturas utilizando
    o mesmo modelo de linguagem e as mesmas
    ferramentas financeiras.
    """)

    st.subheader("Arquiteturas")

    with st.container(border=True):
        st.markdown("""
        ### Workflow fixo

        Arquitetura implementada com StateGraph
        do LangGraph.

        A sequência de coleta é determinada
        previamente pelo código.
        """)

        st.graphviz_chart("""
        digraph {
            bgcolor="#111C2E"
            node [
                shape=box
                style=rounded
                color="#38BDF8"
                fontcolor="white"
            ]
            edge [color="#94A3B8"]

            Entrada -> Extracao
            Extracao -> Desempenho
            Desempenho -> Historico
            Historico -> Noticias
            Noticias -> Economia
            Economia -> Relatorio
        }
        """)

    with st.container(border=True):
        st.markdown("""
        ### Agente único

        Um agente autônomo decide quais ferramentas
        utilizar e quando finalizar a investigação.
        """)

        st.graphviz_chart("""
        digraph {
            bgcolor="#111C2E"
            node [
                shape=box
                style=rounded
                color="#38BDF8"
                fontcolor="white"
            ]
            edge [color="#94A3B8"]

            Entrada -> Agente
            Agente -> Ferramentas
            Ferramentas -> Agente
            Agente -> Relatorio
        }
        """)

    with st.container(border=True):
        st.markdown("""
        ### Multiagente com Blackboard

        Agentes autônomos com as mesmas ferramentas
        compartilham evidências, reservam atividades
        e publicam análises em um ambiente comum.

        Não existe um supervisor determinando
        previamente as responsabilidades.
        """)

        st.graphviz_chart("""
        digraph {
            bgcolor="#111C2E"
            node [
                shape=box
                style=rounded
                color="#38BDF8"
                fontcolor="white"
            ]
            edge [color="#94A3B8"]

            Entrada -> Agente1
            Entrada -> Agente2

            Agente1 -> Blackboard [dir=both]
            Agente2 -> Blackboard [dir=both]

            Blackboard -> Relatorio
        }
        """)

    with st.container(border=True):
        st.markdown("""
        ### Multiagente emergente e a Sala dos agentes

        Os coletores publicam cada evidência no blackboard assim que
        ela chega. Três agentes idênticos, sem papéis e sem
        ferramentas financeiras, são acionados pelo que aparece de
        novo: reservam evidências para examinar, propõem, apoiam e
        contestam hipóteses, relacionam evidências e pedem novas
        consultas. Como no notebook 21 (coordenação emergente), a
        simetria é quebrada pelo ambiente: quem reserva uma evidência
        primeiro fica com ela, e a especialização de cada agente, se
        aparecer, é medida no fim. Pedidos apoiados por outro agente
        passam na frente da fila. As hipóteses que o grupo sustenta
        viram a conclusão.

        A página **Sala dos agentes** reproduz esse trabalho em
        animação: coletores à esquerda, blackboard no centro e agentes
        em volta. Cada evento é um quadro: a ligação de quem agiu
        acende e um pacote (◆) vai até o blackboard. A cor e o texto
        de cada agente indicam a última ação, e o tamanho indica
        quantas hipóteses dele estão sustentadas naquele momento. Ao
        lado ficam as últimas ações e o placar das hipóteses; abaixo,
        o detalhe de qualquer momento, o relatório e as métricas.

        A demonstração toca uma execução real gravada, sem usar a API.
        """)

    st.subheader("Fontes de dados")

    st.markdown("""
    - Yahoo Finance: preços e histórico de ações.
    - Google News RSS: notícias financeiras.
    - Banco Central do Brasil: indicadores econômicos.
    """)

    st.subheader("Tecnologias")

    cols = st.columns(4)

    cols[0].markdown("**Python**")

    cols[1].markdown("**LangGraph**")

    cols[2].markdown(f"**{PROVIDER_LABEL}**")

    cols[3].markdown("**Streamlit**")

    st.caption(f"Modelo de linguagem: {MODEL_LABEL}, via {PROVIDER_LABEL}.")

    st.subheader("Segurança")

    st.markdown("""
    O sistema possui mecanismos determinísticos
    para validação de entradas, parâmetros das
    ferramentas, orçamento de execução e
    referências das evidências.

    Esses mecanismos reduzem determinados riscos,
    mas não garantem proteção contra todos os
    ataques ou erros de interpretação.
    """)

    st.warning(
        "Projeto acadêmico de investigação financeira. "
        "Não constitui recomendação de investimento."
    )
