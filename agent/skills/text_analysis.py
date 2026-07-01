"""
text_analysis.py — Skill d'analyse de texte simple (statistiques + mots-clés).
"""
from __future__ import annotations
import re
from collections import Counter
from typing import Any

from agent.core import Skill
from agent.memory import Memory
from agent.tools import ToolRegistry

_STOPWORDS_FR = {
    "le", "la", "les", "de", "des", "un", "une", "et", "à", "en", "que", "qui",
    "pour", "dans", "sur", "au", "aux", "ce", "ces", "il", "elle", "est", "sont",
    "du", "se", "ne", "pas", "avec", "par",
}


class TextAnalysisSkill(Skill):
    name = "text_analysis"
    description = "Analyse un texte : nombre de mots, phrases, mots-clés fréquents."

    def can_handle(self, task: dict[str, Any]) -> bool:
        return task.get("type") == "text_analysis"

    def run(self, task: dict[str, Any], memory: Memory, tools: ToolRegistry) -> dict[str, Any]:
        text = task.get("payload", {}).get("text", "")
        if not text.strip():
            raise ValueError("Le champ 'text' est requis pour une tâche text_analysis.")

        words = re.findall(r"\b\w+\b", text.lower())
        sentences = re.split(r"[.!?]+", text)
        sentences = [s for s in sentences if s.strip()]

        keywords = [w for w in words if w not in _STOPWORDS_FR and len(w) > 2]
        top_keywords = Counter(keywords).most_common(10)

        result = {
            "word_count": len(words),
            "sentence_count": len(sentences),
            "avg_word_length": round(sum(len(w) for w in words) / len(words), 2) if words else 0,
            "top_keywords": top_keywords,
        }

        memory.remember(f"Analyse de texte -> {result['word_count']} mots, "
                         f"mots-clés: {[k for k, _ in top_keywords[:5]]}")
        return result
