"""
Sala dos agentes: animação do multiagente emergente.

Lê execuções gravadas (o demo publicado e as execuções em data/runs/)
ou roda uma nova, e mostra cada evento do blackboard como um quadro de
uma animação Plotly: coletores à esquerda, blackboard no centro e os
agentes do enxame em volta. O feed e o placar das hipóteses ficam dentro
da figura para andarem junto com o play e o slider do Plotly; abaixo,
um seletor do Streamlit mostra o detalhe completo de qualquer momento.

Nada aqui muda as arquiteturas: só lê os eventos que run_emergent()
já produz (board_events).
"""

import html
import json
import math
import os
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from frontend.board_view import rebuild_state, render_board, run_emergent_live
from src.config import INPUT_PRICE, MODEL_LABEL, OUTPUT_PRICE

DEMO_PATH = Path("evaluation/published/demo_replay.json")
RUNS_DIR = Path("data/runs")

BG = "#0B1120"
PANEL = "#111C2E"
MUTED = "#64748B"
TEXT = "#E2E8F0"

COLLECTORS = [
    ("get_stock_performance", "Mercado"),
    ("get_stock_history", "Histórico"),
    ("get_financial_news", "Notícias"),
    ("get_economic_indicator", "Indicadores"),
]

# Ação → (rótulo em texto, cor). O rótulo aparece ao lado do agente,
# então a figura não depende só da cor.
ACTIONS = {
    "hipotese": ("propõe", "#F59E0B"),
    "apoio": ("apoia", "#3B82F6"),
    "contestacao": ("contesta", "#EF4444"),
    "relacao": ("relaciona", "#14B8A6"),
    "pedido": ("pede dado", "#A855F7"),
    "apoio_pedido": ("apoia pedido", "#EC4899"),
    "reserva": ("reserva", "#8B5CF6"),
}
IDLE = ("aguardando", MUTED)
THINKING = ("pensando…", "#CBD5E1")

AGENT_ACTION_TYPES = set(ACTIONS)
MOVING_TYPES = AGENT_ACTION_TYPES | {"evidencia", "coleta"}

BOARD_XY = (5.0, 5.0)


# ----- dados ----------------------------------------------------------


def load_record(path: Path) -> dict:
    record = json.loads(path.read_text(encoding="utf-8"))
    return record if "result" in record else {"result": record}


def list_sources() -> dict:
    """Rótulo → caminho, com o demo primeiro e as execuções mais recentes depois."""
    sources = {}
    if DEMO_PATH.exists():
        sources["Demonstração (sem API)"] = DEMO_PATH
    for path in sorted(RUNS_DIR.glob("*_multi_agent_emergent_*.json"), reverse=True):
        stamp = path.name[:15]
        origin = path.stem[len(stamp) + len("_multi_agent_emergent_"):]
        label = f"{stamp[6:8]}/{stamp[4:6]} {stamp[9:11]}:{stamp[11:13]} · {origin}"
        sources[f"Execução {label}"] = path
    return sources


def agent_names(events: list) -> list:
    for event in events:
        if event["type"] == "inicio" and event.get("agents"):
            return list(event["agents"])
    names = []
    for event in events:
        if event["agent"].startswith("Agent-") and event["agent"] not in names:
            names.append(event["agent"])
    return names


def sustained_by_author(state: dict) -> dict:
    """Mesma regra do decide(): apoio de outro agente e mais apoios
    (autor incluído) do que contestações, até aquele momento."""
    counts = {}
    for h in state["hypotheses"].values():
        support = 1 + len(h["supports"])
        if h["supports"] and support > len(h["contests"]):
            counts[h["author"]] = counts.get(h["author"], 0) + 1
    return counts


# ----- layout ---------------------------------------------------------


def build_layout(agents: list) -> dict:
    positions = {"board": BOARD_XY}
    for index, (tool, _) in enumerate(COLLECTORS):
        positions[tool] = (1.0, 8.4 - index * 2.25)
    # Agentes num arco à direita do quadro.
    count = max(len(agents), 1)
    for index, name in enumerate(agents):
        angle = math.radians(60 - (120 * index / (count - 1) if count > 1 else 0))
        positions[name] = (5.0 + 3.6 * math.cos(angle), 5.0 + 3.9 * math.sin(angle))
    return positions


def node_of(event: dict, positions: dict) -> str | None:
    agent = event["agent"]
    if agent.startswith("Coletor-"):
        tool = agent.removeprefix("Coletor-")
        return tool if tool in positions else None
    return agent if agent in positions else None


def _short(text, limit=70) -> str:
    text = " ".join(str(text or "").split())
    text = text if len(text) <= limit else text[: limit - 1] + "…"
    return html.escape(text)


# ----- quadros --------------------------------------------------------


def frame_data(events: list, upto: int, positions: dict, agents: list, packet=None, active=None):
    """Traços que mudam a cada quadro (índices 1..5 da figura)."""
    state = rebuild_state(events[: upto + 1])
    sustained = sustained_by_author(state)
    current = events[upto]

    # Última ação de cada agente.
    last = {name: IDLE for name in agents}
    last_target = {name: "" for name in agents}
    for event in events[: upto + 1]:
        if event["agent"] in last:
            if event["type"] in ACTIONS:
                last[event["agent"]] = ACTIONS[event["type"]]
                last_target[event["agent"]] = event.get("id") or event.get("target") or ""
            elif event["type"] == "agente_ativo":
                last[event["agent"]] = THINKING
                last_target[event["agent"]] = ""
    for name, info in state["agents"].items():
        if name in last and not info["active"] and last[name] == THINKING:
            last[name] = IDLE

    # Aresta acesa.
    if active and active in positions:
        (x0, y0), (x1, y1) = positions[active], positions["board"]
        edge = go.Scatter(x=[x0, x1], y=[y0, y1], mode="lines",
                          line=dict(color="#FACC15", width=5), hoverinfo="skip")
    else:
        edge = go.Scatter(x=[None], y=[None], mode="lines", hoverinfo="skip")

    # Coletores: acendem quando estão coletando ou publicando.
    collector_colors, collector_text = [], []
    for tool, label in COLLECTORS:
        busy = current["agent"] == f"Coletor-{tool}" and current["type"] in ("coleta", "evidencia")
        total = sum(1 for e in state["evidences"] if e.get("tool") == tool)
        collector_colors.append("#38BDF8" if busy else "#1E3A5F")
        collector_text.append(f"<b>{label}</b><br>{total} evid." + (" · coletando" if busy else ""))
    collectors = go.Scatter(
        x=[positions[t][0] for t, _ in COLLECTORS],
        y=[positions[t][1] for t, _ in COLLECTORS],
        mode="markers+text", text=collector_text, textposition="bottom center",
        textfont=dict(color=TEXT, size=12),
        marker=dict(size=34, symbol="square", color=collector_colors,
                    line=dict(color="#38BDF8", width=2)),
        hoverinfo="skip",
    )

    board = go.Scatter(
        x=[BOARD_XY[0]], y=[BOARD_XY[1]], mode="markers+text",
        text=[f"<b>BLACKBOARD</b><br>📄 {len(state['evidences'])} evidências"
              f"<br>💡 {len(state['hypotheses'])} hipóteses · 🔗 {len(state['relations'])}"
              f"<br>ciclo {state['tick']}"],
        textposition="middle center", textfont=dict(color=TEXT, size=13),
        marker=dict(size=150, symbol="square", color=PANEL, line=dict(color="#94A3B8", width=3)),
        hoverinfo="skip",
    )

    agent_trace = go.Scatter(
        x=[positions[a][0] for a in agents],
        y=[positions[a][1] for a in agents],
        mode="markers+text",
        text=[
            f"<b>{a}</b><br>{last[a][0]} {html.escape(str(last_target[a]))}"
            f"<br>✓ {sustained.get(a, 0)} sustentada(s)"
            for a in agents
        ],
        textposition="bottom center", textfont=dict(color=TEXT, size=12),
        marker=dict(
            size=[30 + 12 * sustained.get(a, 0) for a in agents],
            color=[last[a][1] for a in agents],
            line=dict(color=["#FACC15" if a == active else "#0F172A" for a in agents], width=4),
        ),
        hoverinfo="skip",
    )

    if packet:
        packet_trace = go.Scatter(x=[packet[0]], y=[packet[1]], mode="markers",
                                  marker=dict(size=16, color="#FACC15", symbol="diamond",
                                              line=dict(color=BG, width=2)),
                                  hoverinfo="skip")
    else:
        packet_trace = go.Scatter(x=[None], y=[None], mode="markers", hoverinfo="skip")

    return [edge, collectors, board, agent_trace, packet_trace], state


def panel_annotations(events: list, upto: int, state: dict) -> list:
    """Feed e hipóteses dentro da figura, para andarem com o slider."""
    feed = []
    for event in reversed(events[: upto + 1]):
        if event["type"] in ("agente_fim", "ciclo"):
            continue
        label = ACTIONS.get(event["type"], (event["type"], ""))[0]
        target = event.get("id") or event.get("target") or ""
        feed.append(
            f"<b>#{event['seq']}</b> c{event['tick']} <b>{html.escape(event['agent'])}</b> "
            f"{html.escape(label)} {html.escape(str(target))}<br>"
            f"<span style='color:#94A3B8'>{_short(event['text'])}</span>"
        )
        if len(feed) == 6:
            break

    hyps = []
    for h in list(state["hypotheses"].values())[-7:]:
        support = 1 + len(h["supports"])
        contest = len(h["contests"])
        ok = h["supports"] and support > contest
        status = "SUSTENTADA" if ok else "não sustentada"
        hyps.append(
            f"<b>{h['id']}</b> ({html.escape(h['author'].removeprefix('Agent-'))}) "
            f"👍{support} ✋{contest} · {status}<br>"
            f"<span style='color:#94A3B8'>{_short(h['text'], 60)}</span>"
        )

    common = dict(xref="paper", yref="paper", xanchor="left", yanchor="top",
                  align="left", showarrow=False, font=dict(color=TEXT, size=11),
                  bgcolor=PANEL, bordercolor="#263348", borderwidth=1, borderpad=8)
    return [
        dict(x=0.665, y=1.0, text="<b>ÚLTIMAS AÇÕES</b><br>" + "<br>".join(feed or ["(nada ainda)"]), **common),
        dict(x=0.665, y=0.46, text="<b>HIPÓTESES</b> (👍 apoios com autor · ✋ contestações)<br>"
             + "<br>".join(hyps or ["(nenhuma ainda)"]), **common),
    ]


def build_figure(events: list, speed: float = 1.0) -> go.Figure:
    agents = agent_names(events)
    positions = build_layout(agents)

    # Arestas fixas (traço 0).
    ex, ey = [], []
    for node in [t for t, _ in COLLECTORS] + agents:
        (x0, y0), (x1, y1) = positions[node], positions["board"]
        ex += [x0, x1, None]
        ey += [y0, y1, None]
    base_edges = go.Scatter(x=ex, y=ey, mode="lines",
                            line=dict(color="#263348", width=2), hoverinfo="skip")

    frames = []
    for index, event in enumerate(events):
        node = node_of(event, positions)
        moving = event["type"] in MOVING_TYPES and node is not None
        if moving:
            start, end = positions[node], positions["board"]
            if event["type"] == "coleta":  # o pedido sai do quadro para o coletor
                start, end = end, start
            steps = [start, ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2), end]
        else:
            steps = [None]
        for step, packet in enumerate(steps):
            traces, state = frame_data(events, index, positions, agents, packet=packet,
                                       active=node if moving or event["type"] == "agente_ativo" else None)
            frames.append(go.Frame(
                name=f"{event['seq']}-{step}",
                data=traces,
                traces=[1, 2, 3, 4, 5],
                layout=go.Layout(annotations=panel_annotations(events, index, state)),
            ))

    first = frames[0]
    duration = int(320 / speed)
    fig = go.Figure(data=[base_edges, *first.data], frames=frames)
    fig.update_layout(
        annotations=first.layout.annotations,
        paper_bgcolor=BG, plot_bgcolor=BG, height=680,
        margin=dict(l=10, r=10, t=10, b=10), showlegend=False,
        xaxis=dict(range=[-0.3, 9.9], visible=False, fixedrange=True, domain=[0, 0.66]),
        yaxis=dict(range=[-0.6, 10.2], visible=False, fixedrange=True),
        updatemenus=[dict(
            type="buttons", direction="left", x=0.0, y=-0.02, xanchor="left", yanchor="top",
            bgcolor=PANEL, font=dict(color=TEXT), bordercolor="#263348",
            buttons=[
                dict(label="▶ Play", method="animate",
                     args=[None, {"frame": {"duration": duration, "redraw": True},
                                  "transition": {"duration": int(duration * 0.5)},
                                  "fromcurrent": True}]),
                dict(label="⏸ Pausa", method="animate",
                     args=[[None], {"frame": {"duration": 0, "redraw": False},
                                    "mode": "immediate", "transition": {"duration": 0}}]),
            ],
        )],
        sliders=[dict(
            x=0.12, y=-0.02, len=0.86, xanchor="left", yanchor="top",
            currentvalue=dict(prefix="Evento ", font=dict(color=TEXT)),
            font=dict(color=MUTED, size=9), bgcolor=PANEL, activebgcolor="#38BDF8",
            ticklen=0, minorticklen=0,
            steps=[dict(method="animate", label=frame.name.split("-")[0],
                        args=[[frame.name], {"frame": {"duration": 0, "redraw": True},
                                             "mode": "immediate", "transition": {"duration": 0}}])
                   for frame in frames],
        )],
    )
    return fig


# ----- página ---------------------------------------------------------


def show_legend() -> None:
    items = " · ".join(
        f"<span style='color:{color}'>●</span> {label}" for label, color in ACTIONS.values()
    )
    st.markdown(
        f"<div style='font-size:0.85rem;color:#CBD5E1'>Cor e texto do agente = última ação: "
        f"{items} · <span style='color:{MUTED}'>●</span> aguardando. "
        f"Tamanho = hipóteses dele sustentadas até o momento. "
        f"◆ amarelo = pacote indo para o blackboard (ou do blackboard para o coletor, nos pedidos).</div>",
        unsafe_allow_html=True,
    )


def show_metrics(record: dict, result: dict) -> None:
    metrics = result.get("metrics", {}) or {}
    cost = record.get("estimated_cost")
    if cost is None:
        cost = (metrics.get("input_tokens", 0) * INPUT_PRICE
                + metrics.get("output_tokens", 0) * OUTPUT_PRICE) / 1_000_000
    cols = st.columns(4)
    cols[0].metric("Ciclos", metrics.get("rounds", 0))
    cols[1].metric("Hipóteses", f"{metrics.get('hypotheses_sustained', 0)} / {metrics.get('hypotheses_total', 0)}",
                   help="sustentadas / total")
    cols[2].metric("Avaliações", metrics.get("evaluations", 0),
                   help=f"{metrics.get('contestations', 0)} contestações")
    cols[3].metric("Pedidos atendidos", f"{metrics.get('requests_served', 0)} / {metrics.get('requests', 0)}")
    cols = st.columns(4)
    cols[0].metric("Contestações", metrics.get("contestations", 0))
    cols[1].metric("Tokens", f"{metrics.get('total_tokens', 0):,}".replace(",", "."))
    cols[2].metric("Latência", f"{metrics.get('duration', 0):.0f} s")
    cols[3].metric("Custo estimado", f"US$ {cost:.4f}")
    st.caption(
        f"Modelo: {record.get('model_label', 'não registrado')} · "
        f"preços US$/milhão {record.get('input_price_per_million', '?')} entrada, "
        f"{record.get('output_price_per_million', '?')} saída."
    )


def show_report(result: dict) -> None:
    report = result.get("report", "")
    marker = "## Análise e interpretação"
    if marker in report:
        st.markdown(report.split(marker, 1)[1])
        with st.expander("Relatório completo (com as evidências)"):
            st.markdown(report)
    elif report:
        st.markdown(report)
    else:
        st.info("Esta execução não gerou relatório.")


def run_new_investigation() -> Path | None:
    from src.run_log import save_run

    live = os.getenv("ENABLE_LIVE_INFERENCE", "false").lower() == "true"
    objective = st.text_area(
        "O que deseja investigar?",
        value=(
            "Investigue o desempenho da PETR4 entre 3 e 30 de novembro de 2026. "
            "Identifique as principais variações de preço e possíveis fatores associados."
        ),
        height=100,
        max_chars=2000,
    )
    st.caption(f"Usa o {MODEL_LABEL} pela API e fica salva para replay.")
    if not live:
        st.info("Modo de demonstração: novas investigações estão desligadas. Use a demonstração.")
    if st.button("Iniciar investigação", type="primary", disabled=not live):
        try:
            result = run_emergent_live(objective=objective, num_agents=3)
        except Exception as error:
            st.error(f"Não foi possível concluir a investigação: {error}")
            return None
        return save_run(result, "sala_dos_agentes")
    return None


def show_agent_room() -> None:
    st.title("Sala dos agentes")
    st.caption(
        "O multiagente emergente trabalhando: coletores publicam evidências no "
        "blackboard e o enxame propõe, apoia, contesta, relaciona e pede dados, "
        "sem supervisor."
    )

    sources = list_sources()
    options = list(sources) + ["Nova investigação"]
    # Execução recém-salva: seleciona antes de desenhar o seletor.
    pending = st.session_state.pop("agent_room_pending", None)
    if pending in options:
        st.session_state["agent_room_choice"] = pending
    if st.session_state.get("agent_room_choice") not in options:
        st.session_state.pop("agent_room_choice", None)
    choice = st.selectbox("Execução", options, key="agent_room_choice")

    if choice == "Nova investigação":
        path = run_new_investigation()
        if path is None:
            return
        st.success(f"Investigação salva em {path}. Abrindo o replay…")
        sources = list_sources()
        label = next((k for k, v in sources.items() if v == path), None)
        if label:
            st.session_state["agent_room_pending"] = label
            st.rerun()
        return

    if not sources:
        st.info("Nenhuma execução do emergente salva ainda. Escolha \"Nova investigação\".")
        return

    try:
        record = load_record(sources[choice])
    except (OSError, json.JSONDecodeError) as error:
        st.error(f"Não foi possível ler a execução: {error}")
        return

    result = record["result"]
    events = result.get("board_events") or []

    if result.get("status") == "error" and result.get("error"):
        from frontend.investigation import explain_error

        st.error(explain_error(str(result["error"])))
        return
    if result.get("architecture") != "multi_agent_emergent" or not events:
        st.warning(
            "Esta execução não é do multiagente emergente reativo (ou não tem "
            "eventos do blackboard), então não há o que animar."
        )
        return

    state_final = rebuild_state(events)
    cols = st.columns(4)
    cols[0].metric("Status", result.get("status", "?"))
    cols[1].metric("Ciclos", state_final["tick"])
    cols[2].metric("Eventos", len(events))
    cols[3].metric("Parou por", result.get("stop_reason") or "—")
    st.caption(_short(result.get("objective"), 300))

    speed = st.select_slider("Velocidade", options=[0.5, 1.0, 2.0, 4.0], value=2.0,
                             format_func=lambda v: f"{v:g}x")
    show_legend()
    st.plotly_chart(build_figure(events, speed), width="stretch",
                    config={"displayModeBar": False})

    st.subheader("Detalhe de um momento")
    position = st.slider("Evento", 1, len(events), len(events), key=f"room_{choice}")
    render_board(events[:position])

    st.divider()
    st.subheader("Relatório final")
    show_report(result)
    st.subheader("Métricas")
    show_metrics(record, result)
