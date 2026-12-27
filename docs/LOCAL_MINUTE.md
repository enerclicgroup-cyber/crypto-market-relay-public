# Collecteur local à la minute (observation uniquement)

Sur le Mac déjà configuré avec Python 3.11+ et GitHub CLI (`gh`), depuis le
clone du dépôt (branche main à jour), ouvrir le Terminal/Codex:

```bash
git pull --ff-only
python3 -B -m unittest -v test_local_minute
python3 -B local_minute.py
```

Le dernier ordre **ne publie rien**, vérifie une collecte réelle et affiche les
sources/erreurs. Authentification GitHub: `gh auth status`. Si l'accès est absent,
utiliser le flux officiel `gh auth login` sur ton Mac; ne jamais communiquer
de jeton dans le chat. La publication utilise l'identité GitHub authentifiée
`enerclicgroup-cyber`. Aucun compte de trading ni clé API de marché.

Pour une session active, en laissant le Mac allumé, connecté au réseau, et en
gardant cette fenêtre ouverte:

```bash
caffeinate -i python3 -u -B local_minute.py --loop --publish
```

Ctrl-C arrête le collecteur. Le Mac doit rester éveillé; fermer le capot peut
interrompre le service. Ne pas configurer un lancement au démarrage sans
demande. La boucle ne rattrape jamais les minutes manquées et s'arrête à
l'échéance existante de config.json (nouvelle session : récupérer main à jour).
Les workflows cloud existants restent autonomes.

## Fonctionnement

- BTC/EUR, ETH/EUR, SOL/EUR; limite volontaire pour ne pas saturer les API.
  Bitstamp OHLC à la minute, Kraken OHLC en secours par paire. Séries de
  60 minutes closes, timestamps UTC, contrôles qualité, volume, absence de trous,
  fraîcheur maximale 90 secondes. Une tentative par source. La collecte
  échouée est enregistrée, pas de signal rétroactif.
- Filtre expérimental: dépassement du plus haut des 20 minutes précédentes,
  volume au moins 2 fois leur médiane, progression sur 5 minutes d'au moins
  0,30 %, progression positive sur 59 minutes. Vérification du spread, profondeur
  et dernière transaction sur la même place. Le carnet Kraken REST n'a pas
  d'horodatage global: les niveaux sont contrôlés, mais la fraîcheur globale
  n'est pas certifiée. Aucune donnée n'est admissible pour une exécution à elle seule.
- Les signaux et bougies sont enregistrés localement dans
  `~/Library/Application Support/MarketMinuteRelay/minute.sqlite3`; les
  données minute/cycle sont conservées 14 jours. Ne jamais déposer ce fichier
  ou d'autres fichiers personnels sur GitHub.
- Publication **uniquement** avec `--publish` sous forme de commentaire JSON
  sur [PR brouillon n°11](https://github.com/enerclicgroup-cyber/crypto-market-relay-public/pull/11).
  Une alerte maximum par passage, intervalle minimum 30 minutes, au maximum
  3 tentatives par jour de Paris (échecs comptés), identifiants uniques et
  réservation persistante avant envoi. Un échec ambigu n'est pas renvoyé.
  Les données publiées sont des prix, volumes, dates et indicateurs publics
  uniquement. Le dépôt étant public, ces commentaires sont publics.
- Le canal n'est pas fusionné dans main. Aucun changement de portefeuille,
  de risque ou de calendrier du moteur. Une alerte n'est pas un ordre et
  ne constitue pas un signal validé. Seul engine.py crée les décisions/transactions.
- Python, SQLite et les API de marché publiques ne sollicitent aucun modèle IA.
  Le connecteur GitHub permet un éventuel déclenchement événementiel ChatGPT
  sur commentaire; ce déclenchement consomme du quota IA et sa livraison
  doit être vérifiée séparément. La tâche de suivi horaire existante reste inchangée.
  Aucun accès direct au Mac ni garantie de fonctionnement continu.

Documentation fournisseurs: [Bitstamp](https://www.bitstamp.net/api/),
[Kraken OHLC](https://docs.kraken.com/exchange/guides/general/historical-data),
[Kraken Depth](https://docs.kraken.com/api-reference/market-data/get-order-book),
[gh pr comment](https://cli.github.com/manual/gh_pr_comment).
