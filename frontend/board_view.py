"""
Visualização do blackboard do multiagente emergente.

A investigação roda numa thread separada e repassa cada evento a uma
fila. O Streamlit (thread principal) lê a fila e redesenha o quadro,
o que mostra os agentes agindo ao vivo. Depois do fim, os mesmos
eventos alimentam um replay com controle deslizante.

Todo o estado exibido é reconstruído a partir da lista de eventos.
"""

import html
import queue
import threading
import time

import streamlit as st

EVENT_STYLE = {
    "inicio": ("🚀", "#64748B", "início"),
    "ciclo": ("⏱️", "#475569", "ciclo"),
    "coleta": ("📡", "#0EA5E9", "coletando"),
    "evidencia": ("📄", "#38BDF8", "evidência"),
    "falha": ("⚠️", "#F97316", "falha"),
    "agente_ativo": ("💭", "#A78BFA", "acionado"),
    "agente_fim": ("✔️", "#64748B", "encerrou"),
    "hipotese": ("💡", "#FACC15", "hipótese"),
    "apoio": ("👍", "#22C55E", "apoia"),
    "contestacao": ("✋", "#EF4444", "contesta"),
    "relacao": ("🔗", "#14B8A6", "relação"),
    "pedido": ("🔎", "#F472B6", "pedido"),
    "apoio_pedido": ("➕", "#EC4899", "apoia pedido"),
    "reserva": ("📌", "#8B5CF6", "reserva"),
    "pedido_recusado": ("⛔", "#F97316", "pedido recusado"),
    "pedido_nao_atendido": ("⌛", "#94A3B8", "não atendido"),
    "decisao": ("⚖️", "#10B981", "decisão"),
    "fim": ("🏁", "#64748B", "fim"),
}

AGENT_COLORS = {
    "Agent-1": "#38BDF8",
    "Agent-2": "#F472B6",
    "Agent-3": "#FACC15",
    "Agent-4": "#A3E635",
    "Agent-5": "#FB923C",
    "Agent-Mercado": "#38BDF8",
    "Agent-Contexto": "#F472B6",
    "Agent-Cetico": "#FACC15",
}

CSS = """
<style>
.fb-card {border-left: 4px solid var(--c); background:#111C2E; border-radius:8px;
  padding:8px 12px; margin-bottom:6px; font-size:0.88rem;}
.fb-card .fb-head {color:#94A3B8; font-size:0.75rem; margin-bottom:2px;}
.fb-card .fb-tag {color:var(--c); font-weight:700;}
.fb-agent {border:1px solid #263348; border-top:4px solid var(--c); border-radius:10px;
  padding:10px 12px; background:#0F172A; min-height:118px;}
.fb-agent .fb-name {font-weight:700; color:var(--c);}
.fb-agent .fb-state {font-size:0.8rem; color:#CBD5E1; margin:2px 0 6px 0;}
.fb-agent .fb-last {font-size:0.78rem; color:#94A3B8;}
.fb-pulse {animation: fbpulse 1.2s ease-in-out infinite;}
@keyframes fbpulse {0%{opacity:1}50%{opacity:.35}100%{opacity:1}}
.fb-h {border:1px solid #263348; border-radius:8px; padding:8px 12px; margin-bottom:8px;
  background:#0F172A; font-size:0.86rem;}
.fb-badge {display:inline-block; padding:1px 8px; border-radius:999px; font-size:0.72rem;
  font-weight:700; margin-right:4px;}
</style>
"""


def _e(text) -> str:
    return html.escape(str(text or ""))


def agent_color(name: str) -> str:
    for prefix, color in AGENT_COLORS.items():
        if name.startswith(prefix):
            return color
    if name.startswith("Coletor"):
        return "#0EA5E9"
    return "#64748B"


def rebuild_state(events: list) -> dict:
    """Reconstrói agentes, hipóteses, pedidos e relações a partir dos eventos."""
    state = {
        "agents": {},
        "hypotheses": {},
        "requests": {},
        "relations": [],
        "evidences": [],
        "tick": 0,
        "finished": False,
        "decision": None,
    }

    for event in events:
        kind = event["type"]
        agent = event["agent"]

        if kind == "inicio":
            for name in event.get("agents", []):
                state["agents"][name] = {"active": False, "last": "aguardando novidades", "count": 0}
        elif kind == "ciclo":
            state["tick"] = event["tick"]
        elif kind == "evidencia":
            state["evidences"].append(event)
            request = state["requests"].get(event.get("target"))
            if request:
                request["status"] = "atendido"
                request["evidence"] = event.get("id")
        elif kind == "agente_ativo":
            info = state["agents"].setdefault(agent, {"active": False, "last": "", "count": 0})
            info["active"] = True
            info["last"] = event["text"]
        elif kind == "agente_fim":
            info = state["agents"].setdefault(agent, {"active": False, "last": "", "count": 0})
            info["active"] = False
        elif kind == "hipotese":
            state["hypotheses"][event["id"]] = {
                "id": event["id"],
                "author": agent,
                "text": event["text"],
                "refs": event.get("refs", []),
                "supports": {},
                "contests": {},
            }
        elif kind in ("apoio", "contestacao"):
            hypothesis = state["hypotheses"].get(event.get("target"))
            if hypothesis:
                hypothesis["supports"].pop(agent, None)
                hypothesis["contests"].pop(agent, None)
                bucket = "supports" if kind == "apoio" else "contests"
                hypothesis[bucket][agent] = event["text"]
        elif kind == "relacao":
            state["relations"].append(event)
        elif kind == "pedido":
            state["requests"][event["id"]] = {
                "id": event["id"],
                "author": agent,
                "text": event["text"],
                "supporters": [],
                "status": "pendente",
                "evidence": None,
            }
        elif kind == "apoio_pedido":
            request = state["requests"].get(event.get("target"))
            if request and agent not in request["supporters"]:
                request["supporters"].append(agent)
        elif kind == "coleta" and event.get("target") in state["requests"]:
            state["requests"][event["target"]]["status"] = "em coleta"
        elif kind in ("falha", "pedido_nao_atendido") and event.get("target") in state["requests"]:
            state["requests"][event["target"]]["status"] = (
                "falhou" if kind == "falha" else "não atendido"
            )
        elif kind == "decisao":
            state["decision"] = event
        elif kind == "fim":
            state["finished"] = True

        if agent in state["agents"] and kind in (
            "hipotese",
            "apoio",
            "contestacao",
            "relacao",
            "pedido",
            "apoio_pedido",
        ):
            label = EVENT_STYLE[kind][2]
            target = event.get("id") or event.get("target") or ""
            state["agents"][agent]["last"] = f"{label} {target}: {event['text']}"
            state["agents"][agent]["count"] += 1

    return state


def render_agents(state: dict) -> None:
    names = list(state["agents"])
    cols = st.columns(len(names) + 1)

    for col, name in zip(cols, names):
        info = state["agents"][name]
        color = agent_color(name)
        status = "💭 pensando…" if info["active"] else "⏸️ ocioso"
        pulse = " fb-pulse" if info["active"] else ""
        col.markdown(
            f"""<div class="fb-agent" style="--c:{color}">
<div class="fb-name">{_e(name)}</div>
<div class="fb-state{pulse}">{status} · {info['count']} ações</div>
<div class="fb-last">{_e(info['last'][:160])}</div></div>""",
            unsafe_allow_html=True,
        )

    evidences = state["evidences"]
    last = evidences[-1]["text"] if evidences else "fila inicial"
    cols[-1].markdown(
        f"""<div class="fb-agent" style="--c:#0EA5E9">
<div class="fb-name">Coletores</div>
<div class="fb-state">📄 {len(evidences)} evidências · ciclo {state['tick']}</div>
<div class="fb-last">{_e(last[:160])}</div></div>""",
        unsafe_allow_html=True,
    )


def render_feed(events: list, limit: int = 30) -> None:
    visible = [e for e in events if e["type"] not in ("agente_fim",)]
    for event in reversed(visible[-limit:]):
        icon, color, label = EVENT_STYLE.get(event["type"], ("•", "#64748B", event["type"]))
        target = event.get("id") or event.get("target") or ""
        refs = event.get("refs") or []
        refs_text = f" [{', '.join(refs)}]" if refs else ""
        relation = f" ({event['relation']})" if event.get("relation") else ""
        st.markdown(
            f"""<div class="fb-card" style="--c:{color}">
<div class="fb-head">#{event['seq']} · {event['time']} · ciclo {event['tick']} ·
<span style="color:{agent_color(event['agent'])}">{_e(event['agent'])}</span></div>
<span class="fb-tag">{icon} {label} {_e(target)}{_e(relation)}</span> {_e(event['text'][:300])}{_e(refs_text)}
</div>""",
            unsafe_allow_html=True,
        )


def render_hypotheses(state: dict) -> None:
    st.markdown("**💡 Hipóteses**")
    if not state["hypotheses"]:
        st.caption("Nenhuma hipótese ainda.")
    sustained = set((state["decision"] or {}).get("sustained", []))
    for h in state["hypotheses"].values():
        support = 1 + len(h["supports"])
        contest = len(h["contests"])
        if state["decision"]:
            ok = h["id"] in sustained
            badge = (
                '<span class="fb-badge" style="background:#065F46">SUSTENTADA</span>'
                if ok
                else '<span class="fb-badge" style="background:#7F1D1D">NÃO SUSTENTADA</span>'
            )
        else:
            badge = ""
        supporters = ", ".join(h["supports"]) or "—"
        contesters = ", ".join(h["contests"]) or "—"
        st.markdown(
            f"""<div class="fb-h">{badge}<b>{_e(h['id'])}</b>
<span style="color:{agent_color(h['author'])}">({_e(h['author'])})</span><br>
{_e(h['text'])} <span style="color:#94A3B8">[{_e(', '.join(h['refs']))}]</span><br>
<span style="color:#22C55E">👍 {support}</span> <span style="color:#94A3B8;font-size:.75rem">{_e(supporters)}</span>
&nbsp; <span style="color:#EF4444">✋ {contest}</span> <span style="color:#94A3B8;font-size:.75rem">{_e(contesters)}</span>
</div>""",
            unsafe_allow_html=True,
        )


def render_requests_and_relations(state: dict) -> None:
    st.markdown("**🔎 Pedidos de investigação**")
    if not state["requests"]:
        st.caption("Nenhum pedido ainda.")
    colors = {
        "pendente": "#A16207",
        "em coleta": "#0369A1",
        "atendido": "#065F46",
        "falhou": "#7F1D1D",
        "não atendido": "#334155",
    }
    for r in state["requests"].values():
        color = colors.get(r["status"], "#334155")
        evidence = f" → {r['evidence']}" if r["evidence"] else ""
        st.markdown(
            f"""<div class="fb-h"><span class="fb-badge" style="background:{color}">{_e(r['status'].upper())}{_e(evidence)}</span>
<b>{_e(r['id'])}</b> <span style="color:{agent_color(r['author'])}">({_e(r['author'])})</span>
· ➕ {len(r['supporters'])}<br>{_e(r['text'][:260])}</div>""",
            unsafe_allow_html=True,
        )

    st.markdown("**🔗 Relações entre evidências**")
    if not state["relations"]:
        st.caption("Nenhuma relação ainda.")
    for r in state["relations"]:
        refs = r.get("refs", ["?", "?"])
        st.markdown(
            f"""<div class="fb-h"><b>{_e(refs[0])}</b> {_e(r.get('relation', ''))} <b>{_e(refs[1])}</b>
<span style="color:{agent_color(r['agent'])}">({_e(r['agent'])})</span><br>{_e(r['text'][:220])}</div>""",
            unsafe_allow_html=True,
        )


def render_board(events: list) -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    state = rebuild_state(events)

    render_agents(state)

    if state["decision"]:
        st.success(state["decision"]["text"])

    left, right = st.columns([1.15, 1])
    with left:
        st.markdown("**🧾 Blackboard (mais recentes primeiro)**")
        render_feed(events)
    with right:
        render_hypotheses(state)
        render_requests_and_relations(state)


def run_emergent_live(objective: str, num_agents: int, refresh: float = 0.5) -> dict:
    """Roda a investigação numa thread e redesenha o blackboard ao vivo."""
    from src.emergent import run_emergent

    events_queue = queue.Queue()
    outcome = {}

    def target():
        try:
            outcome["result"] = run_emergent(
                objective=objective,
                num_agents=num_agents,
                on_event=events_queue.put,
            )
        except Exception as error:
            outcome["error"] = error

    worker = threading.Thread(target=target, daemon=True)
    worker.start()

    st.subheader("Blackboard ao vivo")
    placeholder = st.empty()
    events = []
    drawn = -1

    while worker.is_alive() or not events_queue.empty():
        while True:
            try:
                events.append(events_queue.get_nowait())
            except queue.Empty:
                break
        if len(events) != drawn:
            with placeholder.container():
                render_board(events)
            drawn = len(events)
        time.sleep(refresh)

    placeholder.empty()

    if "error" in outcome:
        raise outcome["error"]

    return outcome["result"]


def show_board_replay(result: dict) -> None:
    events = result.get("board_events") or []
    if not events:
        return

    st.subheader("Replay do blackboard")
    st.caption(
        "Arraste para rever a investigação evento a evento: quem agiu, "
        "o que motivou cada pedido e como as hipóteses ganharam ou "
        "perderam apoio."
    )
    position = st.slider(
        "Evento",
        min_value=1,
        max_value=len(events),
        value=len(events),
        key=f"replay_{result.get('investigation_id', '')}",
    )
    render_board(events[:position])
