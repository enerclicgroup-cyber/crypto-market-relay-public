# Market intelligence — recherche isolée v1 (27/12/2026)

**Aucune autorisation d'achat.** Le seul moteur de portefeuille reste `engine.py`.
Ces modules ne modifient ni portefeuille, journal, données live, configuration, ni
calendrier du moteur. Les résultats ne sont pas injectés dans son score.
Le job indépendant, read-only, tourne sur runner standard public, une fois par jour
avant l'échéance existante (03:47 UTC), à la demande et pour cette PR. Aucun service
payant, compte supplémentaire, clé ou stockage d'artefacts. Le cron et l'accès API
ne sont pas garantis. Rapport dans les logs/summary du job, pas de publication sur main.
Toute future activation devra passer par une revue explicite et un nouveau test prospectif.

## Hypothèses testées

- Direction 1D (EMA 7/14) et 4H (EMA 10/20); setup sur bougies 1H closes.
- Cassure suivie d'un retour au niveau précédent et clôture au-dessus, avec volume
  au moins 1,5 fois la médiane des 20 bougies antérieures. Un rejet au-dessus de
  la résistance invalide le signal. Hypothèse expérimentale, non universelle.
- Excursion sous le plus bas de la fenêtre et clôture au-dessus (sweep/reclaim),
  avec les mêmes filtres; aucune déduction d'intention institutionnelle.
- Observation séparée des vraies bougies 15 min, jamais reconstituées depuis 1H.
  Le signal 15 min n'est pas activé dans le test historique.
- Les autres figures (tasse/anse, triangles, ETE, chandeliers, FVG, blocs,
  Fibonacci, Elliott, Renko, Gann, phases lunaires) ne sont pas réputées validées.
  Elles nécessitent des définitions objectives et tests propres. Les doublons
  conceptuels BOS/CHoCH et support/résistance ne comptent pas comme preuves indépendantes.

Comparaison fixe de quatre variantes (référence, tendance, cassure-retest,
sweep-reclaim) sur les mêmes heures et candidats admissibles. Indicateurs sur
passé uniquement, exécution de recherche au prix d'ouverture suivant selon
`backtest.simulate`, frais et règles réalistes existants. Segments chronologiques
60/20/20 indépendants, pas d'optimisation, 15 jours de chauffe. Maximum huit
paires actuelles EUR (BTC puis liquidité). Kraken OHLC retourne au plus 720
bougies: période courte, sélection des paires et spreads actuels (biais),
profondeur supposée, pas de carnet historique ni d'actualité historique.
La dernière fenêtre a pu être vue lors des tests antérieurs. Même si positive,
ne valide pas une stratégie; 30 clôtures minimum par fenêtre et contrôle
prospectif indépendant, des coûts, de la stabilité et des essais multiples requis.
Les fixtures des tests unitaires sont synthétiques, pas des résultats financiers.

## Observation de traders Hyperliquid

Endpoint public de classement non documenté officiellement, susceptible de changer:
`https://stats-data.hyperliquid.xyz/Mainnet/leaderboard`. Échantillon de six
adresses publiques au maximum, PnL et ROI positifs 7j/30j, activité et taille
de compte reportées minimales de 10 000 (unités du fournisseur); tri par minimum
des deux ROI, puis des deux PnL. Classement instantané collecté, publication
du timestamp du fournisseur non certifiée; ni garantie de talent, ni sélection
représentative. Le classement peut inclure le levier et les dérivés.
Requête publique officielle `userFillsByTime` sur 12h et `spotMeta`: seulement
transactions effectivement exécutées (pas les ordres ou annulations), marché
spot identifié, dédoublonnage par hash/tid, filtrage des timestamps hors fenêtre.
Les résultats plafonnés ne sont pas un historique exhaustif. Les achats/ventes
ne sont **pas copiés**, pas de conversion de prix USDC vers EUR. Une erreur de
source n'est pas une absence de flux et n'arrête pas le moteur live.

Sources et limites:
- [Hyperliquid Info endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint)
- [Hyperliquid spot](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot)
- [Kraken OHLC](https://docs.kraken.com/api/docs/rest-api/get-ohlc-data/)
- [Lo, Mamaysky et Wang, analyse technique](https://www.nber.org/papers/w7613)
- [Liu et Tsyvinski, risque et rendement crypto](https://www.nber.org/papers/w24877)
- [Cont et al., order-book events](https://arxiv.org/abs/1011.6402)

```bash
python3 -B -m unittest -v test_market_intelligence
python3 -B market_intelligence.py
# Rejouer des données préalablement collectées (offline, sans nouvelles API)
python3 -B market_intelligence.py --history pool.json --asof 2026-12-27T18:00:00+00:00
```
