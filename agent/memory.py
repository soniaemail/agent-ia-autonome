"""
memory.py — Mémoire persistante de l'agent (état JSON + mémoire vectorielle FAISS).
"""
from __future__ import annotations
import json
import os
import time
import threading
from typing import Any, Optional

import numpy as np

try:
    import faiss  # type: ignore
    FAISS_AVAILABLE = True
except ImportError:
    FAISS_AVAILABLE = False


def _simple_embed(text: str, dim: int = 384) -> np.ndarray:
    """
    Embedding déterministe simple basé sur un hachage de mots.
    À remplacer par un vrai modèle d'embeddings (sentence-transformers, API, etc.)
    en production — ceci évite une dépendance lourde/réseau dans ce squelette.
    """
    vec = np.zeros(dim, dtype="float32")
    for token in text.lower().split():
        h = abs(hash(token)) % dim
        vec[h] += 1.0
    norm = np.linalg.norm(vec)
    if norm > 0:
        vec = vec / norm
    return vec


class Memory:
    """Combine mémoire structurée (JSON) et mémoire sémantique (FAISS)."""

    def __init__(self, json_path: str, vector_index_path: str, vector_dim: int = 384,
                 max_short_term_items: int = 50):
        self.json_path = json_path
        self.vector_index_path = vector_index_path
        self.vector_dim = vector_dim
        self.max_short_term_items = max_short_term_items
        self._lock = threading.Lock()

        os.makedirs(os.path.dirname(json_path) or ".", exist_ok=True)
        self._state: dict[str, Any] = self._load_state()

        self._texts: list[str] = self._state.get("_vector_texts", [])
        if FAISS_AVAILABLE:
            self.index = faiss.IndexFlatL2(vector_dim)
            if self._texts:
                vectors = np.stack([_simple_embed(t, vector_dim) for t in self._texts])
                self.index.add(vectors)
        else:
            self.index = None

    # ---------- Mémoire structurée (clé/valeur, tâches, historique) ----------

    def _load_state(self) -> dict[str, Any]:
        if os.path.exists(self.json_path):
            with open(self.json_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return {
            "tasks": [],
            "short_term": [],
            "kv": {},
            "_vector_texts": [],
        }

    def _persist(self) -> None:
        self._state["_vector_texts"] = self._texts
        tmp_path = self.json_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._state, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.json_path)

    def set_kv(self, key: str, value: Any) -> None:
        with self._lock:
            self._state["kv"][key] = value
            self._persist()

    def get_kv(self, key: str, default: Any = None) -> Any:
        return self._state["kv"].get(key, default)

    def add_short_term(self, entry: dict[str, Any]) -> None:
        with self._lock:
            entry["timestamp"] = time.time()
            self._state["short_term"].append(entry)
            self._state["short_term"] = self._state["short_term"][-self.max_short_term_items:]
            self._persist()

    def get_short_term(self, n: int = 10) -> list[dict[str, Any]]:
        return self._state["short_term"][-n:]

    # ---------- Tâches persistantes ----------

    def add_task(self, task: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            task["id"] = self._state.get("_next_task_id", 1)
            task["status"] = task.get("status", "pending")
            task["created_at"] = time.time()
            self._state["_next_task_id"] = task["id"] + 1
            self._state["tasks"].append(task)
            self._persist()
            return task

    def list_tasks(self, status: Optional[str] = None) -> list[dict[str, Any]]:
        tasks = self._state["tasks"]
        if status:
            return [t for t in tasks if t.get("status") == status]
        return tasks

    def update_task(self, task_id: int, **fields) -> Optional[dict[str, Any]]:
        with self._lock:
            for t in self._state["tasks"]:
                if t["id"] == task_id:
                    t.update(fields)
                    t["updated_at"] = time.time()
                    self._persist()
                    return t
        return None

    # ---------- Mémoire vectorielle (recherche sémantique légère) ----------

    def remember(self, text: str) -> None:
        with self._lock:
            self._texts.append(text)
            if FAISS_AVAILABLE and self.index is not None:
                vec = _simple_embed(text, self.vector_dim).reshape(1, -1)
                self.index.add(vec)
            self._persist()

    def recall(self, query: str, k: int = 3) -> list[str]:
        if not self._texts:
            return []
        if FAISS_AVAILABLE and self.index is not None and self.index.ntotal > 0:
            qvec = _simple_embed(query, self.vector_dim).reshape(1, -1)
            k = min(k, self.index.ntotal)
            _, idx = self.index.search(qvec, k)
            return [self._texts[i] for i in idx[0] if 0 <= i < len(self._texts)]
        # Fallback naïf si FAISS indisponible : correspondance par mots-clés
        scored = sorted(
            self._texts,
            key=lambda t: len(set(t.lower().split()) & set(query.lower().split())),
            reverse=True,
        )
        return scored[:k]
