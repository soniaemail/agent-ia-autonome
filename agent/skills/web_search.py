"""
web_search.py — Skill de recherche via l'API de recherche de Wikipédia.

L'API MediaWiki est gratuite, sans clé, et prévue pour un usage programmatique
(contrairement à la page HTML de DuckDuckGo, qui renvoie un défi anti-robots).
"""
from __future__ import annotations
import html
import json
import re
from typing import Any
from urllib.parse import quote

from agent.core import Skill
from agent.memory import Memory
from agent.tools import ToolError, ToolRegistry

_TAG_RE = re.compile(r"<[^>]+>")
_LANG_RE = re.compile(r"[a-z]{2,3}")


def _clean(snippet: str) -> str:
    """Retire les balises HTML (surlignage des mots trouvés) et décode les entités."""
    return html.unescape(_TAG_RE.sub("", snippet)).strip()


class WebSearchSkill(Skill):
    name = "web_search"
    description = "Recherche des articles sur Wikipédia : titres, liens et extraits."

    API_URL = "https://{lang}.wikipedia.org/w/api.php"
    # Wikimedia demande un User-Agent identifiant le client.
    USER_AGENT = "AgentIAAutonome/1.0 (agent IA de demonstration)"
    DEFAULT_LIMIT = 5
    MAX_LIMIT = 10

    def can_handle(self, task: dict[str, Any]) -> bool:
        return task.get("type") == "web_search"

    def run(self, task: dict[str, Any], memory: Memory, tools: ToolRegistry) -> dict[str, Any]:
        payload = task.get("payload", {})
        query = str(payload.get("query", "")).strip()
        if not query:
            raise ValueError("Le champ 'query' est requis pour une tâche web_search.")

        # La langue sert à construire le nom de domaine : on n'accepte qu'un code strict.
        lang = str(payload.get("lang", "fr")).lower()
        if not _LANG_RE.fullmatch(lang):
            raise ValueError(f"Code de langue invalide : {lang!r} (ex : 'fr', 'en').")
        try:
            limit = int(payload.get("limit", self.DEFAULT_LIMIT))
        except (TypeError, ValueError):
            limit = self.DEFAULT_LIMIT
        limit = max(1, min(limit, self.MAX_LIMIT))

        response = tools.http.get(
            self.API_URL.format(lang=lang),
            params={"action": "query", "list": "search", "srsearch": query,
                    "srlimit": limit, "format": "json", "utf8": 1},
            headers={"User-Agent": self.USER_AGENT},
        )
        if response["status_code"] != 200:
            raise ToolError(f"Le service de recherche a répondu avec le code {response['status_code']}.")
        try:
            hits = json.loads(response["text"])["query"]["search"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise ToolError("Réponse inattendue du service de recherche.") from exc

        results = [
            {
                "title": hit["title"],
                "url": f"https://{lang}.wikipedia.org/wiki/{quote(hit['title'].replace(' ', '_'))}",
                "snippet": _clean(hit.get("snippet", "")),
            }
            for hit in hits
        ]

        titles = ", ".join(r["title"] for r in results) or "aucun résultat"
        memory.remember(f"Recherche '{query}' -> {titles}")
        return {
            "query": query,
            "source": f"Wikipédia ({lang})",
            "count": len(results),
            "results": results,
        }
