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

Le lancement manuel publie sur la branche choisie. Le groupe de concurrence est commun. GitHub peut remplacer une exécution en attente, décaler ou omettre un passage. La collecte est à :27, le moteur à :33 (privé) ou toutes les cinq minutes à partir de :03 (public, 288 contrôles prévus par jour). Entrée admissible à toute minute réelle du contrôle ; aucune entrée rétroactive. Les passages retardés restent utiles, même si la cadence de cinq minutes n'est pas garantie. Veille toutes les 15 minutes. Si l’état a plus de 15 minutes, elle signale le retard et demande un contrôle supplémentaire si le registre est valide et sans passage récent ou en attente. Le secours dépend lui aussi de GitHub Actions. Un événement workflow_dispatch ne prouve jamais le fonctionnement du calendrier. Le journal conserve trigger, cron et run_id. Après l'échéance, le moteur publie une fois le bilan avec les dernières valorisations connues, sans liquidation ni prix postérieur, puis les workflows planifiés se désactivent à leur prochain passage. Réactiver manuellement en cas de nouveau calendrier. GitHub décide de la distribution des e-mails selon les préférences et abonnements aux issues. Aucun e-mail indépendant.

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
- Backtest indépendant par scénario, 60 heures de chauffe, fenêtres de 120, maximum 30 paires actuellement éligibles, pas de contexte historique. Signal sur les seules bougies closes puis achat à l'ouverture suivante. Les bougies n'incluent pas les carnets historiques. Demi-spread dérivé du ticker actuel autour du prix OHLC et profondeur supposée suffisante. Ce biais de sélection et de spread subsiste. Stop prioritaire sur objectif, gap au bid d'ouverture, point mort intrabougie effectif au passage suivant. Pas de cours inventé pour liquider en fin de fenêtre. Le test et l'apprentissage repartent chacun de 300 €, indicateurs amorcés par le passé. Les seuils ajoutent un filtre minimal aux règles, sans autoriser une seconde validation. Changement du 20/12/2026 demandé pour élargir la couverture, sans optimisation des scores. Nouveau test sur les 30 premières paires par volume. Cette fenêtre a déjà été observée sur six paires, il faudra une période indépendante pour confirmer. Tout changement doit être journalisé et validé sur un nouveau test hors échantillon avant adoption. Verdict sur le dernier tiers réaliste seulement.
