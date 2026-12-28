# Audit du bot fictif — 28 décembre 2026

- État audité : V186, 12 h 37 min 19 s Europe/Paris. Source figée : [commit 927c3ec](https://github.com/enerclicgroup-cyber/crypto-market-relay-public/tree/927c3eca9e9965c0ab7275b3a6716846191b82cd). Lecture directe de state/portfolio.json, data/journal.jsonl, data/equity.csv.
- 35 opérations concordantes, 17 positions clôturées (4 gains, 13 pertes), PAXG reste ouverte. Aucune opération nouvelle créée pour cet audit.
- P&L net -10,04 € (-3,35 %), frais explicites 6,04 € déjà intégrés dans les flux; 8 pertes dépassent leur risque prévu (dont 6 dépassent 1,50 €), notamment les sorties sur des écarts de cotation. Les stops ne sont pas garantis. Le maximum observé du portefeuille était 300,40 € le 24/12 à 16h12 Paris, minimum 289,77 € le 28/12 à 04h36. Seul le 23/12 est positif en variation journalière mesurée depuis le dernier relevé précédent. Aucun relevé ne prouve +1 % quotidien atteint.
- Quatre gagnants : CC +1,68 €, HYPE +2,06 €, XRP +1,50 €, UNI +0,82 €. Score 8 ou 9 : 7 pertes, -10,91 € ensemble. Score 7 : 3 gagnants/6, +1,76 € ; score 6 : 1 gagnant/3, +0,19 €. Les 17 observations ne permettent pas de conclure à un seuil optimal.
- CC : première sortie +1,68 €, rachat dans la même décision, puis -2,08 € (net des deux -0,40 €). RSI reconstitué 72,78 puis 77,99. Correction : appliquer le délai existant de 4h après toute sortie du même actif, non plus seulement après stop. Cette mesure prudente est une hypothèse, son bénéfice futur reste inconnu.
- EURCV : perte -0,28 €. L'émetteur [confirme que c'est un stablecoin EUR](https://www.sgforge.com/sgf-and-kraken-list-eurcv/). Correction : l'inclure dans la liste d'exclusion existante, et appliquer l'exclusion au moteur même si un ancien scan est utilisé.
- Bougies Kraken EUR : 721 lignes téléchargées par actif le 28/12, 16 actifs du portefeuille. Pour chaque entrée : uniquement dernières bougies entièrement clôturées avant l'horodatage original, mêmes paires Kraken. 15/17 clôturées analysables; EURCV et AI ont une référence médiane de range nulle, donc pas de classification. Les figures sont des hypothèses mesurables, pas des probabilités, et les prix historiques peuvent avoir été révisés.
- Les 4 gains partageaient une tendance haussière EMA20/50, mais 9 pertes aussi ; aucune figure simple ne sépare clairement les gains des pertes. Les 6 cassures haussières : 1 gagnant, -5,39 €. Deux signaux trois bougies haussières avec volume : ETH et ZEC, -2,13 € ; 4 FVG haussiers, 0 gain, -4,26 €. Ne pas transformer ces associations en causes.
- Les variations sont observées aux dates des relevés uniquement. Le pic/creux d'une position utilise ses bids enregistrés, flux d'achat et résultat net à la vente, sans inventer des sorties intermédiaires ni leurs coûts. Les heures avant clôture des journées peuvent être incomplètes ; 28/12 partiel.

## Relevé du compte et toutes les positions
# Audit V186 — 2026-12-28T11:37:19.809897+00:00
Capital 289.96 € | cash 228.71 € | réalisé -9.33 € | latent -0.71 € | frais 6.04 € (déjà inclus)
Contrôle registre : 35 opérations concordantes.

| Jour Paris | Capital fin | Δ net | % | Plus bas | Plus haut | cible +1% atteinte lors d’un relevé |
|---|---:|---:|---:|---:|---:|---|
|2026-12-20|300.00|+0.00|+0.00%|300.00|300.00|False|
|2026-12-21|299.35|-0.65|-0.22%|299.27|300.00|False|
|2026-12-22|298.46|-0.89|-0.30%|298.46|300.19|False|
|2026-12-23|299.40|+0.94|+0.31%|297.32|299.92|False|
|2026-12-24|297.29|-2.11|-0.70%|296.88|300.40|False|
|2026-12-25|297.03|-0.26|-0.09%|296.24|300.04|False|
|2026-12-26|294.35|-2.68|-0.90%|293.75|296.76|False|
|2026-12-27|293.66|-0.69|-0.23%|293.40|295.08|False|
|2026-12-28|289.96|-3.71|-1.26%|289.77|292.07|False|

| Actif | Entrée UTC | Sortie UTC | Net € | Pic observé € | Creux observé € | Risque prévu € | Figures avant entrée |
|---|---|---|---:|---:|---:|---:|---|
|SXT|2026-12-21T14:29|2026-12-21T15:30|-0.27|-0.05|-0.27|0.25|bullish_fvg, breakout|
|PROS|2026-12-21T14:39|2026-12-22T00:57|-0.36|-0.05|-0.36|0.37|aucune|
|SAPIEN|2026-12-21T15:30|2026-12-22T07:48|-0.37|-0.04|-0.37|0.37|aucune|
|CC|2026-12-22T07:48|2026-12-22T09:37|+1.68|+1.68|-0.33|1.50|aucune|
|CC|2026-12-22T09:37|2026-12-22T10:50|-2.08|-0.36|-2.08|1.50|breakout|
|EURCV|2026-12-22T00:57|2026-12-24T02:37|-0.28|-0.14|-0.28|0.75|indisponible|
|TAO|2026-12-24T02:37|2026-12-24T19:07|-1.82|+0.37|-1.82|1.50|doji|
|HYPE|2026-12-23T01:36|2026-12-24T23:42|+2.06|+2.06|-1.14|1.50|aucune|
|XRP|2026-12-24T19:07|2026-12-25T10:32|+1.50|+1.50|-0.66|1.50|aucune|
|SUI|2026-12-25T10:32|2026-12-25T14:33|-1.73|-0.30|-1.73|1.50|breakout, breakout_retest|
|AI|2026-12-25T14:33|2026-12-25T16:00|-1.31|-0.42|-1.31|1.50|indisponible|
|ETH|2026-12-25T23:54|2026-12-26T04:30|-1.86|-0.22|-1.86|1.50|bullish_fvg, doji|
|ZEC|2026-12-24T23:42|2026-12-26T23:52|-0.60|+0.30|-0.86|1.50|three_bullish, bullish_fvg, breakout, double_bottom|
|UNI|2026-12-26T23:52|2026-12-27T09:18|+0.82|+0.82|-0.41|0.75|breakout|
|VIRTUAL|2026-12-26T04:30|2026-12-27T23:08|-2.06|+0.13|-2.06|1.50|aucune|
|ETH|2026-12-27T09:18|2026-12-28T00:47|-1.53|+0.13|-1.53|1.50|three_bullish, bullish_fvg, breakout|
|KAT|2026-12-28T00:47|2026-12-28T03:07|-1.12|-0.21|-1.12|0.91|doji|
|PAXG|2026-12-27T23:08|None|-0.71|-0.30|-0.90|1.50|aucune|

Scores: {"5": {"n": 1, "wins": 0, "net": -0.36780307947627566}, "6": {"n": 3, "wins": 1, "net": 0.18981248424161734}, "7": {"n": 6, "wins": 3, "net": 1.7573160045905887}, "8": {"n": 5, "wins": 0, "net": -8.785997953705838}, "9": {"n": 2, "wins": 0, "net": -2.12623357478504}}

Figures (groupes qui se recouvrent, aucune causalité): {"breakout": {"n": 6, "wins": 1, "net": -5.388035723229814}, "breakout_retest": {"n": 1, "wins": 0, "net": -1.7295544227165678}, "bullish_fvg": {"n": 4, "wins": 0, "net": -4.258179468094712}, "confirmed_three_bullish": {"n": 2, "wins": 0, "net": -2.12623357478504}, "covered": {"n": 15, "wins": 4, "net": -7.737360116844177}, "doji": {"n": 3, "wins": 0, "net": -4.809613938591461}, "double_bottom": {"n": 1, "wins": 0, "net": -0.5978729026043794}, "momentum_positive": {"n": 12, "wins": 3, "net": -8.509054212745335}, "three_bullish": {"n": 2, "wins": 0, "net": -2.12623357478504}, "trend_up": {"n": 13, "wins": 4, "net": -7.09970326199752}}

Limites: sampled marks not continuous; last pre-day mark proxy; association not causation; no historic spread/depth reconstruction; fees included in net

## Test chronologique séparé

Hypothèses définies avant d'examiner le résultat de ce test. Trois bougies haussières avec corps significatifs et clôtures croissantes, volume dernière bougie >=1,5x moyenne précédente; étoile du matin; filtre de figures baissières/fausses cassures. La référence et les variantes utilisent le même moteur avec les corrections d'exclusion et de délai, et mêmes coûts et données. Huit actifs liquides prédéfinis, 60% apprentissage, 20% validation, 20% test, aucun résultat utilisé pour choisir une variante en production.

Matched hours: 660 | Predeclared pairs: BTC, ETH, SOL, XRP, ADA, DOGE, LINK, AVAX | observed pool: ADA, AVAX, LINK, SOL, DOGE, ETH, BTC, XRP
| Window | Variant | Closed trades | Net EUR (all marks) | Drawdown % |
|---|---|---:|---:|---:|
|train|reference|41|-15.89|5.756535139200514|
|train|three_bullish|3|-0.20|0.6302152432480224|
|train|morning_star|6|-3.10|1.0343487339461221|
|train|no_bear_or_failed_breakout|41|-16.11|5.830262149034848|
|validation|reference|16|-3.70|2.0972478483480717|
|validation|three_bullish|3|-0.98|0.6390316393714457|
|validation|morning_star|1|-0.48|0.16013073649495668|
|validation|no_bear_or_failed_breakout|16|-3.80|2.1309070961391896|
|test|reference|16|-6.68|2.624901333229468|
|test|three_bullish|1|-0.49|0.162192327229016|
|test|morning_star|0|0.00|0|
|test|no_bear_or_failed_breakout|16|-6.63|2.394052342627817|
Diagnostic only. Existing risk/fee assumptions, hourly bars and conservative stop order; current spread/volume proxies, survivor bias, no historical depth; no activation.

**Conclusion : aucune variante validée rentable.** Le nombre de trades est trop faible pour les signaux 3 bougies et le résultat hors échantillon ne justifie pas une activation. Le mode observation est intégré au scanner et au comité, sans changer le score. La recherche universitaire sur les figures est nuancée : [Lo et al. (2000)](https://www.nber.org/papers/w7613) trouvent de l'information supplémentaire dans certaines formes; [Marshall et al. (2006)](https://www.sciencedirect.com/science/article/pii/S0378426605002116) ne trouvent pas de valeur dans les stratégies de chandeliers pour leur échantillon DJIA. Aucun ne valide la crypto intraday ici.

## Suite

- L'objectif +1% net quotidien est un indicateur (dernier capital disponible avant la journée × 1,01). Pas de quota, aucun accroissement de risque, aucune obligation de gain. Cible globale, capital, frais, limites et échéance inchangés.
- Le calendrier existant de recherche produit l'audit et la comparaison dans les journaux Actions sans écrire le portefeuille. Les données manquantes sont explicitement signalées.
- Le collecteur local compare les achats spot horodatés de comptes publics surveillés: au moins 2 adresses avec achats nets dans le même actif, aucun vendeur net observé, un snapshot spot EUR daté de moins de 90s et spread/volume admissibles. Correspondance de ticker uniquement, identité du jeton et carnet à vérifier; adresses potentiellement liées, PnL du classement pouvant inclure du levier. Ce n'est jamais un ordre ni une preuve de compétence. Aucune copie aveugle.
- Le Mac devra récupérer la version et relancer son collecteur s'il est déjà actif. Aucun changement de rythme, aucun frais technique, aucun jeton LLM requis par ces calculs Python.
