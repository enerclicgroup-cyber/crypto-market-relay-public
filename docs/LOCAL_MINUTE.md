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

- BTC/EUR, ETH/EUR, SOL/EUR et candidats EUR dynamiques (voir couverture étendue ci-dessous).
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

## Couverture étendue — scanner large

Le mode par défaut collecte en lots **tous les tickers spot publiquement
disponibles** sur Bitstamp et Kraken (EUR, USD et autres devises de cotation en
contexte). Un seul appel de tickers par place et par minute; métadonnées Kraken
actualisées toutes les heures. Il calcule spread, volume dans la devise de
cotation, variation de la journée (Kraken: depuis l'ouverture UTC, Bitstamp:
24h), et variation entre observations consécutives quand possible. Aucun taux
de change n'est supposé, aucun prix d'exécution n'est déduit. Les horodatages
des tickers Kraken ne sont pas fournis; ces snapshots ne sont donc pas des ticks
frais certifiés. Les timestamps Bitstamp sont des timestamps de snapshot, pas
des preuves de date de dernière transaction. Les marchés non spot, invalides,
ou périmés n'autorisent aucune décision d'exécution.

Le filtre approfondi examine désormais jusqu'à 12 actifs EUR par passage:
BTC, ETH, SOL puis candidats classés et rotation. Les 60 bougies closes,
volumes et contrôles existants restent nécessaires; les paires non EUR ne
servent que de contexte. Le scanner large conserve deux heures de snapshots
détaillés (pour limiter le disque), compteurs de couverture et diagnostics
14 jours. `--focus-only` conserve le petit test à trois marchés et sans traders.
La cadence est visée, pas garantie: aucune lecture rétroactive lors d'un retard,
d'une panne réseau ou d'un Mac en veille.

### Traders publics

Une fois par heure, lecture du classement Hyperliquid et métadonnées spot.
Évaluation de tous les comptes renvoyés; jusqu'à 100 comptes distincts
retenus selon P&L positif 7j/30j, rendement positif, taille du compte et activité
(minimum déclaré de 10 000). Sélection intercalée par P&L, ROI et capital.
Pas de label de « meilleur trader » certifié: P&L peut inclure des dérivés
ou levier, et classement non officiel/non daté. À chaque minute, trois comptes
prioritaires et cinq en rotation (100 comptes parcourus en environ 20 minutes
si aucune interruption). Maximum de huit lectures d'historique de transactions
par minute, compatible avec le plafond documenté de poids 1200/minute
(même 2000 résultats par réponse); réserve pour métadonnées et autres appels.
Fenêtre de lecture limitée à 30 minutes, aucune relecture rétroactive après
une lacune, seules transactions spot identifiées, dedup par adresse/hash/tid.
Le plafond de 30 fills affichés par compte est conservé et les échantillons
tronqués signalés. Si l'API renvoie 429, pause locale de cinq minutes.
Ne jamais copier ni présenter ces observations comme des décisions du moteur.
Aucun coût IA pour scanner les marchés ou les comptes. Le plafond de trois
**alertes GitHub** par jour reste distinct de la couverture, et le déclencheur
IA par événement n'a pas été validé par ChatGPT.
[Limites API Hyperliquid](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits).
