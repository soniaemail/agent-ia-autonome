"""
run.py — Script de lancement de l'agent.

Usage :
    python run.py loop --iterations 5      # exécute la boucle agentique en local
    python run.py api                      # démarre l'API REST FastAPI
    python run.py submit --type text_analysis --payload '{"text": "Bonjour le monde."}'
"""
from __future__ import annotations
import argparse
import json
import logging
import os

import uvicorn
import yaml
from dotenv import load_dotenv

from agent.core import Agent
from agent.memory import Memory
from agent.tools import ToolRegistry
from agent.skills.web_search import WebSearchSkill
from agent.skills.text_analysis import TextAnalysisSkill
from agent.skills.task_manager import TaskManagerSkill

load_dotenv()


def load_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def build_agent(config: dict) -> Agent:
    memory = Memory(
        json_path=config["memory"]["json_path"],
        vector_index_path=config["memory"]["vector_index_path"],
        vector_dim=config["memory"].get("vector_dim", 384),
        max_short_term_items=config["memory"].get("max_short_term_items", 50),
    )
    tools = ToolRegistry(config)
    skills = [WebSearchSkill(), TextAnalysisSkill(), TaskManagerSkill()]
    return Agent(config=config, memory=memory, tools=tools, skills=skills)


def main() -> None:
    parser = argparse.ArgumentParser(description="Lanceur de l'agent IA autonome")
    parser.add_argument("--config", default=os.getenv("AGENT_CONFIG_PATH", "config.yaml"))
    sub = parser.add_subparsers(dest="command", required=True)

    loop_parser = sub.add_parser("loop", help="Exécute la boucle agentique en local")
    loop_parser.add_argument("--iterations", type=int, default=None)

    sub.add_parser("api", help="Démarre l'API REST FastAPI")

    submit_parser = sub.add_parser("submit", help="Soumet une tâche à l'agent")
    submit_parser.add_argument("--type", required=True)
    submit_parser.add_argument("--payload", default="{}", help="JSON de la charge utile")

    args = parser.parse_args()
    config = load_config(args.config)

    logging.basicConfig(level=config.get("agent", {}).get("log_level", "INFO"))

    if args.command == "api":
        host = config.get("api", {}).get("host", "0.0.0.0")
        port = config.get("api", {}).get("port", 8000)
        uvicorn.run("api.server:app", host=host, port=port, reload=False)
        return

    agent = build_agent(config)

    if args.command == "loop":
        executed = agent.run_loop(iterations=args.iterations)
        print(f"Boucle terminée : {executed} tâche(s) traitée(s).")
        return

    if args.command == "submit":
        payload = json.loads(args.payload)
        task = agent.submit_task(args.type, payload)
        print(f"Tâche créée : {task}")
        return


if __name__ == "__main__":
    main()
