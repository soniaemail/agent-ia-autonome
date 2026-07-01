"""
core.py — Cœur de l'agent : boucle agentique (perception -> planification -> action -> feedback).
"""
from __future__ import annotations
import logging
import time
from typing import Any, Callable

from agent.memory import Memory
from agent.tools import ToolRegistry, ToolError

logger = logging.getLogger("agent.core")


class Skill:
    """Interface de base que chaque skill doit implémenter."""

    name: str = "base_skill"
    description: str = "Skill de base"

    def can_handle(self, task: dict[str, Any]) -> bool:
        raise NotImplementedError

    def run(self, task: dict[str, Any], memory: Memory, tools: ToolRegistry) -> dict[str, Any]:
        raise NotImplementedError


class Agent:
    """
    Agent autonome exécutant une boucle :
      1. Perception : lit l'état courant + les tâches en attente
      2. Planification : choisit la prochaine tâche et le skill approprié
      3. Action : exécute le skill sélectionné avec les outils disponibles
      4. Feedback : journalise le résultat, met à jour la mémoire et le statut
    """

    def __init__(self, config: dict, memory: Memory, tools: ToolRegistry, skills: list[Skill]):
        self.config = config
        self.memory = memory
        self.tools = tools
        self.skills = skills
        self.max_iterations = config.get("agent", {}).get("max_iterations", 10)
        self.loop_interval = config.get("agent", {}).get("loop_interval_seconds", 2)

    # ---------- Étapes de la boucle agentique ----------

    def perceive(self) -> list[dict[str, Any]]:
        pending = self.memory.list_tasks(status="pending")
        logger.info("Perception : %d tâche(s) en attente", len(pending))
        return pending

    def plan(self, pending_tasks: list[dict[str, Any]]) -> tuple[dict[str, Any], Skill] | None:
        for task in pending_tasks:
            for skill in self.skills:
                if skill.can_handle(task):
                    logger.info("Planification : tâche #%s -> skill '%s'", task["id"], skill.name)
                    return task, skill
        return None

    def act(self, task: dict[str, Any], skill: Skill) -> dict[str, Any]:
        self.memory.update_task(task["id"], status="running")
        try:
            result = skill.run(task, self.memory, self.tools)
            self.memory.update_task(task["id"], status="done", result=result)
            return {"success": True, "result": result}
        except ToolError as exc:
            logger.warning("Erreur outil sur la tâche #%s : %s", task["id"], exc)
            self.memory.update_task(task["id"], status="failed", error=str(exc))
            return {"success": False, "error": str(exc)}
        except Exception as exc:  # sécurité : ne jamais laisser planter la boucle
            logger.exception("Erreur inattendue sur la tâche #%s", task["id"])
            self.memory.update_task(task["id"], status="failed", error=str(exc))
            return {"success": False, "error": str(exc)}

    def feedback(self, task: dict[str, Any], outcome: dict[str, Any]) -> None:
        entry = {"task_id": task["id"], "type": task.get("type"), "outcome": outcome}
        self.memory.add_short_term(entry)
        self.memory.remember(f"Tâche {task['id']} ({task.get('type')}) -> {outcome}")

    # ---------- Boucle principale ----------

    def step(self) -> bool:
        """Exécute une itération de la boucle. Retourne False si rien n'a été fait."""
        pending = self.perceive()
        if not pending:
            return False

        plan_result = self.plan(pending)
        if plan_result is None:
            logger.info("Aucun skill ne peut traiter les tâches en attente.")
            return False

        task, skill = plan_result
        outcome = self.act(task, skill)
        self.feedback(task, outcome)
        return True

    def run_loop(self, iterations: int | None = None, on_step: Callable[[int], None] | None = None) -> int:
        """Exécute la boucle agentique jusqu'à max_iterations ou absence de travail."""
        n = iterations or self.max_iterations
        done = 0
        for i in range(n):
            worked = self.step()
            if on_step:
                on_step(i)
            if not worked:
                logger.info("Rien à traiter, arrêt anticipé de la boucle.")
                break
            done += 1
            time.sleep(self.loop_interval)
        return done

    def submit_task(self, task_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        task = {"type": task_type, "payload": payload}
        return self.memory.add_task(task)
