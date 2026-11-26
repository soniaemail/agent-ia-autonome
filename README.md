# Agent IA Autonome

Agent agentique modulaire capable d'exécuter des tâches de façon autonome, de conserver
son état entre les exécutions, d'interagir avec des API externes, et d'être exposé
comme service via une API REST.

## Architecture

```
agent-ia-autonome/
├── agent/
│   ├── core.py            # Boucle agentique : perception -> planification -> action -> feedback
│   ├── memory.py          # Mémoire persistante (JSON) + mémoire vectorielle (FAISS)
│   ├── tools.py            # Outils sandboxés : HTTP, fichiers, shell restreint
│   └── skills/
│       ├── web_search.py       # Recherche (API Wikipédia)
│       ├── text_analysis.py    # Analyse de texte (mots-clés, stats)
│       └── task_manager.py     # Gestion de tâches internes (CRUD)
├── api/
│   └── server.py           # API REST FastAPI (authentifiée par clé API)
├── config.yaml              # Configuration centrale de l'agent
├── run.py                   # Script de lancement (CLI : loop / api / submit)
├── scripts/
│   └── create_github_repo.py   # Crée le dépôt GitHub + push automatique
├── github/workflows/agent.yml  # Workflow GitHub Actions (déplacé en .github/ au push)
├── Dockerfile
├── requirements.txt
├── .env.example
└── .gitignore
```

## Boucle agentique

1. **Perception** : l'agent lit les tâches en attente dans la mémoire persistante.
2. **Planification** : il sélectionne la tâche prioritaire et le skill capable de la traiter.
3. **Action** : le skill s'exécute avec accès aux outils (HTTP, fichiers, shell restreint).
4. **Feedback** : le résultat est journalisé, la mémoire courte et la mémoire vectorielle
   sont mises à jour, et le statut de la tâche passe à `done` ou `failed`.

## Mémoire

- **Mémoire structurée** (`memory/state.json`) : tâches, historique court-terme, clé/valeur.
- **Mémoire vectorielle** (FAISS si disponible, sinon fallback par mots-clés) : permet à
  l'agent de retrouver des souvenirs pertinents via `recall(query)`.

## Outils (sandboxés)

| Outil       | Restriction principale                                                   |
|-------------|----------------------------------------------------------------------------|
| `http`      | Timeout obligatoire, liste blanche de domaines optionnelle                |
| `fs`        | Cantonné à un répertoire `workspace/`, taille de fichier limitée          |
| `shell`     | Liste blanche de binaires, `shell=False`, timeout, motifs dangereux bloqués |

Aucune commande shell arbitraire n'est jamais construite à partir d'une chaîne interpolée :
les commandes sont tokenisées (`shlex`) et exécutées sans interprétation shell.

## Installation locale

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # puis remplir les valeurs (jamais commiter .env)
```

## Utilisation

### Soumettre une tâche

```bash
python run.py submit --type text_analysis --payload '{"text": "Bonjour, ceci est un test."}'
```

### Exécuter la boucle agentique

```bash
python run.py loop --iterations 5
```

### Application web (Streamlit)

Une interface graphique permet de piloter l'agent sans ligne de commande :
créer des tâches, lancer la boucle agentique et voir chaque étape
(perception → planification → action → feedback), suivre les tâches et
interroger la mémoire.

```bash
streamlit run app.py
# Application disponible sur http://localhost:8501
```

Chaque visiteur a sa **propre mémoire** (`memory/sessions/<id>.json`), identifiée par
le paramètre `?session=` de l'URL et effacée après 24 h d'inactivité. Pour utiliser en
local la mémoire commune à la CLI (`run.py`) et à l'API REST, ajouter
`AGENT_SHARED_MEMORY=1` dans `.env`.

### Démarrer l'API REST

```bash
python run.py api
# API disponible sur http://localhost:8000
```

Endpoints principaux (header `X-API-Key` requis sauf `/status`) :

| Méthode | Endpoint              | Description                          |
|---------|------------------------|---------------------------------------|
| GET     | `/status`              | État général de l'agent               |
| POST    | `/tasks`               | Créer une tâche                       |
| GET     | `/tasks`               | Lister les tâches                     |
| PATCH   | `/tasks/{id}`          | Mettre à jour une tâche               |
| POST    | `/run`                 | Déclencher N itérations de la boucle  |
| POST    | `/memory/search`       | Recherche sémantique dans la mémoire  |
| GET     | `/memory/short-term`   | Historique court-terme                |

## Déploiement Docker

```bash
docker build -t agent-ia-autonome .
docker run -p 8000:8000 --env-file .env agent-ia-autonome
```

## Intégration GitHub

### 1. Générer un token GitHub minimal

Créer un **Personal Access Token (fine-grained)** avec, au minimum :
- Scope `Contents: Read and write` sur le dépôt cible (ou `repo` pour un token classique).
- Aucune autre permission n'est nécessaire pour ce script.

**Ne jamais coller le token en clair dans un fichier versionné.** Il doit être fourni
uniquement via la variable d'environnement `GITHUB_TOKEN`.

### 2. Configurer l'environnement

```bash
export GITHUB_TOKEN="ghp_votre_token"
export GITHUB_USERNAME="votre-nom-utilisateur"
export GITHUB_REPO_NAME="agent-ia-autonome"   # optionnel
```

### 3. Créer le dépôt et pousser le code

```bash
python scripts/create_github_repo.py --private
```

Ce script :
- crée le dépôt via l'API GitHub (`POST /user/repos`) ;
- copie `github/workflows/agent.yml` vers `.github/workflows/agent.yml` (emplacement
  requis pour que GitHub Actions détecte le workflow) ;
- initialise git si nécessaire, commit, et pousse sur `main`.

### 4. Secret GitHub Actions

Dans **Settings > Secrets and variables > Actions** du dépôt créé, ajouter :
- `API_KEY` : la même valeur que dans `.env`, si le workflow doit appeler l'API.

Le workflow `agent.yml` s'exécute manuellement (`workflow_dispatch`) ou toutes les
6 heures (`schedule`), et exécute `python run.py loop`.

## Sécurité — résumé

- Token GitHub lu exclusivement depuis `GITHUB_TOKEN` (variable d'environnement).
- API protégée par clé (`X-API-Key`), désactivable pour du dev local uniquement.
- Entrées API validées strictement via Pydantic.
- Aucune commande shell arbitraire : liste blanche + tokenisation + timeout.
- Accès fichiers cantonné à un répertoire sandbox, avec vérification anti-`../`.
- Aucune dépendance secrète n'est jamais journalisée.

## Étendre l'agent

Pour ajouter un skill :
1. Créer `agent/skills/mon_skill.py` héritant de `Skill` (voir `agent/core.py`).
2. Implémenter `can_handle(task)` et `run(task, memory, tools)`.
3. L'enregistrer dans la liste `skills` de `run.py` et `api/server.py`.
