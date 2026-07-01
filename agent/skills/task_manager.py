"""
task_manager.py — Skill de gestion de tâches internes (CRUD léger sur la mémoire).
Permet à l'agent de créer des sous-tâches ou de consulter l'état de ses propres tâches.
"""
from __future__ import annotations
from typing import Any

from agent.core import Skill
from agent.memory import Memory
from agent.tools import ToolRegistry


class TaskManagerSkill(Skill):
    name = "task_manager"
    description = "Crée, liste ou met à jour des tâches internes de l'agent."

    def can_handle(self, task: dict[str, Any]) -> bool:
        return task.get("type") == "task_manager"

    def run(self, task: dict[str, Any], memory: Memory, tools: ToolRegistry) -> dict[str, Any]:
        payload = task.get("payload", {})
        action = payload.get("action")

        if action == "create":
            new_task = memory.add_task({
                "type": payload.get("new_task_type", "generic"),
                "payload": payload.get("new_task_payload", {}),
            })
            return {"action": "create", "created_task_id": new_task["id"]}

        if action == "list":
            status = payload.get("status")
            tasks = memory.list_tasks(status=status)
            return {"action": "list", "count": len(tasks), "tasks": tasks}

        if action == "update":
            task_id = payload.get("task_id")
            fields = payload.get("fields", {})
            if task_id is None:
                raise ValueError("Le champ 'task_id' est requis pour l'action 'update'.")
            updated = memory.update_task(int(task_id), **fields)
            return {"action": "update", "task": updated}

        raise ValueError(f"Action inconnue pour task_manager : {action!r}")
