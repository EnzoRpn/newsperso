# Tutoriel pas à pas — installer newsperso sur votre PC Linux

Objectif : en ~20 minutes, avoir une newsletter mondiale quotidienne à 7 h,
générée localement, accessible sur `http://localhost:8420`.

Trois chemins possibles, choisissez **un** :

| Chemin | Pour qui | Effort |
| --- | --- | --- |
| **A. Docker Compose** | le plus simple, tout est isolé | ⭐ |
| **B. CasaOS** | vous gérez déjà vos apps avec CasaOS | ⭐ |
| **C. Bare-metal** (venv + systemd) | pas de Docker, contrôle total | ⭐⭐ |

Dans tous les cas, l'**étape 1 installe Ollama** (le moteur du modèle local) :
si vous passez par Docker ou CasaOS, Ollama tournera dans un conteneur —
rien à installer sur le système. En bare-metal, on l'installe nativement.

---

## Étape 0 — Vérifier les prérequis

```bash
# ~8 Go de RAM disponibles (le modèle mistral quantisé Q4 en utilise 4-6)
free -h

# ~10 Go de disque libre (modèle + base de données)
df -h ~
```

Vérifiez que le port 8420 est libre :

```bash
ss -tlnp | grep 8420   # aucune sortie = port libre
```

---

## Chemin A — Docker Compose (recommandé)

### A1. Installer Docker (si nécessaire)

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER
newgrp docker        # ou déconnectez/reconnectez-vous
docker run --rm hello-world   # doit afficher « Hello from Docker! »
```

### A2. Récupérer et lancer l'application

```bash
git clone https://github.com/EnzoRpn/newsperso.git
cd newsperso
cp .env.example .env
docker compose up -d --build   # démarre l'application + Ollama
```

### A3. Télécharger le modèle (une seule fois, ~4 Go)

```bash
docker compose exec ollama ollama pull mistral
```

Vérification :

```bash
docker compose exec ollama ollama list   # « mistral:latest » doit apparaître
```

Passez à l'**étape 3**.

---

## Chemin B — CasaOS

### B1. Ollama : rien à installer sur le PC

Le compose de l'appli embarque Ollama dans un second conteneur.

### B2. Installer newsperso

Dans l'interface CasaOS : **Apps** → **Install custom app** (le « + ») →
unglet **GitHub** → renseignez `https://github.com/EnzoRpn/newsperso`
(branche `main`) → nommez l'app `newsperso` → installez.

CasaOS clone le dépôt, construit l'image puis démarre les deux conteneurs
(`newsperso` et `newsperso-ollama`) — le `docker-compose.yml` racine les
lance ensemble.

*Alternative sans GitHub : onglet **Docker Compose** et collez le contenu de
`docker-compose.casaos.yml`.*

### B3. Télécharger le modèle (une seule fois)

Depuis un terminal du PC :

```bash
docker exec -it newsperso-ollama ollama pull mistral
```

Passez à l'**étape 3**.

> **Astuce CasaOS** : si vous préférez gérer Ollama comme une appli séparée,
> installez « Ollama » depuis l'app store CasaOS, puis remplacez dans le
> compose la variable `OLLAMA_URL` par `http://<IP-du-PC>:11434` et
> supprimez le service `ollama` du fichier.

---

## Chemin C — Bare-metal (sans Docker)

### C1. Installer Ollama nativement

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

Le script installe le service systemd et le démarre. Vérifications :

```bash
systemctl status ollama      # « active (running) »
ollama pull mistral          # ~4 Go, une seule fois
ollama list                  # « mistral:latest » doit apparaître
```

### C2. Installer l'application

```bash
git clone https://github.com/EnzoRpn/newsperso.git
cd newsperso
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
# Dans .env : OLLAMA_URL=http://localhost:11434
mkdir -p data
```

### C3. Lancer

```bash
cd backend
DATA_DIR=../data ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8420
```

### C4. Démarrage automatique (systemd)

Créez `/etc/systemd/system/newsperso.service` (adaptez les chemins et
votre utilisateur) :

```ini
[Unit]
Description=newsperso — newsletter mondiale quotidienne
After=network-online.target ollama.service

[Service]
User=votre-utilisateur
WorkingDirectory=/opt/newsperso/backend
EnvironmentFile=/opt/newsperso/.env
Environment=DATA_DIR=/opt/newsperso/data
ExecStart=/opt/newsperso/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8420
Restart=on-failure
RestartSec=15

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now newsperso
systemctl status newsperso
```

---

## Étape 3 — Vérifier que tout fonctionne

1. Ouvrez **http://localhost:8420** (depuis le PC) ou
   **http://IP-du-PC:8420** (depuis un autre appareil du réseau).
2. La **pastille de statut** en haut à gauche doit passer au vert :
   « Prochaine édition : … ». Si elle est rouge avec « LLM indisponible » :
   - « Ollama injoignable » → Ollama n'est pas démarré, ou `OLLAMA_URL`
     est faux (conteneur : `http://ollama:11434` ; natif :
     `http://localhost:11434`) ;
   - « modèle absent d'Ollama » → relancez `ollama pull mistral`.
3. La première édition est générée automatiquement au démarrage
   (1 à 3 minutes). Sinon, cliquez sur **Générer maintenant**.
4. Testez la recherche dans la barre latérale (ex. « BCE »).

---

## La synthèse : Ollama, Mistral, ou sans IA

Trois moteurs de rédaction sont possibles pour l'édition quotidienne :

1. **Ollama (100 % local)** — réglage par défaut. Si le modèle boucle ou échoue
   systématiquement, préférez `llama3.2:3b` à `qwen2.5:3b` :
   ```bash
   sudo docker exec -it newsperso-ollama-1 ollama pull llama3.2:3b
   echo 'OLLAMA_MODEL=llama3.2:3b' | sudo tee -a .env
   sudo docker compose up -d
   ```
2. **Mistral (clé gratuite)** — qualité de rédaction nettement supérieure, sans
   GPU : créez une clé sur [console.mistral.ai](https://console.mistral.ai)
   (offre gratuite « La Plateforme »), puis :
   ```bash
   echo 'LLM_PROVIDER=mistral' | sudo tee -a .env
   echo 'MISTRAL_API_KEY=votre-cle' | sudo tee -a .env
   sudo docker compose up -d
   ```
3. **Sans IA (secours automatique)** — activé par défaut (`LLM_FALLBACK=true`) :
   si le moteur choisi échoue, l'édition est produite quand même en mode
   « extraction » : titres et résumés repris mot pour mot des dépêches sources,
   rien d'inventé, sources cliquables. Pour désactiver : `LLM_FALLBACK=false`.

Dans tous les cas, le **terminal** (ruban, marchés en direct, calendrier
économique, fil catégorisé) fonctionne sans aucun LLM.

## Les nouvelles vues et raccourcis

- **Ctrl+K** : palette de commandes — tapez « cpi », « bce », « cac »… pour retrouver
  une info du fil, un indicateur, une édition archivée, ou lancer une action
  (générer, vue terminal, mode papier, export). ↑↓ naviguer, Entrée ouvrir.
- **📰 Mode papier** (bouton en haut à droite) : thème crème/serif pour relire
  les éditions comme un journal. Re-cliquez pour revenir au thème terminal.
- **▶ Écouter le briefing** (bouton dans l'édition) : lecture vocale du titre et de
  l'essentiel via la synthèse du navigateur. Re-cliquez pour arrêter.
- **📖 Lecture plein écran** (dans un article détaillé) : vue immersive ; un QR code
  généré localement permet d'ouvrir la source sur votre téléphone.
- **Mur de tuiles** : glissez-déposez les cartes de « Marchés en direct » pour les
  réordonner — la disposition est mémorisée dans votre navigateur.
- **🖨 Ouvrir en PDF** (bouton dans l'édition) : ouvre la version presse dans un
  nouvel onglet. Dans cette vue, `Ctrl+P` → « Destination : Enregistrer au format
  PDF » pour archiver ou imprimer l'édition.
- **Rapport d'erreur copiable** : cliquez sur une ligne du panneau rouge — un
  pop-up affiche le code court, la date et le message complet, avec un bouton
  **« Copier le rapport »**. Collez le rapport tel quel à l'assistance pour un
  diagnostic rapide.

## Notifications sur le téléphone (ntfy, optionnel)

L'appli peut vous prévenir sur votre téléphone quand l'édition échoue ou
quand une échéance économique majeure (impact « High ») approche, via
[ntfy](https://ntfy.sh) — gratuit, sans compte, auto-hébergeable :

1. Installez l'application **ntfy** (Android/iOS) et abonnez-vous à un topic
   au nom secret, par exemple `newsperso-enzo-4f8a2` (le nom DU topic EST le
   mot de passe : ne le partagez pas).
2. Ajoutez dans le `.env` du dossier de l'appli :
   ```bash
   echo 'NTFY_URL=https://ntfy.sh/newsperso-enzo-4f8a2' | sudo tee -a .env
   sudo docker compose up -d
   ```
3. Optionnel : `NTFY_EVENT_MINUTES=30` (prévenir 30 min avant l'échéance,
   5-240 acceptés) et `NTFY_TOKEN=…` si votre serveur ntfy est protégé.

Sans `NTFY_URL`, aucune notification n'est envoyée et rien d'autre ne change.

## Rétention des éditions (optionnel)

Par défaut toutes les éditions sont conservées. Pour purger automatiquement
les plus anciennes chaque nuit à 4 h 30 :

```bash
echo 'RETENTION_DAYS=90' | sudo tee -a .env
sudo docker compose up -d
```

`RETENTION_DAYS=0` (défaut) conserve tout.

## Accès protégé par mot de passe (optionnel)

Par défaut l'appli est accessible sans mot de passe sur votre réseau local. Pour
exiger un mot de passe (interface + flux RSS) :

```bash
echo 'APP_PASSWORD=mon-mot-de-passe' | sudo tee -a .env
sudo docker compose up -d
```

Un écran de connexion s'affiche ; le cookie dure 30 jours. Pour revenir en accès
libre, supprimez la ligne du `.env` et relancez `sudo docker compose up -d`.

## Flux RSS de sortie

Les 10 dernières éditions sont publiées en RSS 2.0 sur
`http://votre-machine:8420/feed.xml` — ajoutez cette adresse à votre lecteur de
flux (le flux respecte la protection par mot de passe si `APP_PASSWORD` est défini).

## Briefing vocal de qualité (Piper, optionnel)

Le bouton « ▶ Écouter le briefing » utilise par défaut la voix du navigateur.
Sous Linux cette voix (espeak) est souvent robotique et difficile à comprendre.
Pour une voix neuronale naturelle, **100 % locale**, installez Piper :

1. **Activez l'installation** dans le `.env` du dossier de l'appli :

   ```bash
   echo 'INSTALL_PIPER=true' | sudo tee -a .env
   sudo docker compose up -d --build
   ```

2. **Téléchargez une voix française** (2 fichiers, ~60 Mo) dans le dossier
   `data/piper/` de l'appli :

   ```bash
   mkdir -p /DATA/AppData/newsperso/data/piper && cd /DATA/AppData/newsperso/data/piper
   curl -LO https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/siwis/medium/fr_FR-siwis-medium.onnx
   curl -LO https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/siwis/medium/fr_FR-siwis-medium.onnx.json
   ```

   Autres voix : [rhasspy/piper-voices · fr_FR](https://huggingface.co/rhasspy/piper-voices/tree/main/fr/fr_FR)
   (siwis est la plus naturelle ; `tom`, `upmc` et `mls` sont des alternatives).

3. **Déclarez la voix** dans le `.env` puis relancez :

   ```bash
   echo 'PIPER_VOICE=/data/piper/fr_FR-siwis-medium.onnx' | sudo tee -a .env
   sudo docker compose up -d --build
   ```

Le briefing est ensuite généré localement en WAV et **mis en cache** (une
synthèse par édition). Si Piper échoue, le bouton retombe automatiquement sur
la voix du navigateur **et un bandeau vous l'indique avec la raison**. Pour
revenir en arrière : passez `INSTALL_PIPER=false` et videz `PIPER_VOICE` dans
le `.env`.

### Vérifier que Piper est bien actif

Si la voix reste robotique, c'est que Piper n'est pas actif. Vérifiez :

```bash
cd /DATA/AppData/newsperso

# 1) Piper est-il installé dans le conteneur ? (réponse attendue : /usr/local/bin/piper)
docker compose exec newsperso which piper

# 2) PIPER_VOICE est-il dans le .env ? (réponse attendue : PIPER_VOICE=/data/piper/…)
grep PIPER_VOICE .env

# 3) Le fichier modèle existe-t-il ? (réponse attendue : les 2 fichiers listés)
ls -l data/piper/

# 4) Version du code dans le conteneur + état Piper (un seul coup d'œil)
curl -s http://localhost:8420/api/status | python3 -c "import json,sys; s=json.load(sys.stdin); print('version', s.get('version'), '| tts', s.get('tts'))"

# 5) L'endpoint répond-il 200 ? (id=1 : adaptez à une édition existante)
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8420/api/editions/1/tts
```

Lecture rapide des résultats :

- **version affichée = ancienne** (ou `version` absent de la réponse) → le
  conteneur tourne sur la vieille image : `sudo git pull && sudo docker compose
  up -d --build` (le `--build` est obligatoire), puis Ctrl+Shift+R.
- **tts configured=false** → `INSTALL_PIPER=true` et `PIPER_VOICE=…` doivent
  figurer dans le `.env` avant le rebuild.
- **version à jour + tts configured=true + curl 404** → vérifiez l'ID de
  l'édition (`Édition introuvable` = mauvais ID, `Not Found` = vieille image).

Pièges fréquents :

- **`docker compose up -d` sans `--build`** : Piper n'est pas ajouté à l'image.
  Utilisez toujours `--build` après avoir mis `INSTALL_PIPER=true`.
- **Chemin du modèle** : dans le `.env`, le chemin doit être celui du
  **conteneur** (`/data/piper/…`), pas celui de l'hôte (`/DATA/AppData/…/data/piper/…`).
- **Édition sans `id=1`** : testez le curl avec l'ID d'une édition réelle
  (visible dans la colonne de gauche, ou `curl -s localhost:8420/api/editions | head`).

## Dépannage rapide

Chaque erreur du panneau rouge porte un **code court** (ex. `HTTP-502`,
`LLM-ERR`, `NET-TIMEOUT`, `NET-UNREACH`, `DB-ERR`, `RUNTIME`). **Cliquez sur la
ligne d'erreur** : un pop-up s'ouvre avec le rapport complet et un bouton
« Copier le rapport » — collez-le tel quel. Le copier-coller du code seul
fonctionne aussi (clic sur le code) :

| Code | Signification | Piste |
| --- | --- | --- |
| `HTTP-4xx/5xx` | un serveur distant a répondu une erreur HTTP | voir le message à côté (quel site) ; 5xx = le site a un problème, réessayez plus tard |
| `NET-UNREACH` | connexion impossible (refusée/DNS) | vérifiez Internet ou l'URL (`OLLAMA_URL`) |
| `NET-TIMEOUT` | délai dépassé | site lent ; réessayez |
| `LLM-ERR` | le moteur de synthèse a échoué (ex. boucle de tokens) | changez de modèle ou laissez le mode secours |
| `LLM-AUTH` | clé API refusée | vérifiez `MISTRAL_API_KEY` |
| `DB-ERR` | erreur de base de données | vérifiez les permissions sur `data/newsperso.db` |
| `RUNTIME` | erreur applicative (ex. aucun flux exploitable) | voir le message détaillé |

| Symptôme | Cause probable | Solution |
| --- | --- | --- |
| Port 8420 occupé | autre service | changez `PORT` (bare-metal) ou le mappage `8420:8420` du compose |
| « Ollama injoignable » | Ollama arrêté / mauvaise URL | `systemctl status ollama` ou vérifiez `OLLAMA_URL` |
| « modèle absent » | modèle non téléchargé | `ollama pull mistral` |
| Édition jamais générée | regardez les logs | `docker logs newsperso` ou `journalctl -u newsperso -f` |
| Génération lente au 1er essai | modèle chargé en RAM à froid | normal (1-3 min), les suivantes sont rapides |
| Erreur 500 à `/api/chat`, `signal: killed` dans `docker logs newsperso-ollama` | RAM insuffisante pour charger le modèle (OOM) | ajoutez du swap, ou passez à un modèle plus léger : `docker exec -it newsperso-ollama ollama pull qwen2.5:3b` puis `OLLAMA_MODEL=qwen2.5:3b` (fichier `.env` du dossier compose, ou variable dans CasaOS) et `docker compose up -d` |
| « token repeat limit reached » | le modèle a bouclé sur un token | l'appli réessaie seule avec des options anti-boucle renforcées (température 0,6, repeat_penalty 1,5) ; si cela se répète à chaque génération, changez de modèle : `docker exec -it newsperso-ollama ollama pull llama3.2:3b` puis `OLLAMA_MODEL=llama3.2:3b` dans le `.env` du dossier compose et `docker compose up -d` — ou baissez `MAX_ITEMS` |
| Flux RSS vides | réseau/proxy | l'appli réessaie à la prochaine génération |

## Sauvegarde

Tout l'état tient dans un seul fichier : `data/newsperso.db`
(ou `/DATA/AppData/newsperso/.../data/` avec CasaOS). Copiez-le, c'est tout.

## Désinstallation

```bash
docker compose down                # Docker (arrête l'appli et Ollama)
# ou : suppression de l'app dans CasaOS
# données : supprimez le dossier data/ et le volume ollama_models
```
