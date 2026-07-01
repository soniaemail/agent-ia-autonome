"""
server.py — API REST FastAPI pour interagir avec l'agent.

Sécurité :
- Authentification par clé API (header X-API-Key) lue depuis l'environnement.
- Validation stricte des entrées via Pydantic (anti-injection).
- Aucune commande shell arbitraire n'est acceptée depuis l'API : seules les
  tâches typées (skills enregistrés) peuvent être soumises.
"""
from __future__ import annotations
import logging
import os
from typing import Any, Optional

import yaml
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

from agent.core import Agent
from agent.memory import Memory
from agent.tools import ToolRegistry
from agent.skills.web_search import WebSearchSkill
from agent.skills.text_analysis import TextAnalysisSkill
from agent.skills.task_manager import TaskManagerSkill

load_dotenv()

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("agent.api")

CONFIG_PATH = os.getenv("AGENT_CONFIG_PATH", "config.yaml")


def load_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


config = load_config(CONFIG_PATH)

memory = Memory(
    json_path=config["memory"]["json_path"],
    vector_index_path=config["memory"]["vector_index_path"],
    vector_dim=config["memory"].get("vector_dim", 384),
    max_short_term_items=config["memory"].get("max_short_term_items", 50),
)
tools = ToolRegistry(config)
skills = [WebSearchSkill(), TextAnalysisSkill(), TaskManagerSkill()]
agent = Agent(config=config, memory=memory, tools=tools, skills=skills)

API_KEY = os.getenv("API_KEY", "change-me-please")
REQUIRE_API_KEY = config.get("api", {}).get("require_api_key", True)

app = FastAPI(
    title="Agent IA Autonome — API",
    description="API REST pour piloter un agent agentique (tâches, mémoire, exécution).",
    version=config.get("agent", {}).get("version", "1.0.0"),
)


def verify_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    if not REQUIRE_API_KEY:
        return
    if x_api_key != API_KEY:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Clé API invalide.")


# ---------- Schémas Pydantic (validation stricte des entrées) ----------

class TaskCreateRequest(BaseModel):
    type: str = Field(..., min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)


class TaskUpdateRequest(BaseModel):
    fields: dict[str, Any]


class RunRequest(BaseModel):
    iterations: Optional[int] = Field(default=None, ge=1, le=100)


class MemorySearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    k: int = Field(default=3, ge=1, le=20)


# ---------- Endpoints ----------

@app.get("/status")
def get_status() -> dict[str, Any]:
    return {
        "agent_name": config.get("agent", {}).get("name"),
        "version": config.get("agent", {}).get("version"),
        "skills": [s.name for s in skills],
        "pending_tasks": len(memory.list_tasks(status="pending")),
    }


@app.post("/tasks", dependencies=[Depends(verify_api_key)])
def create_task(req: TaskCreateRequest) -> dict[str, Any]:
    task = memory.add_task({"type": req.type, "payload": req.payload})
    return task


@app.get("/tasks", dependencies=[Depends(verify_api_key)])
def list_tasks(status_filter: Optional[str] = None) -> dict[str, Any]:
    return {"tasks": memory.list_tasks(status=status_filter)}


@app.patch("/tasks/{task_id}", dependencies=[Depends(verify_api_key)])
def update_task(task_id: int, req: TaskUpdateRequest) -> dict[str, Any]:
    updated = memory.update_task(task_id, **req.fields)
    if updated is None:
        raise HTTPException(status_code=404, detail="Tâche introuvable.")
    return updated


@app.post("/run", dependencies=[Depends(verify_api_key)])
def run_agent(req: RunRequest) -> dict[str, Any]:
    executed = agent.run_loop(iterations=req.iterations)
    return {"iterations_executed": executed}


@app.post("/memory/search", dependencies=[Depends(verify_api_key)])
def search_memory(req: MemorySearchRequest) -> dict[str, Any]:
    results = memory.recall(req.query, k=req.k)
    return {"results": results}


@app.get("/memory/short-term", dependencies=[Depends(verify_api_key)])
def get_short_term(n: int = 10) -> dict[str, Any]:
    return {"entries": memory.get_short_term(n=n)}
