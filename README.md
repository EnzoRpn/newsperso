# newsperso 📰 — L'Observatoire du monde

**Newsletter quotidienne d'actualité mondiale, 100 % locale, auto-hébergée sur votre PC Linux.**

> **Refonte « L'Observatoire »** : interface en encre profonde posée sur une
> **aurore animée** dont la teinte suit le soleil (aube dorée → jour bleu →
> crépuscule violet → nuit indigo), voile stellaire, panneaux de verre,
> horloge vivante à la seconde, chiffres de marchés qui « roulent » vers leur
> valeur, sections qui se révèlent au défilement, scrollbar et sélection
> personnalisées. Trois ambiances : **Observatoire** (sombre), **Terminal**
> (salle de marché néon) et **Papier** (journal crème) — le tout 100 % local,
> sans police ni ressource externe, et respectueux de
> `prefers-reduced-motion`.

Chaque matin (7 h Europe/Paris par défaut), newsperso :

1. **collecte** les dépêches du jour via des flux RSS publics — Le Monde, Le Figaro, La Tribune, The Guardian, BBC News, Al Jazeera, CBC News, Nikkei Asia, Buenos Aires Times, RFI Afrique, ABC News (personnalisables) ;
2. **sélectionne et synthétise** les informations les plus importantes grâce à un LLM (Ollama en local, ou l'API Mistral si vous préférez) : déduplication, classement par thème (Économie, Géopolitique & diplomatie, Conflits & sécurité, Société, Science/tech/climat), résumés de 2-3 phrases, classement par zone géographique (France, Europe, Afrique, Asie, Océanie, Amériques, Monde) ;
3. **ajoute un encadré pédagogique** « Pour comprendre » : un concept ou enjeu du jour expliqué simplement ;
4. **publie l'édition** dans une interface web soignée, avec archives complètes, recherche visuelle par édition et export Markdown.

Chaque information cite sa **source avec un lien vers l'article d'origine**.

Aucune donnée ne sort de votre machine (mode Ollama) : ni vos lectures, ni vos archives.

---

## Installation rapide (Docker, recommandé)

```bash
git clone https://github.com/EnzoRpn/newsperso.git
cd newsperso
cp .env.example .env

docker compose up -d --build   # démarre l'application + le modèle local Ollama

# 2) Télécharger le modèle (une seule fois, ~4 Go)
docker compose exec ollama ollama pull mistral
```

Ouvrez **http://localhost:8420** : la première édition est générée au démarrage, puis chaque matin à 7 h.

> Votre RAM est le seul garde-fou : le modèle `mistral` en version quantisée Q4 consomme ~4-6 Go. Avec 8 Go de RAM réservables, c'est confortable. Pour une meilleure qualité rédactionnelle, `ollama pull mistral-small` (~14 Go) si vous avez la marge.

### Avec Ollama déjà installé sur la machine hôte

```bash
# dans .env : OLLAMA_URL=http://localhost:11434
docker compose up -d --build newsperso   # démarre l'appli sans le conteneur Ollama
```

### Avec l'API Mistral au lieu d'Ollama

Dans `.env` :

```
LLM_PROVIDER=mistral
MISTRAL_API_KEY=votre-clé
```

Puis `docker compose up -d --build newsperso` (pas besoin du conteneur Ollama).

### Avec CasaOS

**Apps → Install custom app → onglet GitHub** : renseignez l'URL de ce dépôt —
le `docker-compose.yml` démarre l'appli et Ollama ensemble. Téléchargez ensuite
le modèle : `docker exec -it newsperso-ollama ollama pull mistral`.

*Alternative : onglet **Docker Compose** en collant `docker-compose.casaos.yml`.*

> **Guide pas à pas complet** (installation d'Ollama incluse, dépannage,
> systemd, sauvegarde) : voir [TUTORIEL.md](TUTORIEL.md).

---

## Installation bare-metal (sans Docker)

```bash
git clone https://github.com/EnzoRpn/newsperso.git
cd newsperso
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt

cp .env.example .env   # adaptez OLLAMA_URL=http://localhost:11434
mkdir -p data

uvicorn app.main:app --host 0.0.0.0 --port 8420   # depuis backend/
```

Service systemd exemple (`/etc/systemd/system/newsperso.service`) :

```ini
[Unit]
Description=newsperso — newsletter mondiale quotidienne
After=network-online.target

[Service]
User=votre-utilisateur
WorkingDirectory=/opt/newsperso/backend
EnvironmentFile=/opt/newsperso/.env
Environment=DATA_DIR=/opt/newsperso/data
ExecStart=/opt/newsperso/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8420
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

---

## Configuration

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `LLM_PROVIDER` | `ollama` (local) ou `mistral` (API) | `ollama` |
| `OLLAMA_URL` | URL du serveur Ollama | `http://ollama:11434` |
| `OLLAMA_MODEL` | Modèle Ollama | `mistral` |
| `MISTRAL_API_KEY` | Clé API Mistral (si `LLM_PROVIDER=mistral`) | — |
| `MISTRAL_MODEL` | Modèle API Mistral | `mistral-medium-latest` |
| `NEWSLETTER_HOUR` / `NEWSLETTER_MINUTE` | Heure de parution | `7` / `0` |
| `NEWSLETTER_TIMEZONE` | Fuseau horaire | `Europe/Paris` |
| `MAX_ITEMS` | Nombre max d'informations par édition (3-20) | `10` |
| `DEDUPE_DAYS` | Anti-doublons : fenêtre (jours) des éditions déjà parues à exclure (0 = désactivé) | `2` |
| `NEWS_TOPICS` | Thèmes couverts, séparés par des virgules | Économie, Géopolitique & diplomatie, Conflits & sécurité, Politique, Société, Science, tech & climat, Culture & médias, Santé, Sport |
| `GENERATE_ON_STARTUP` | Générer au démarrage si l'édition du jour manque | `true` |
| `LLM_FALLBACK` | Si le moteur de synthèse est en échec, produire une édition extraite localement (sans IA, zéro invention) au lieu d'échouer | `true` |
| `NTFY_URL` | Topic ntfy pour les notifications téléphone (ex. `https://ntfy.sh/mon-topic-secret`) — vide = désactivé | — |
| `NTFY_TOKEN` | Jeton d'accès ntfy (si le topic est protégé) | — |
| `NTFY_EVENT_MINUTES` | Prévenir n minutes avant une échéance économique majeure (5-240) | `30` |
| `RETENTION_DAYS` | Purge quotidienne des éditions plus vieilles que N jours (0 = tout conserver) | `0` |
| `NEWS_FEEDS` | Flux personnalisés : `URL\|Média,URL\|Média` | Le Monde, Le Figaro, La Tribune, The Guardian, BBC News |
| `DATA_DIR` | Répertoire de données (base SQLite) | `/data` |

## Utilisation

- **Ruban continu (tape)** : bandeau défilant en haut de page avec les derniers titres
  de toutes les rédactions suivies + MarketWatch, rafraîchi automatiquement toutes les
  20 minutes — **sans passer par le LLM**, donc toujours alimenté. Pause au survol,
  titres cliquables vers la source.
- **Marchés en direct** : panneau auto-actualisé chaque minute (changes BCE, indices,
  matières premières) avec mini-graphiques d'historique — indépendant des éditions.
  **Cliquez sur une carte** pour ouvrir le graphique détaillé sur un mois (courbe,
  zone colorée, min/max, dates, source).
- **Horloge des places financières** : Paris, Londres, New York et Tokyo avec leur
  heure locale et leur statut de séance (point vert pulsant = OUVERT) calculé 100 %
  localement (fuseaux horaires du navigateur, week-ends gérés). Présente aussi dans
  la diapositive « horloge » du mode TV.
- **Alertes sonores de salle de marché** : bouton 🔊 en haut à droite — un bip
  (WebAudio, généré localement, aucun fichier) accompagne les franchissements de
  seuils de votre watchlist. Coupé par défaut, mémorisé d'une visite à l'autre.
- **Fil marchés & monde** : liste des derniers titres, source et ancienneté, sans synthèse.
  Des **onglets de catégorie** (Éco / Marchés / Géopolitique / Monde) filtrent le fil côté
  client ; chaque titre est classé automatiquement par mots-clés (FR + EN) à l'arrivée.
- **Échéances économiques** : calendrier de la semaine (décisions de banques centrales,
  inflation, emploi…) issu d'une source publique gratuite (ForexFactory), heures
  converties en heure de Paris, pastilles d'impact (rouge = fort, orange = moyen,
  gris = faible), consensus (prévision/valeur précédente) au survol. Actualisé avec le
  fil toutes les 20 minutes ; un échec du calendrier n'affecte jamais le reste.
- **Carte de l'actualité + radar du monde** : dans chaque édition, carte du monde stylisée dont les
  zones se colorent selon le nombre d'informations par région (infographie SVG locale,
  légende par zone, disque marquant la France), plus un **radar infographique** (boussole)
  montrant l'intensité de la couverture par zone — on voit où le monde bouge en un coup d'œil.
- **Frise du jour** : timeline horizontale des échéances économiques et des gros titres
  corroborés, positionnés à leur heure (heure de Paris), avec marqueur « maintenant ».
- **Comparateur d'éditions** : section « Ce qui a changé depuis hier » — nouveaux sujets
  surlignés en vert, suites de l'actualité de la veille distinguées automatiquement
  (similarité de titres, sans LLM).
- **Briefing audio** : bouton « ▶ Écouter le briefing » dans l'édition — lit le titre et
  l'essentiel à voix haute via la synthèse vocale du navigateur (100 % local, aucune clé).
- **Mode Focus + QR code** : après avoir ouvert un article détaillé, « 📖 Lecture plein
  écran » affiche une vue immersive serif ; un **QR code généré localement** (endpoint
  `/api/qr`, aucun service externe) permet d'ouvrir la source sur votre téléphone d'un scan.
- **Mode papier journal** : bouton « 📰 Mode papier » — thème crème, typographie serif,
  pour relire les éditions comme un vrai quotidien. Mémorisé d'une visite à l'autre.
- **Palette de commandes (Ctrl+K)** : recherche universelle au clavier — fil d'infos,
  indicateurs, éditions archivées et actions rapides (générer, vue terminal, mode papier,
  export). ↑↓ pour naviguer, Entrée pour ouvrir, Échap pour fermer.
- **Mur de tuiles réarrangeable** : glissez-déposez les cartes de « Marchés en direct »
  pour composer votre disposition ; l'ordre est mémorisé dans le navigateur.
- **Vue terminal** : bouton « 🖥 Vue terminal » en haut à droite — affichage plein
  écran façon salle de marché (colonne latérale masquée, ruban + marchés + fil +
  calendrier en grille dense). L'état est mémorisé d'une visite à l'autre.
- **Mode secours sans IA** : si le moteur de synthèse (Ollama/Mistral) est en échec,
  l'édition du jour est quand même produite en mode « extraction » — les titres et
  résumés sont repris mot pour mot des dépêches sources (zéro invention), avec une
  note explicative. Le reste du terminal (ruban, marchés, calendrier) fonctionne
  toujours sans LLM.
- **Échéances du jour** : bandeau en tête du terminal listant les événements économiques majeurs du jour (chips « HH:mm · Titre (pays) ») avec **compte à rebours** du prochain événement d'impact fort, mis à jour chaque minute. La section « Ce que le marché attend aujourd'hui » apparaît aussi en tête de chaque édition.
- **Corroboration multi-sources** : les titres repris par plusieurs rédactions sont détectés automatiquement (similarité sans LLM) et remontent en tête du fil avec un badge « ×N sources » ; l'édition de secours privilégie aussi les dépêches corroborées.
- **Notifications ntfy** (optionnel, gratuit, auto-hébergeable) : notification téléphone si l'édition du jour échoue, et 30 minutes (réglable) avant une échéance économique majeure. Désactivé par défaut — configurez `NTFY_URL`.
- **Recherche dans le fil** : champ de recherche au-dessus du fil marchés & monde (titre ou source, filtre instantané côté client).
- **Rétention** : avec `RETENTION_DAYS=90` par exemple, les éditions de plus de 90 jours sont purgées chaque nuit à 4 h 30 (0 = tout conserver).
- **Journal des erreurs avec code et rapport copiable** : les 5 dernières erreurs apparaissent dans le panneau rouge, chacune accompagnée d'un **code court** (`HTTP-502`, `LLM-ERR`, `NET-TIMEOUT`, `DB-ERR`…). **Cliquez sur une erreur** pour ouvrir un pop-up de rapport complet (code, date, message détaillé) avec un bouton **« Copier le rapport »** (et Ctrl+C) — collez-le tel quel pour le diagnostic.
- **Édition en PDF** : bouton **« 🖨 Ouvrir en PDF »** dans chaque édition — ouvre une version presse (en-tête journal, typographie optimisée) dans un nouvel onglet ; `Ctrl+P → « Enregistrer au format PDF »` pour l'archiver ou l'imprimer.
- **Température du monde** : en tête de page, un indice 0-100 (Calme → Attentif →
  Agité → Tendu) calculé **localement** en combinant échéances économiques majeures
  sous 24 h, signaux de tension dans le fil (mots-clés) et volatilité des marchés —
  la réponse en un coup d'œil à « alors, comment va le monde ? ». Accompagné d'une
  salutation contextuelle (Bonjour / Bonsoir) qui suit votre journée.
- **Ciel vivant** : aurores et étoiles réagissent discrètement à votre souris
  (parallaxe multi-couches) et une vignette donne de la profondeur — désactivé
  automatiquement si votre système préfère réduire les animations.
- **Liquid Glass** : les panneaux sont traités en verre liquide façon iOS 26 —
  flou profond + saturation, liseré lumineux sur les arêtes, reflet spéculaire qui
  **suit votre curseur** (réutilise la parallaxe), boutons capsule à rebond
  élastique. Suspendu en mode papier et à l'impression.
- **Globe 3D de l'actualité** : globe terrestre en rotation lente (canvas, projection
  orthographique, graticule) où chaque zone géographique s'allume d'un halo pulsant
  dimensionné au nombre d'informations de l'édition du jour. Survolez pour mettre en
  pause, cliquez sur un halo ou sur la légende pour filtrer l'édition sur cette zone.
- **Mode TV / écran de veille** : bouton « 📺 TV » (ou palette Ctrl+K) — rotation
  automatique toutes les 15 s de diapositives plein écran : horloge géante + titre de
  l'édition, marchés en direct, fil d'infos, échéances majeures. Idéal sur un écran
  secondaire. Échap pour quitter.
- **Mode récit** : bouton « 🎞 Mode récit » dans l'édition — un sujet à la fois,
  plein écran, avec barre de progression et navigation aux flèches ← → (Échap pour
  fermer). Aussi disponible dans la palette Ctrl+K.
- **Favoris « à lire plus tard »** : étoile ★ sur chaque titre du fil — les articles
  marqués sont conservés dans le navigateur (localStorage) et listés dans le panneau
  « ★ À lire plus tard » de la colonne de gauche.
- **Notifications navigateur** : activez-les via la palette Ctrl+K (« Activer les
  notifications navigateur ») — vous êtes prévenu quand une nouvelle édition est prête,
  et 30 minutes avant chaque échéance économique d'impact fort.
- **Alertes de seuil (watchlist)** : sous « Marchés en direct », choisissez un
  indicateur (CAC 40, EUR/USD, or…) et un seuil — vous êtes alerté (bandeau +
  notification) dès qu'il le franchit, une fois par jour maximum. Les règles sont
  conservées dans le navigateur.
- **Flux RSS de sortie** : `http://votre-machine:8420/feed.xml` — les 10 dernières
  éditions en RSS 2.0, à ajouter à votre lecteur de flux.
- **Accès protégé (optionnel)** : définissez `APP_PASSWORD` dans `.env` pour exiger un
  mot de passe (cookie 30 jours) sur l'interface et le flux RSS. Sans cette variable,
  l'accès reste ouvert comme avant.
- **Archives** : colonne de gauche, une entrée par jour ; cliquez pour relire.
- **Zones** : onglets au-dessus de l'édition pour filtrer France / Europe / Afrique / Asie / Océanie / Amériques / Monde, et une infographie de répartition par zone et par thème.
- **Thèmes** : une seconde rangée d'onglets (Économie, Géopolitique, Tech…) se combine avec les zones (ex. « France » + « Économie »).
- **Marchés & indicateurs** : panneau de données publiques relevées à la génération —
  changes EUR (Banque centrale européenne via Frankfurter), indices (CAC 40, S&P 500,
  Nasdaq 100, Dow Jones, Nikkei 225) et matières premières (or, WTI, Brent) via Stooq
  avec repli automatique sur Yahoo Finance ; chaque carte affiche la variation du jour.
  Aucune clé API, aucun service payant ; une source en échec est simplement ignorée.
- **Article détaillé** : cliquez sur le titre d'une information pour faire rédiger
  (localement) un article approfondi structuré (Les faits / Le contexte / Les enjeux /
  Ce qu'il faut surveiller) à partir de la dépêche source ; il est mis en cache et
  réaffiché instantanément ensuite.
- **Thèmes** : personnalisez les champs couverts avec `NEWS_TOPICS` (ex.
  `Économie,Géopolitique & diplomatie,Sport,Culture & médias`).
- **Générer maintenant** : relance une édition immédiate (remplace celle du jour).
- **Exporter** : chaque édition est téléchargeable en Markdown, ou imprimable en PDF (`🖨 Ouvrir en PDF` → `Ctrl+P`).
- **Sauvegarde** : tout l'état tient dans `data/newsperso.db` — copiez ce fichier, c'est tout.

## Développement

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt pytest pytest-asyncio
pytest          # depuis la racine du dépôt
```

Structure :

```
backend/
  app/
    config.py      # configuration (env + .env)
    feeds.py       # collecte RSS
    llm.py         # synthèse LLM (Ollama / Mistral)
    newsletter.py  # orchestration + rendu Markdown
    database.py    # stockage SQLite
    main.py        # API FastAPI + planificateur
    static/        # interface web (HTML/CSS/JS)
  tests/
```

## Roadmap idéale

- Recherche plein texte dans les archives
- Thème clair / personnalisation des couleurs
- Podcast audio de l'édition (TTS local)
- Envoi par e-mail en option (SMTP local)
