"""
tools.py — Outils que l'agent peut invoquer : HTTP, fichiers, commandes shell.
Tous les outils sont volontairement restrictifs (sandbox) pour limiter les risques
d'exécution de code dangereux ou de sortie de périmètre.
"""
from __future__ import annotations
import os
import re
import shlex
import subprocess
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

try:
    # Utilise le magasin de certificats du système (Windows/macOS) : évite les erreurs
    # CERTIFICATE_VERIFY_FAILED derrière un antivirus ou un proxy d'entreprise.
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

logger = logging.getLogger("agent.tools")

# Motifs interdits dans toute commande shell, quelle que soit la liste blanche.
_DANGEROUS_PATTERNS = [
    r"\brm\s+-rf\b", r"\bmkfs\b", r"\bdd\b", r"\bshutdown\b", r"\breboot\b",
    r">\s*/dev/", r"\bsudo\b", r"\bchmod\s+777\b", r"\bcurl\b.*\|\s*sh",
    r"\bwget\b.*\|\s*sh", r"\beval\b", r"\bexec\b", r"&&", r"\|\|", r";", r"\|",
    r"`", r"\$\(", r">", r"<",
]


class ToolError(Exception):
    pass


class HttpTool:
    """Effectue des requêtes HTTP sortantes, avec liste blanche de domaines optionnelle."""

    def __init__(self, timeout_seconds: int = 10, allowed_domains: list[str] | None = None):
        self.timeout_seconds = timeout_seconds
        self.allowed_domains = allowed_domains or []

    def _check_url(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ToolError(f"Schéma d'URL non autorisé : {parsed.scheme}")
        if self.allowed_domains and parsed.netloc not in self.allowed_domains:
            raise ToolError(f"Domaine non autorisé : {parsed.netloc}")

    def get(self, url: str, params: dict | None = None,
            headers: dict | None = None) -> dict[str, Any]:
        self._check_url(url)
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=self.timeout_seconds)
            return {
                "status_code": resp.status_code,
                "text": resp.text[:20000],  # limite de taille pour éviter les abus mémoire
                "ok": resp.ok,
            }
        except requests.RequestException as exc:
            raise ToolError(f"Requête HTTP échouée : {exc}") from exc

    def post(self, url: str, json_body: dict | None = None) -> dict[str, Any]:
        self._check_url(url)
        try:
            resp = requests.post(url, json=json_body, timeout=self.timeout_seconds)
            return {
                "status_code": resp.status_code,
                "text": resp.text[:20000],
                "ok": resp.ok,
            }
        except requests.RequestException as exc:
            raise ToolError(f"Requête HTTP échouée : {exc}") from exc


class FileSystemTool:
    """Accès fichiers restreint à un répertoire sandbox."""

    def __init__(self, sandbox_dir: str, max_file_size_mb: int = 5):
        self.sandbox_dir = Path(sandbox_dir).resolve()
        self.sandbox_dir.mkdir(parents=True, exist_ok=True)
        self.max_file_size_bytes = max_file_size_mb * 1024 * 1024

    def _resolve(self, relative_path: str) -> Path:
        candidate = (self.sandbox_dir / relative_path).resolve()
        if not str(candidate).startswith(str(self.sandbox_dir)):
            raise ToolError("Tentative de sortie du répertoire sandbox refusée.")
        return candidate

    def read(self, relative_path: str) -> str:
        path = self._resolve(relative_path)
        if not path.exists():
            raise ToolError(f"Fichier introuvable : {relative_path}")
        if path.stat().st_size > self.max_file_size_bytes:
            raise ToolError("Fichier trop volumineux.")
        return path.read_text(encoding="utf-8", errors="replace")

    def write(self, relative_path: str, content: str) -> str:
        if len(content.encode("utf-8")) > self.max_file_size_bytes:
            raise ToolError("Contenu trop volumineux.")
        path = self._resolve(relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return str(path.relative_to(self.sandbox_dir))

    def list_dir(self, relative_path: str = ".") -> list[str]:
        path = self._resolve(relative_path)
        if not path.exists():
            raise ToolError(f"Répertoire introuvable : {relative_path}")
        return sorted(p.name for p in path.iterdir())


class ShellTool:
    """
    Exécution de commandes strictement sandboxée :
    - liste blanche de binaires autorisés
    - aucun shell=True (pas d'interprétation de métacaractères)
    - rejet de motifs dangereux
    - timeout obligatoire
    """

    def __init__(self, allowed_commands: list[str], timeout_seconds: int = 15, enabled: bool = True):
        self.allowed_commands = set(allowed_commands)
        self.timeout_seconds = timeout_seconds
        self.enabled = enabled

    def run(self, command: str) -> dict[str, Any]:
        if not self.enabled:
            raise ToolError("L'exécution de commandes est désactivée dans la configuration.")

        for pattern in _DANGEROUS_PATTERNS:
            if re.search(pattern, command):
                raise ToolError(f"Commande refusée (motif dangereux détecté : {pattern}).")

        try:
            parts = shlex.split(command)
        except ValueError as exc:
            raise ToolError(f"Commande invalide : {exc}") from exc

        if not parts:
            raise ToolError("Commande vide.")

        binary = parts[0]
        if binary not in self.allowed_commands:
            raise ToolError(f"Commande non autorisée : {binary}. Autorisées : {sorted(self.allowed_commands)}")

        try:
            result = subprocess.run(
                parts,
                shell=False,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
            )
            return {
                "returncode": result.returncode,
                "stdout": result.stdout[:10000],
                "stderr": result.stderr[:10000],
            }
        except subprocess.TimeoutExpired as exc:
            raise ToolError("Timeout dépassé lors de l'exécution de la commande.") from exc


class ToolRegistry:
    """Regroupe tous les outils disponibles pour l'agent."""

    def __init__(self, config: dict):
        http_cfg = config.get("tools", {}).get("http", {})
        fs_cfg = config.get("tools", {}).get("filesystem", {})
        shell_cfg = config.get("tools", {}).get("shell", {})

        self.http = HttpTool(
            timeout_seconds=http_cfg.get("timeout_seconds", 10),
            allowed_domains=http_cfg.get("allowed_domains", []),
        )
        self.fs = FileSystemTool(
            sandbox_dir=fs_cfg.get("sandbox_dir", "workspace"),
            max_file_size_mb=fs_cfg.get("max_file_size_mb", 5),
        )
        self.shell = ShellTool(
            allowed_commands=shell_cfg.get("allowed_commands", []),
            timeout_seconds=shell_cfg.get("timeout_seconds", 15),
            enabled=shell_cfg.get("enabled", False),
        )

    def as_dict(self) -> dict[str, Any]:
        return {"http": self.http, "fs": self.fs, "shell": self.shell}
