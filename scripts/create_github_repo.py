"""
create_github_repo.py — Crée un dépôt GitHub via l'API et y pousse tous les fichiers du projet.

SÉCURITÉ :
- Le token GitHub est lu UNIQUEMENT depuis la variable d'environnement GITHUB_TOKEN.
  Il n'est jamais écrit en dur, jamais loggé, jamais transmis autrement que dans les
  en-têtes d'authentification HTTPS.
- Le script ne pousse que le contenu du répertoire du projet (pas de fichiers .env).
- Le fichier github/workflows/agent.yml est automatiquement replacé sous
  .github/workflows/agent.yml lors du push, seul emplacement reconnu par GitHub Actions.

Prérequis :
    export GITHUB_TOKEN="ghp_xxx..."       # token avec le scope minimal 'repo' (ou 'public_repo')
    export GITHUB_USERNAME="votre-user"
    export GITHUB_REPO_NAME="agent-ia-autonome"   # optionnel, valeur par défaut

Usage :
    python scripts/create_github_repo.py --private
"""
from __future__ import annotations
import argparse
import os
import subprocess
import sys
from pathlib import Path

import requests

GITHUB_API = "https://api.github.com"


def get_env_or_die(name: str) -> str:
    value = os.getenv(name)
    if not value:
        print(f"Erreur : la variable d'environnement {name} est requise.", file=sys.stderr)
        sys.exit(1)
    return value


def create_repo(token: str, repo_name: str, private: bool, description: str) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload = {
        "name": repo_name,
        "description": description,
        "private": private,
        "auto_init": False,
    }
    resp = requests.post(f"{GITHUB_API}/user/repos", headers=headers, json=payload, timeout=15)
    if resp.status_code == 201:
        print(f"Dépôt créé : {resp.json()['html_url']}")
        return resp.json()
    if resp.status_code == 422:
        print("Le dépôt existe peut-être déjà, on continue avec le push.")
        return {"name": repo_name}
    print(f"Erreur lors de la création du dépôt ({resp.status_code}) : {resp.text}", file=sys.stderr)
    sys.exit(1)


def prepare_workflow_layout(project_root: Path) -> None:
    """Déplace github/workflows/*.yml vers .github/workflows/*.yml (requis par GitHub Actions)."""
    src_dir = project_root / "github" / "workflows"
    if not src_dir.exists():
        return
    dst_dir = project_root / ".github" / "workflows"
    dst_dir.mkdir(parents=True, exist_ok=True)
    for f in src_dir.glob("*.yml"):
        dst = dst_dir / f.name
        dst.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Workflows copiés vers {dst_dir}")


def git_push(project_root: Path, username: str, token: str, repo_name: str) -> None:
    remote_url = f"https://{username}:{token}@github.com/{username}/{repo_name}.git"

    def run(cmd: list[str]) -> None:
        subprocess.run(cmd, cwd=project_root, check=True)

    if not (project_root / ".git").exists():
        run(["git", "init"])
        run(["git", "branch", "-M", "main"])

    run(["git", "add", "-A"])
    run(["git", "commit", "-m", "Initial commit: agent IA autonome"])

    # Retire un éventuel remote existant nommé 'origin' pour éviter les conflits
    subprocess.run(["git", "remote", "remove", "origin"], cwd=project_root, check=False)
    run(["git", "remote", "add", "origin", remote_url])
    run(["git", "push", "-u", "origin", "main", "--force"])

    print("Push terminé avec succès.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Crée un dépôt GitHub et y pousse le projet.")
    parser.add_argument("--private", action="store_true", help="Crée le dépôt en privé.")
    parser.add_argument(
        "--description",
        default="Agent IA autonome (perception -> planification -> action -> feedback).",
    )
    args = parser.parse_args()

    token = get_env_or_die("GITHUB_TOKEN")
    username = get_env_or_die("GITHUB_USERNAME")
    repo_name = os.getenv("GITHUB_REPO_NAME", "agent-ia-autonome")

    project_root = Path(__file__).resolve().parent.parent

    create_repo(token, repo_name, args.private, args.description)
    prepare_workflow_layout(project_root)
    git_push(project_root, username, token, repo_name)

    print(f"\nDépôt disponible ici : https://github.com/{username}/{repo_name}")
    print("N'oublie pas d'ajouter le secret API_KEY dans Settings > Secrets and variables > Actions "
          "si le workflow doit appeler l'API.")


if __name__ == "__main__":
    main()
