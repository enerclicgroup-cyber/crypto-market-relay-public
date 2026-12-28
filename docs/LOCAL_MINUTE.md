# Collecteur local à la minute (observation uniquement)

Sur le Mac déjà configuré avec Python 3.11+ et GitHub CLI (`gh`), depuis le
clone du dépôt (branche main à jour), ouvrir le Terminal/Codex:

```bash
git pull --ff-only
python3 -B -m unittest -v test_local_minute
python3 -B local_minute.py
```

La dernière commande **ne publie rien**, vérifie une collecte réelle et affiche les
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
interrompre le service. Le mode service optionnel ci-dessous nécessite une installation explicite par le propriétaire. La boucle ne rattrape jamais les minutes manquées. Le 5 janvier 2027 à 15h49 Paris est un bilan intermédiaire; le service continue tant qu'il est actif, sauf arrêt explicite ou date de fin ultérieurement configurée. Récupérer main à jour avant relance.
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
- Publication d’**alertes de marché uniquement** avec `--publish` sous forme de commentaire JSON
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
  doit être vérifiée séparément. La tâche de suivi horaire existante lit également le statut de présence, sans nouvel appel IA par minute.
  Aucun accès direct au Mac ni garantie de fonctionnement continu.

Documentation fournisseurs: [Bitstamp](https://www.bitstamp.net/api/),
[Kraken OHLC](https://docs.kraken.com/exchange/guides/general/historical-data),
[Kraken Depth](https://docs.kraken.com/api-reference/market-data/get-order-book),
[gh pr comment](https://cli.github.com/manual/gh_pr_comment).

## Couverture étendue — scanner large

Le mode par défaut collecte en lots **tous les tickers spot publiquement
disponibles** sur Bitstamp, Kraken, OKX et Gate (EUR, USD et autres devises de cotation en
contexte). Un seul appel de tickers par place et par minute; métadonnées Kraken, OKX et Gate
actualisées toutes les heures. Il calcule spread, volume dans la devise de
cotation, variation de la journée (Kraken: depuis l'ouverture UTC, Bitstamp:
24h), et variation entre observations consécutives quand possible. Aucun taux
de change n'est supposé, aucun prix d'exécution n'est déduit. Les horodatages
des tickers Kraken ne sont pas fournis; ces snapshots ne sont donc pas des ticks
frais certifiés. Les timestamps Bitstamp sont des timestamps de snapshot, pas
des preuves de date de dernière transaction. Les snapshots OKX ont leur propre date; Gate ne fournit pas de date par ticker. Aucun n'est une preuve de fraîcheur du dernier échange. Les marchés non spot, invalides,
ou périmés n'autorisent aucune décision d'exécution.

Le filtre approfondi vise désormais un univers de **100 actifs EUR distincts par fenêtre de cinq minutes**, avec un maximum de 24 requêtes approfondies par passage (trois références fixes, 21 autres en rotation). Il gèle la liste au début de la fenêtre, vérifie à nouveau l'admissibilité de chaque actif avant lecture, et ne rattrape jamais les créneaux manqués. Les 100 ne sont pas garantis : moins de candidats, des erreurs ou une minute manquée réduisent la couverture réelle. Les compteurs de présence distinguent tentatives uniques et bougies valides sur cinq minutes.
BTC, ETH, SOL restent les références, puis candidats classés et rotation. Les 60 bougies closes,
volumes et contrôles existants restent nécessaires; les paires non EUR ne
servent que de contexte. Le scanner large conserve deux heures de snapshots
détaillés (pour limiter le disque), compteurs de couverture et diagnostics
14 jours. `--focus-only` conserve le petit test à trois marchés et sans traders.
La cadence est visée, pas garantie: aucune lecture rétroactive lors d'un retard,
d'une panne réseau ou d'un Mac en veille.

### Traders publics

Une fois par heure, lecture du classement Hyperliquid et métadonnées spot.
Évaluation de tous les comptes renvoyés; jusqu'à 200 comptes distincts
retenus selon P&L positif 7j/30j, rendement positif, taille du compte et activité
(minimum déclaré de 10 000). Sélection intercalée par P&L, ROI et capital.
Pas de label de « meilleur trader » certifié: P&L peut inclure des dérivés
ou levier, et classement non officiel/non daté. À chaque minute, trois comptes
prioritaires et cinq en rotation (200 comptes parcourus en environ 40 minutes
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

## Présence et bascule automatique

Le nouveau collecteur, en mode `--loop`, publie après un cycle terminé puis
au plus toutes les 5 minutes des métadonnées techniques minimales dans
[l'issue dédiée n°17](https://github.com/enerclicgroup-cyber/crypto-market-relay-public/issues/17).
Aucun prix, compte, chemin, identifiant de machine ni portefeuille n'y est transmis.
Il utilise GitHub CLI déjà autorisé, sans clé de trading ni jeton de modèle IA.
En cas de Ctrl-C, envoi d'un statut d'arrêt au mieux. Une extinction brutale,
mise en veille, coupure réseau ou crash empêchent l'envoi: la présence est
déclarée périmée après 12 minutes. Un heartbeat datant de moins de 12 minutes
et cohérent avec l'heure serveur GitHub confirme seulement le collecteur,
jamais l'état électrique de l'ordinateur. Pas de signal = cloud seul.
Le watchdog cloud vérifie ce statut lorsqu'il s'exécute, et le suivi ChatGPT
à sa reprise horaire. Le moteur cloud reste indépendant et continue
son calendrier existant, sans aucune mutation du registre par ce canal.

Si `gh` n'est pas disponible ou l'édition de l'issue est refusée,
le collecteur continue localement mais la présence n'est pas confirmée.
`--no-presence` désactive le signal. Une exécution de test sans `--loop`
ne publie aucun heartbeat. En cas d'arrêt, reprendre depuis le même dossier
et la même base SQLite, sans réinitialiser; pour installer cette mise à jour,
arrêter l'ancienne boucle, git pull --ff-only, puis relancer la commande
de session ci-dessus. L'utilisateur garde le contrôle du Mac.

## Test du 28/12/2026, 13h12 Paris

- 4 332 cotations lieu/pair (Bitstamp 213, Kraken 1 319, OKX 1 188,
  Gate 1 612), contre 1 532 sur Bitstamp/Kraken seuls au même passage (×2,83).
- 3 527 libellés de paires distincts contre 1 331 (×2,65).
  796 paires cotées en EUR, 1 401 snapshots datés. Les libellés ne
  garantissent pas l'identité des jetons entre places. Aucune conversion FX
  ni exécution sur les nouvelles places.
- 24 recherches EUR détaillées, 24 avec données valides à ce passage.
- 200 comptes dans la liste publique, 8 lectures sur 8 réussies au passage,
  aucune transaction spot trouvée. On conserve 8 appels/minute, pas de
  dépassement de quota. L'observation locale réelle peut être moins complète
  en cas de panne ou limite. Le test a été exécuté dans le cloud,
  pas sur le Mac, sans édition de l'issue.
- La recherche historique multifréquence cloud passe de 8 à 16 actifs.
  Le protocole fixe 8 actifs de comparaison « trois bougies » est conservé
  séparément pour garder son résultat comparable.

[OKX API](https://www.okx.com/docs-v5/en/) · [Gate API](https://www.gate.com/docs/developers/apiv4/en/spot/).

## Horizons de détention — simulation uniquement

Les nouvelles positions du moteur peuvent recevoir un délai de détention explicite,
sans modifier la taille, l'objectif initial (2R), les frais ni les plafonds. Le stop et le TP peuvent ensuite uniquement monter dans les conditions définies ci-dessous.
Le stop et le TP restent prioritaires, et une sortie exige une observation admissible.

- Très court terme : jusqu'à 6 h sur une cassure horaire confirmée par volume.
- Court terme : jusqu'à 48 h (politique de référence si les preuves manquent).
- Swing expérimental : jusqu'à 7 jours si score plein, tendance et momentum sur
  plusieurs unités concordent et si 96 h de bougies horaires sont continues.
- Deux semaines : jusqu'à 14 jours, si score plein, tendance concordante et au moins 14 jours de bougies horaires continues avec progression positive.
- Long terme expérimental : jusqu'à 30 jours, si au moins 28 jours de bougies continues avec tendance et progression positive sur 14 et 28 jours.
- Le 5 janvier est un bilan sans arrêt. Si une date de fin réelle est configurée plus tard, les nouvelles entrées sont bornées en conséquence. Aucune liquidation inventée ni réinitialisation.

Le choix de durée est expérimental, testé fonctionnellement, non validé
statistiquement. Le backtest de référence conserve les règles historiques;
les horizons plus longs nécessitent une nouvelle comparaison avant de prétendre
à une amélioration de performance. Un stop plus éloigné impose une taille plus
petite à risque constant ; il ne rend pas une position sûre. Les stops ne sont pas
garantis lors de gaps, et une détention plus longue ne garantit aucun bénéfice.

### Protection dynamique des gains
Avant le TP en vigueur, à un prix bid réellement vérifié situé à moins de 0,5R
du TP et au moins 1,5R au-dessus de l'entrée, un signal horaire récent
(score plein, hausse concordante des EMA, momentum positif, volume ≥ 1,5,
spread admissible) peut relever conjointement le SL et le TP. Au plus deux
relèvements de 1R du TP (maximum 4R); SL non décroissant, sous le bid, au moins
au seuil de rentabilité estimé net des coûts et à +0,5R. Si le TP précédent
est déjà atteint, appliquer la sortie prévue, pas d'extension rétroactive.
En absence de confirmation, conserver les protections. Les ajustements sont
journalisés avec preuve et heure; risque EUR initial réservé, aucune hausse
de quantité ni levier. Les prix de sortie et le gain ne sont pas garantis en
cas de gap ou liquidité insuffisante. Tests fonctionnels seulement, pas de
preuve statistique de surperformance.

## Réparation du 28/12/2026 — service Mac optionnel et secours

Depuis le **même clone**, arrêter d'abord l'ancienne session (Ctrl-C),
sans supprimer la base SQLite. Après intégration de cette mise à jour :

```bash
git pull --ff-only
python3 -B local_service.py install
python3 -B local_service.py status
```

Le service est un LaunchAgent de la session utilisateur macOS, pas un
daemon système. Il redémarre la boucle après un échec, même si le terminal
est fermé, et la relance à la connexion de l'utilisateur. Il n'installe
ni paquet ni compte et utilise Python 3.11+ et le GitHub CLI déjà configuré.
Il donne à launchd un PATH explicite pour Python et gh. Le processus garde
le Mac éveillé contre la veille d'inactivité tant que le collecteur tourne;
il ne dispense pas de laisser le capot ouvert, la machine alimentée et le
réseau disponible. Une extinction, déconnexion ou veille forcée interrompt
la recherche locale; le cloud reste indépendant.

Le superviseur vérifie les cycles réellement terminés (fichier local
collector-health.json). Après 12 minutes sans cycle complet, il arrête
le processus bloqué et demande son redémarrage. Le verrou existant et le
verrou superviseur empêchent les doubles boucles; l'historique SQLite reste
intact. Une perte d'authentification GitHub ne stoppe plus la recherche:
les alertes ne sont pas réservées avant une vérification d'authentification
réussie, réessayée au plus toutes les 5 minutes. Les heartbeats non confirmés
expirent comme auparavant. Le journal de service local est borné (3 × 1 Mo),
et aucun chemin local, jeton ou portefeuille ne part avec le heartbeat.

Le service vérifie également le moteur cloud au plus toutes les cinq minutes,
sans appel de modèle IA. En cas d'état et de watchdog anciens de plus de
15 minutes, vérification du dépôt public, de la branche et de la configuration,
de l’activation des workflows et de l’absence de jobs en file d’attente, du registre et du journal.
Sans preuve ou en cas d'arrêt explicite, refus. Le secours écrit seulement
ops/heartbeat.json, en conditionnant la mise à jour au SHA lu, avec le même
délai partagé de 45 minutes et une unique tentative après 90 minutes si le
signal précédent est resté sans run. Une tentative ambiguë est conservée
localement, non répétée immédiatement. Seul le watchdog cloud décide de
lancer le moteur ou la collecte. Le service n'exécute jamais engine.py comme
programme, ne change pas la stratégie, et n'écrit pas le portefeuille. Le
cron GitHub et la surveillance ChatGPT horaire restent inchangés. GitHub peut
retarder ou supprimer des runs sous charge; aucune cadence garantie.

`python3 -B local_service.py status` affiche le dernier cycle local,
le résultat du contrôle cloud et la présence réellement relue sur GitHub.
Si la présence reste non confirmée, vérifier `gh auth status` sur le Mac.
Ne jamais envoyer les secrets. Ce programme ne prouve pas l'état électrique
du Mac. Arrêt volontaire et désinstallation (historique préservé) :

```bash
python3 -B local_service.py uninstall
```

Pour une mise à jour ultérieure, désinstaller/arrêter, git pull --ff-only,
réinstaller. Pas de mise à jour automatique du code. L'exécution sur Linux
ne valide pas launchd; l'installation doit être confirmée sur le Mac.
