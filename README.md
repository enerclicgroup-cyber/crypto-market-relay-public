# Crypto market relay • simulation EUR

Python 3.11+ avec base horaire IANA, bibliothèque standard. Aucun ordre réel, portefeuille fictif. Voir [backtest](docs/BACKTEST.md), [chiffres](data/backtest.json) et [tests](docs/TESTS.txt). Le premier passage réussi crée docs/RESULTS.md et les mesures. Les fichiers de marché du dépôt sont des instantanés, vérifier leurs dates.

## Exécuter localement depuis la racine

```bash
python3 -B -m unittest -v
python3 -B relay.py
python3 -B scan.py
python3 -B engine.py --dry-run
python3 -B backtest.py
```

Depuis le correctif du 21/12/2026, toute exécution effective peut tenter une entrée prospective, y compris si GitHub retarde le cron. Les seuils de score, la taille et la comptabilité restent identiques. Le dry-run ne publie rien. Les collecteurs remplacent leurs fichiers de données et le backtest ses rapports. Le dry-run ne publie rien. Sans option, engine.py modifie le portefeuille local. Éviter les exécutions concurrentes. Pour rejouer hors ligne, utiliser `python3 -B engine.py --replay capture.json`. La capture contient date ISO avec décalage, state (état juste avant), scan (paquet intégral), books (objets bids/asks indexés par key du scan ou des positions), éventuellement latest et context. Replay sans écriture utilisant la date réelle enregistrée.

## Activation après validation

1. Vérifier la tarification taker Kraken (hypothèse 0,40 % par côté également appliquée au secours), la V43 et les éventuelles opérations postérieures avant intégration. Ne jamais écraser une version plus récente. Seul engine.py modifie state/portfolio.json. ChatGPT peut fournir data/context.json au format `{"genere_a":"<ISO horodaté>","contexte":{"BTC":1}}`. Par défaut, absent ou vieux de 3 h, bonus nul.
2. Modifier config.json puis lancer `python3 workflows.py` et versionner les YAML générés. Les règles cron GitHub sont statiques. Conserver les intervalles divisant 60. Sur la branche par défaut uniquement après validation, activer Actions, Issues et les autorisations du jeton éphémère pour publier et désactiver les workflows. Autoriser les commits du bot sur la branche cible. Ne configurer aucune clé de marché.
3. Vérifier le budget Actions et le blocage des dépassements payants. Les jobs sont réservés aux dépôts publics sur runners standard. Pour suspendre les trois jobs, définir RELAY_ENGINE_ENABLED à false. Sur GitHub le déclenchement manuel exige aussi que le fichier workflow soit connu sur la branche par défaut. Exemples après installation depuis un clone authentifié avec gh, en ciblant main, un à la fois après achèvement du précédent.

```bash
gh workflow run collect.yml --ref main
gh workflow run engine.yml --ref main
gh workflow run watchdog.yml --ref main
```

Le lancement manuel publie sur la branche choisie. Le groupe de concurrence est commun. GitHub peut remplacer une exécution en attente, décaler ou omettre un passage. La collecte est à :27, le moteur à :33 (privé) ou toutes les cinq minutes à partir de :03 (public, 288 contrôles prévus par jour). Entrée admissible à toute minute réelle du contrôle ; aucune entrée rétroactive. Les passages retardés restent utiles, même si la cadence de cinq minutes n'est pas garantie. Une collecte publiée avec succès demande explicitement le même moteur par workflow_dispatch, via le jeton éphémère, sans créer de moteur parallèle ni dépendre du prochain cron ; les échecs et autres branches sont exclus. Un déploiement du YAML moteur déclenche lui-même un contrôle, après les tests. Ce déclenchement ne prouve pas le calendrier automatique à cinq minutes. Veille toutes les 15 minutes. Si l’état a plus de 15 minutes, elle signale le retard et demande un contrôle supplémentaire si le registre est valide et sans passage récent ou en attente. Le secours dépend lui aussi de GitHub Actions. Un événement workflow_dispatch ne prouve jamais le fonctionnement du calendrier. Le journal conserve trigger, cron et run_id. Le 05/01/2027 à 15h49 Europe/Paris devient un bilan intermédiaire unique, publié au premier contrôle effectif après cette date; le bot continue sans réinitialisation. Seule une date de fin réelle explicitement configurée peut terminer le moteur et désactiver les workflows. Aucune liquidation ni observation rétroactive. GitHub décide de la distribution des e-mails selon les préférences et abonnements aux issues. Aucun e-mail indépendant.

|30 jours Linux standard|Collecte|Moteur|Veille|Total estimé|Plafond théorique des jobs|
|---|---:|---:|---:|---:|---:|
|Privé|720|720|360|1 800 min|3 960 min|
|Public|720|8 640|2 880|12 240 min|22 320 min|

Estimation à une minute facturée par job exécuté, hors relances, autres workflows et stockage. Timeouts respectifs 3, 2 et 1 min. Runners standards publics normalement gratuits. En privé la franchise peut être insuffisante, laisser désactivé si doute. Le blocage budgétaire peut arrêter le service. Un dépôt public expose historique, portefeuille fictif, stratégie, décisions, contextes, horodatages, logs et issues. Ne jamais y déposer de données personnelles ou secrets.

## Hypothèses et contrôles

- Kraken AssetPairs, Ticker, OHLC et Depth. Chaque collecte examine toutes les paires EUR et analyse toutes celles qui passent les filtres sans limite de dix. Le minimum fixe de 1 M€ est remplacé par un volume positif et un volume quotidien d’au moins dix fois le montant simulé avant achat. Le contrôle distinct de profondeur des deux côtés à 0,5 %, le spread maximal de 0,30 %, les exclusions de stablecoins et wrapped répertoriés, la hausse maximale et les limites de risque restent actifs. Les champs pairs_examined, pairs_attempted et pairs_scored mesurent la couverture. Les bougies sont demandées en parallèle limité sur des paires différentes. Secours Coinbase Exchange /products, /products/stats (volume × dernier prix), bougies et carnet L2 pour BTC, ETH et au plus huit autres paires. Trou horaire redemandé puis série rejetée si incomplet. Sans référence BTC valide, pas de nouveau scan utilisable. latest.json est un témoin indépendant, le prix d'exécution vient du carnet de la place d'origine. Le contrôle Kraken exige un niveau mis à jour depuis au plus 60 secondes (indicateur de fraîcheur, pas horodatage du snapshot). Pour Coinbase, l'horodatage propre au carnet est exigé ; sans lui, la paire est seulement contextuelle. L'échec d'un carnet à l'entrée est journalisé et n'empêche pas d'essayer le candidat suivant. Le moteur ne couvre que les cryptos EUR, sans séance fermée.
- Une entrée par passage, priorité score puis volume. Les 25 € de validation sont un plafond soumis au risque de 0,50 €. Plafond de pertes réalisé en cumulant les pertes sans compenser par les gains, jour de Paris. Temps interne UTC. La taille intègre spread, frais, glissement et impact estimé. Risque initial conservé jusqu'à la clôture. Point mort au prix d'entrée brut. Stops discrets, sortie au bid disponible avec profondeur et glissement. L'absence de liquidité ou une panne peut empêcher même une sortie. En cas d'erreur, abandon de tout le lot, journal d'erreur et alerte, portefeuille inchangé.
- Journal logique en ajout seul, remplacement atomique de chaque fichier après préparation, état en dernier et publication dans un commit unique. Pas de transaction multi-fichiers locale en cas de coupure disque. En cas d'échec de push, vérifier les logs et la dernière version avant reprise. Veille par date interne des paquets et du journal, état audité à chaque passage. Une issue relay-stale par incident ouvert.
- Les coûts comparent chaque exécution au milieu du carnet. Mesure optimiste en direct à quantités et dates identiques, au premier niveau avec spread et frais de 0,10 %, sans glissement supplémentaire. Capital marqué au bid, temps investi entre observations, achat-conservation sans frais depuis le premier BTC observable. Profit factor indéfini sans perte. IC normal approximatif dès 10 clôtures. Le seuil de prudence reste 30.
- Backtest indépendant par scénario, 60 heures de chauffe, fenêtres de 120, maximum 30 paires actuellement éligibles, pas de contexte historique. Signal sur les seules bougies closes puis achat à l'ouverture suivante. Les bougies n'incluent pas les carnets historiques. Demi-spread dérivé du ticker actuel autour du prix OHLC et profondeur supposée suffisante. Ce biais de sélection et de spread subsiste. Stop prioritaire sur objectif, gap au bid d'ouverture, point mort intrabougie effectif au passage suivant. Pas de cours inventé pour liquider en fin de fenêtre. Le test et l'apprentissage repartent chacun de 300 €, indicateurs amorcés par le passé. Les seuils ajoutent un filtre minimal aux règles, sans autoriser une seconde validation. Changement du 20/12/2026 demandé pour élargir la couverture, sans optimisation des scores. Nouveau test sur les 30 premières paires par volume. Cette fenêtre a déjà été observée sur six paires, il faudra une période indépendante pour confirmer. Tout changement doit être journalisé et validé sur un nouveau test hors échantillon avant adoption. Depuis le 25/12 : fenêtres chronologiques 60 % apprentissage, 20 % validation et 20 % test final. Les seuils 4–7 sont comparés sur apprentissage/validation uniquement; test final uniquement du seuil qualifié réaliste, ou du seuil de référence si aucun n'est qualifié. Aucun déploiement automatique. Les fenêtres historiques déjà consultées ne sont pas un vrai test prospectif.

### Secours indépendant du cron (21/12/2026)

Le fichier `ops/heartbeat.json` est un signal de réveil sans donnée financière ni instruction de marché. Un commit de ce fichier sur main déclenche seulement la veille, en plus de son cron existant. Le suivi horaire peut l'actualiser une seule fois après contrôle de la fraîcheur, du registre et de l'absence d'exécutions actives. La veille relit l'état et le journal, vérifie les workflows actifs et les exécutions récentes, puis demande une seule collecte si les données sont périmées, ou un passage du moteur si nécessaire. Une collecte réussie le déclenche explicitement via workflow_dispatch ; une collecte antérieure en échec permet le secours direct par le moteur, qui doit rafraîchir son scan. Un échec de notification ne doit pas empêcher la vérification de reprise. Tous les jobs restent sérialisés sur main public. Le watchdog ne publie jamais de transaction. Les commits de données et de portefeuille ne déclenchent pas ce secours. Les tests précèdent maintenant toute exécution du moteur. Une seule nouvelle tentative de push non forcé est permise si une écriture du signal est le seul changement concurrent. Le calendrier du moteur et de la veille reste indicatif ; la livraison de l'événement n'est confirmée que par un run GitHub.


### Mesures statistiques (25/12/2026)
Rendements nets horaires UTC : dernier mark au plus tard à la borne horaire, âgé de 15 minutes maximum; borne à :00 pour le backtest et à minute planifiée + 15 (actuellement :48) pour la simulation, afin d'aligner sur la collecte sans regarder les rendements; aucune interpolation ni rendement sur une lacune. Sharpe non annualisé, cash non rémunéré; t-stat classique et Newey-West HAC (dépendance horaire, approximation). DSR exploratoire Bailey–López de Prado (2014) sur les quatre seuils déclarés comparables, moments non normaux, sans correction de dépendance ni historique exhaustif des essais. DSR indéterminé lorsque données/variance insuffisantes. Au moins 30 observations horaires pour les mesures et 30 trades par période pour une candidature; sélection sur espérance nette positive, DSR ≥ 0,95 et t-HAC > 2. Ces critères ne prouvent pas la rentabilité future. Aucun changement de risque, solde, seuil live ou workflow. Sources : https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf ; https://doi.org/10.2469/faj.v58.n4.2453 .

## Comité d'analyse v1 (25/12/2026)

Le moteur publie un avis **en observation seulement** dans `data/committee.json`
(dernier passage ayant produit un avis, identifié par `decision_id`) et dans le journal.
Les six rôles sont des fonctions Python gratuites, sans appels IA ni APIs supplémentaires :

- Scanner : ratio volume 1 h / 20 h, spread, volume EUR et fin de bougie.
- Actualités : distingue bonus non sourcé, contexte absent/périmé/futur et déclaration
  sourcée mais non vérifiée. Le contexte existant reste optionnel et son effet live
  n'est pas modifié. Pas de collecte d'actualité supplémentaire.
- Technique : EMA20/50, RSI, ATR, momentum 4 h.
- Trader : scénario indicatif entrée/stop/objectif et ratio net au spread coté,
  frais réalistes et glissement simulé; sans garantie ni validation de profondeur.
- Risque : budget disponible avant entrée, risque engagé, positions existantes et
  résultat du **véritable contrôle du moteur** (ou non testé).
- Sceptique : hypothèse fixée avant test, objection si volume ≥ 1,5 et momentum
  non positif ou prix ≤ EMA20; tendance et momentum tous deux négatifs; ou RSI ≥ 80
  avec extension > 2 ATR au-dessus de l'EMA20. Indicateurs absents/invalides :
  attendre. Un avis favorable n'est pas une autorisation d'achat.

Chaque candidat classé est examiné; seuls les cinq premiers et l'éventuel candidat
acheté sont détaillés. Les objections sont agrégées pour limiter la taille du journal.
Le comité n'a aucun accès au portefeuille en écriture, n'envoie aucun ordre,
ne demande pas de carnet supplémentaire et une erreur de diagnostic ne bloque pas
la stratégie. Les seuils, frais, plafonds, portefeuille et calendrier restent inchangés.

Le fichier de contexte peut facultativement contenir une provenance déclarée en plus
des bonus existants, par exemple :
`{"genere_a":"<ISO>","contexte":{"BTC":1},"evidence":{"BTC":[{"url":"https://example.org/annonce","published_at":"<ISO>","observed_at":"<ISO>","claim":"<fait rapporté>"}]}}`.
Ne pas mettre de données personnelles ou secrets dans ce dépôt public.
L'URL et les dates sont contrôlées syntaxiquement, pas vérifiées auprès du fournisseur.
Ne jamais interpréter cette déclaration comme une actualité authentifiée.

Le backtest ajoute `comparaison_comite` : une comparaison fixe du filtre sceptique
seul contre la référence, avec les mêmes frais réalistes, seuil de référence, tailles
et fenêtres chronologiques. Aucune actualité historique n'est inventée. Les rapports
montrent net, R, drawdown, Sharpe, t-HAC et nombre de trades; les biais historiques
restent ceux indiqués plus haut. La comparaison est distincte du DSR des quatre
seuils, et son résultat ne sélectionne aucun nouveau réglage.
Le filtre n'est pas activé dans le moteur : il faut une validation prospective
indépendante avant d'envisager de modifier les entrées.

## Recherche ML expérimentale et revue du code (25/12/2026)

- **Recherche indépendante** : `research.py`, dépendance optionnelle
  `requirements-research.txt`, scikit-learn 1.8.0. Une régression logistique
  avec normalisation est ajustée uniquement aux exemples d'apprentissage (60 % des
  heures), puis évaluée sur validation (20 %) et test (20 %), avec purge d'une
  heure aux frontières. La cible est un aller-retour d'une heure positif **net**
  au spread, frais réalistes et glissement simulés. Le modèle utilise les seules
  bougies déjà closes; il ne lit pas le cours de l'heure d'exécution pour prédire.
  Minimum de 60 heures d'apprentissage, 30 exemples par classe et 30 heures
  dans chaque fenêtre d'évaluation. Seuil 0,55 fixé avant test. Les modèles ne
  sont ni exportés ni chargés par le moteur de transactions.
- Le rapport compare le moteur historique de référence et le même moteur filtré
  par le modèle, à seuil et coûts identiques, sur validation et test; R, P&L,
  drawdown, Sharpe et qualité de classification (Brier, AUC, couverture).
  Les labels à une heure sont une approximation des sorties à 48 h maximum,
  pas une prédiction certaine des transactions. La sélection des paires et le
  spread sont contemporains, les carnets historiques manquent, les fenêtres
  quotidiennes se recouvrent : aucun résultat n'est une validation prospective.
  Aucun réglage automatique, DSR global non calculé.
- `research-ml` dans Actions : recherche quotidienne à 03:17 UTC (04:17 Paris
  en décembre), déclenchement manuel et après modification du module de recherche
  sur main, dépôt public seulement.
  Si une date de fin réelle est configurée et atteinte, le job omet la collecte et l'entraînement; le cron
  reste configuré. Le rapport Markdown et JSON sont dans le résumé/log du job
  (pas de commit ni stockage d'artefact). Localement :
  `python3 -m pip install -r requirements-research.txt`, puis
  `python3 research.py` (ou `--history historique.json --as-of <ISO>`).
  Sorties locales uniquement dans `research-output/`. Aucun fichier de
  portefeuille, aucun ordre, aucun quota payant demandé.
- `review-code` : vérification automatique en lecture seule pour les PR et
  modifications de code sur main. Détecte erreurs de syntaxe, certains appels
  risqués, secrets connus, modifications d'état/historique dans un PR de code;
  signale les fichiers critiques à relire et propose la correction de principe.
  Lance toute la suite de tests avec dépendance ML. Les tests de moteur
  continuent de fonctionner sans scikit-learn (seuls deux tests ML sont ignorés).
  C'est un **contrôle statique**, non un LLM, non exhaustif. Il n'approuve ni
  ne fusionne ni ne réécrit le code. Une protection de branche et un humain
  sont nécessaires pour rendre son approbation obligatoire avant fusion.
  Les deux jobs utilisent un runner standard du dépôt public avec permission
  `contents: read`, aucun secret externe, pas de nouveau déclenchement du moteur.
