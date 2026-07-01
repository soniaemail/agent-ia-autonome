"""
web_search.py — Skill de recherche web basique via HTTP GET vers un endpoint de recherche.
"""
from __future__ import annotations
from typing import Any

from agent.core import Skill
from agent.memory import Memory
from agent.tools import ToolRegistry


class WebSearchSkill(Skill):
    name = "web_search"
    description = "Effectue une recherche web via une requête HTTP GET (ex : DuckDuckGo HTML)."

    SEARCH_ENDPOINT = "https://duckduckgo.com/html/"

    def can_handle(self, task: dict[str, Any]) -> bool:
        return task.get("type") == "web_search"

    def run(self, task: dict[str, Any], memory: Memory, tools: ToolRegistry) -> dict[str, Any]:
        query = task.get("payload", {}).get("query", "").strip()
        if not query:
            raise ValueError("Le champ 'query' est requis pour une tâche web_search.")

        response = tools.http.get(self.SEARCH_ENDPOINT, params={"q": query})
        snippet = response["text"][:500]

        memory.remember(f"Recherche web '{query}' -> extrait: {snippet[:200]}")
        return {
            "query": query,
            "status_code": response["status_code"],
            "snippet": snippet,
        }
