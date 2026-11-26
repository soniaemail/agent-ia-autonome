"""
app.py — Application Streamlit pour piloter l'agent IA autonome.

Lancement :
    streamlit run app.py

L'application utilise directement les classes de l'agent (pas besoin de démarrer l'API) :
création de tâches, exécution pas-à-pas de la boucle agentique
(perception -> planification -> action -> feedback), suivi des tâches et exploration de la mémoire.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

# Les chemins de config.yaml sont relatifs à la racine du projet.
ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)

from run import build_agent, load_config  # noqa: E402

STATUS_LABELS = {
    "pending": "⏳ En attente",
    "running": "🔄 En cours",
    "done": "✅ Terminée",
    "failed": "❌ Échouée",
}

st.set_page_config(page_title="Agent IA Autonome", page_icon="🤖", layout="wide")


# ---------- Initialisation ----------

@st.cache_data
def get_config() -> dict:
    return load_config(os.getenv("AGENT_CONFIG_PATH", "config.yaml"))


# Par défaut, chaque visiteur a sa propre mémoire (indispensable pour une app publique).
# En local, AGENT_SHARED_MEMORY=1 (dans .env) fait utiliser la mémoire commune à la CLI et à l'API.
SHARED_MEMORY = os.getenv("AGENT_SHARED_MEMORY", "").strip().lower() in ("1", "true", "yes")
SESSIONS_DIR = Path("memory/sessions")
SESSION_TTL_HOURS = 24
_SESSION_ID_RE = re.compile(r"[0-9a-f]{32}")


def visitor_id() -> str:
    """Identifiant aléatoire du visiteur, gardé dans l'URL pour survivre à un rafraîchissement."""
    sid = st.query_params.get("session", "")
    # L'URL est contrôlée par le visiteur : on n'accepte qu'un identifiant hexadécimal strict,
    # ce qui empêche toute sortie du dossier des sessions (« ../ »).
    if not _SESSION_ID_RE.fullmatch(sid):
        sid = uuid.uuid4().hex
        st.query_params["session"] = sid
    return sid


@st.cache_data(ttl=3600)
def purge_old_sessions() -> None:
    """Supprime (au plus une fois par heure) les mémoires inactives depuis plus de 24 h."""
    limit = time.time() - SESSION_TTL_HOURS * 3600
    for path in SESSIONS_DIR.glob("*"):
        if path.is_file() and path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)


base_config = get_config()
if SHARED_MEMORY:
    agent_config = base_config
else:
    purge_old_sessions()
    sid = visitor_id()
    agent_config = {
        **base_config,
        "memory": {
            **base_config["memory"],
            "json_path": str(SESSIONS_DIR / f"{sid}.json"),
            "vector_index_path": str(SESSIONS_DIR / f"{sid}.index"),
        },
    }

# L'agent est reconstruit à chaque rendu : la mémoire est relue depuis le disque, ce qui
# garde l'app synchronisée avec les tâches ajoutées via la CLI (run.py) ou l'API.
agent = build_agent(agent_config)
memory = agent.memory
config = agent.config


def fmt_ts(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).strftime("%d/%m/%Y %H:%M:%S") if ts else ""


_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|$<>~])")


def md_escape(text: str) -> str:
    """Échappe le Markdown (et le « $ » du LaTeX) d'un texte venant d'une source externe."""
    return _MD_SPECIAL.sub(r"\\\1", text)


def count(status: str) -> int:
    return len(memory.list_tasks(status=status))


def parse_json(raw: str, label: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        st.error(f"{label} : JSON invalide ({exc}).")
        return None
    if not isinstance(value, dict):
        st.error(f"{label} : un objet JSON est attendu, par exemple {{\"cle\": \"valeur\"}}.")
        return None
    return value


def render_result(task: dict[str, Any]) -> None:
    """Affiche le résultat d'une tâche de façon lisible selon son type."""
    result = task.get("result")
    if task.get("status") == "failed":
        st.error(task.get("error", "Erreur inconnue"))
        return
    if result is None:
        st.caption("Pas encore de résultat.")
        return

    if task.get("type") == "text_analysis":
        c1, c2, c3 = st.columns(3)
        c1.metric("Mots", result.get("word_count", 0))
        c2.metric("Phrases", result.get("sentence_count", 0))
        c3.metric("Longueur moyenne", result.get("avg_word_length", 0))
        keywords = result.get("top_keywords") or []
        if keywords:
            df = pd.DataFrame(keywords, columns=["Mot-clé", "Occurrences"]).set_index("Mot-clé")
            st.bar_chart(df, horizontal=True)
    elif task.get("type") == "web_search" and "results" in result:
        hits = result["results"]
        st.caption(f"{len(hits)} résultat(s) pour « {result.get('query')} » · "
                   f"source : {result.get('source', '')}")
        if not hits:
            st.info("Aucun article trouvé. Essayez d'autres mots-clés.")
        for hit in hits:
            st.markdown(f"**[{md_escape(hit['title'])}]({hit['url']})**  \n"
                        f"{md_escape(hit['snippet'])}")
    elif task.get("type") == "web_search":
        # Ancien format (page HTML brute), conservé pour les tâches déjà enregistrées.
        st.write(f"**Requête :** {result.get('query')} — code HTTP {result.get('status_code')}")
        st.code(result.get("snippet", ""), language="html", wrap_lines=True)
    else:
        st.json(result)


def run_agent(iterations: int, pause: float, container) -> int:
    """Exécute la boucle agentique en affichant chaque étape."""
    executed = 0
    for i in range(iterations):
        pending = agent.perceive()
        if not pending:
            container.info("Aucune tâche en attente : la boucle s'arrête.")
            break
        planned = agent.plan(pending)
        if planned is None:
            container.warning("Aucun skill ne sait traiter les tâches en attente.")
            break

        task, skill = planned
        with container.status(
            f"Itération {i + 1} · tâche #{task['id']} ({task.get('type')}) → skill « {skill.name} »",
            expanded=True,
        ) as box:
            st.write(f"👁️ **Perception** : {len(pending)} tâche(s) en attente")
            st.write(f"🧭 **Planification** : tâche #{task['id']} confiée à « {skill.name} »")
            outcome = agent.act(task, skill)
            st.write("⚙️ **Action** : " + ("réussie" if outcome["success"] else "échec"))
            agent.feedback(task, outcome)
            st.write("💾 **Feedback** : mémoire courte et vectorielle mises à jour")
            render_result(task)
            box.update(state="complete" if outcome["success"] else "error",
                       expanded=iterations == 1)
        executed += 1
        if i < iterations - 1:
            time.sleep(pause)
    return executed


# ---------- Barre latérale ----------

with st.sidebar:
    agent_cfg = config.get("agent", {})
    st.title(f"🤖 {agent_cfg.get('name', 'Agent')}")
    st.caption(f"Version {agent_cfg.get('version', '?')}")
    if SHARED_MEMORY:
        st.info("🔗 Mémoire partagée avec la CLI et l'API.")
    else:
        st.info(f"🔒 Mémoire privée à votre session, effacée après {SESSION_TTL_HOURS} h "
                "d'inactivité. Gardez cette URL pour la retrouver.")

    # Rempli à la fin du script, pour refléter les tâches exécutées pendant ce rendu.
    stats_placeholder = st.empty()

    st.subheader("Skills")
    for skill in agent.skills:
        st.markdown(f"**{skill.name}** — {skill.description}")

    st.subheader("Réglages")
    pause = st.slider(
        "Pause entre itérations (s)", 0.0, 5.0,
        float(agent_cfg.get("loop_interval_seconds", 2)), 0.5,
    )

    with st.expander("Zone de danger"):
        confirm = st.checkbox("Je veux effacer toutes mes tâches et ma mémoire")
        if st.button("Réinitialiser la mémoire", disabled=not confirm, type="primary"):
            for p in (config["memory"]["json_path"], config["memory"]["vector_index_path"]):
                Path(p).unlink(missing_ok=True)
            st.rerun()


# ---------- Onglets ----------

st.title("Agent IA Autonome")
st.caption("Perception → Planification → Action → Feedback")

tab_new, tab_tasks, tab_run, tab_memory = st.tabs(
    ["➕ Nouvelle tâche", "📋 Tâches", "▶️ Exécuter l'agent", "🧠 Mémoire"]
)

# --- Nouvelle tâche ---
with tab_new:
    skill_names = [s.name for s in agent.skills]
    task_type = st.selectbox(
        "Type de tâche", skill_names,
        format_func=lambda n: f"{n} — {next(s.description for s in agent.skills if s.name == n)}",
    )

    with st.form("new_task", clear_on_submit=False):
        payload: dict[str, Any] | None = {}
        if task_type == "text_analysis":
            text = st.text_area("Texte à analyser", height=180,
                                placeholder="Collez ici le texte que l'agent doit analyser…")
            payload = {"text": text}
        elif task_type == "web_search":
            q_col, lang_col, limit_col = st.columns([4, 1, 1])
            query = q_col.text_input("Recherche", placeholder="ex : agents IA autonomes")
            lang = lang_col.selectbox("Langue", ["fr", "en", "es", "de", "it"])
            limit = limit_col.number_input("Résultats", 1, 10, 5)
            payload = {"query": query, "lang": lang, "limit": int(limit)}
        elif task_type == "task_manager":
            action = st.radio("Action", ["list", "create", "update"], horizontal=True,
                              format_func={"list": "Lister", "create": "Créer une sous-tâche",
                                           "update": "Modifier une tâche"}.get)
            st.caption("Les champs affichés ci-dessous ne servent qu'à l'action choisie.")
            status_filter = st.selectbox("Statut (pour Lister)", ["", *STATUS_LABELS],
                                         format_func=lambda s: STATUS_LABELS.get(s, "Tous"))
            new_type = st.selectbox("Type de la sous-tâche (pour Créer)", skill_names)
            new_payload = st.text_area("Payload JSON de la sous-tâche (pour Créer)",
                                       '{"text": "Bonjour, ceci est une sous-tâche."}')
            task_id = st.number_input("ID de la tâche (pour Modifier)", min_value=1, step=1)
            fields = st.text_area("Champs JSON à modifier (pour Modifier)", '{"status": "pending"}')

            if action == "list":
                payload = {"action": "list", **({"status": status_filter} if status_filter else {})}
            elif action == "create":
                parsed = parse_json(new_payload, "Payload")
                payload = None if parsed is None else {
                    "action": "create", "new_task_type": new_type, "new_task_payload": parsed}
            else:
                parsed = parse_json(fields, "Champs")
                payload = None if parsed is None else {
                    "action": "update", "task_id": int(task_id), "fields": parsed}

        run_now = st.checkbox("Lancer l'agent tout de suite", value=True)
        submitted = st.form_submit_button("Soumettre la tâche", type="primary")

    if submitted and payload is not None:
        required = {"text_analysis": "text", "web_search": "query"}.get(task_type)
        if required and not str(payload.get(required, "")).strip():
            st.warning("Ce champ est obligatoire.")
        else:
            task = agent.submit_task(task_type, payload)
            st.success(f"Tâche #{task['id']} créée.")
            if run_now:
                run_agent(1, pause, st.container())

# --- Tâches ---
with tab_tasks:
    tasks = memory.list_tasks()
    if not tasks:
        st.info("Aucune tâche pour l'instant. Créez-en une dans l'onglet « Nouvelle tâche ».")
    else:
        selected_status = st.multiselect(
            "Filtrer par statut", list(STATUS_LABELS), default=list(STATUS_LABELS),
            format_func=STATUS_LABELS.get,
        )
        rows = [
            {
                "ID": t["id"],
                "Type": t.get("type"),
                "Statut": STATUS_LABELS.get(t.get("status"), t.get("status")),
                "Créée le": fmt_ts(t.get("created_at")),
                "Mise à jour": fmt_ts(t.get("updated_at")),
            }
            for t in reversed(tasks) if t.get("status") in selected_status
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

        ids = [r["ID"] for r in rows]
        if ids:
            chosen = st.selectbox("Voir le détail de la tâche", ids, format_func=lambda i: f"#{i}")
            task = next(t for t in tasks if t["id"] == chosen)
            left, right = st.columns(2)
            with left:
                st.markdown("**Payload**")
                st.json(task.get("payload", {}))
            with right:
                st.markdown(f"**Résultat** · {STATUS_LABELS.get(task.get('status'), '')}")
                render_result(task)
            if task.get("status") == "failed" and st.button("Remettre en attente"):
                memory.update_task(task["id"], status="pending", error=None)
                st.rerun()

# --- Exécution ---
with tab_run:
    pending_info = st.empty()
    iterations = st.number_input("Nombre d'itérations maximum", 1, 100,
                                 int(agent_cfg.get("max_iterations", 10)))
    if st.button("Lancer la boucle agentique", type="primary"):
        n = run_agent(int(iterations), pause, st.container())
        st.success(f"Boucle terminée : {n} tâche(s) traitée(s).")
    pending_info.write(f"**{count('pending')}** tâche(s) en attente.")

# --- Mémoire ---
with tab_memory:
    st.subheader("Recherche dans la mémoire vectorielle")
    q_col, k_col = st.columns([4, 1])
    query = q_col.text_input("Que cherchez-vous ?", placeholder="ex : analyse de texte")
    k = k_col.number_input("Résultats", 1, 20, 3)
    if query:
        results = memory.recall(query, k=int(k))
        if results:
            for r in results:
                st.markdown(f"- {r}")
        else:
            st.caption("La mémoire est vide.")

    st.subheader("Historique récent")
    entries = memory.get_short_term(n=50)
    if entries:
        st.dataframe(
            pd.DataFrame([
                {
                    "Date": fmt_ts(e.get("timestamp")),
                    "Tâche": e.get("task_id"),
                    "Type": e.get("type"),
                    "Succès": "✅" if e.get("outcome", {}).get("success") else "❌",
                    "Erreur": e.get("outcome", {}).get("error", ""),
                }
                for e in reversed(entries)
            ]),
            hide_index=True, use_container_width=True,
        )
    else:
        st.caption("Aucune exécution pour l'instant.")

# ---------- Compteurs de la barre latérale (calculés en dernier) ----------

with stats_placeholder.container():
    c1, c2 = st.columns(2)
    c1.metric("En attente", count("pending"))
    c2.metric("Terminées", count("done"))
    c1.metric("Échouées", count("failed"))
    c2.metric("Souvenirs", len(memory._texts))
