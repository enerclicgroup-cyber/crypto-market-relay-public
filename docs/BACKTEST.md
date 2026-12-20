# Backtest EUR

Biais de survie (paires actuelles), un seul régime (~30 jours), exécution idéalisée. Spread actuel constant, profondeur supposée suffisante, contexte nul. Sélection et spread contemporains indisponibles. Positions finales au bid. Aucun ajustement.

## realiste

**total** trades 61 · win_pct 27.8689 · gain 0.8472 · loss -0.6954 · R -0.242 · profit_factor 0.4707 · drawdown_pct 5.948 · net -16.1964 · net_pct -5.3988 · IC95 [-0.4534601483107851, -0.030490631674145563]  · BTC net -64.06 €

**apprentissage** trades 57 · win_pct 28.0702 · gain 0.8574 · loss -0.6711 · R -0.2366 · profit_factor 0.4986 · drawdown_pct 5.1526 · net -13.7962 · net_pct -4.5987 · IC95 [-0.45669624804988806, -0.016593499146670937]  · BTC net -67.42 €

**test** trades 29 · win_pct 41.3793 · gain 1.2014 · loss -1.087 · R -0.0889 · profit_factor 0.7802 · drawdown_pct 2.3747 · net -4.0625 · net_pct -1.3542 · IC95 [-0.4349899371900928, 0.2571711576369917] échantillon insuffisant, aucune conclusion · BTC net 4.29 €

|Score minimal test|Trades|R|Net €|
|---|---:|---:|---:|
|≥ 4|29|-0.08890938977655058|-4.06|
|≥ 5|29|-0.08890938977655058|-4.06|
|≥ 6|29|-0.08677915433916254|-4.03|
|≥ 7|29|-0.022992926758977142|-1.69|

## optimiste

**total** trades 83 · win_pct 32.5301 · gain 1.6031 · loss -0.7255 · R 0.0238 · profit_factor 1.0653 · drawdown_pct 4.4198 · net 2.6547 · net_pct 0.8849 · IC95 [-0.22264009861304992, 0.2703342162871265]  · BTC net -64.06 €

**apprentissage** trades 57 · win_pct 29.8246 · gain 1.3313 · loss -0.6254 · R -0.0165 · profit_factor 0.9047 · drawdown_pct 3.8013 · net -2.3831 · net_pct -0.7944 · IC95 [-0.30594194128952, 0.27298417403793485]  · BTC net -67.42 €

**test** trades 29 · win_pct 41.3793 · gain 2.1033 · loss -1.0935 · R 0.1512 · profit_factor 1.3577 · drawdown_pct 1.6905 · net 6.6498 · net_pct 2.2166 · IC95 [-0.3114937493086679, 0.6138929735054139] échantillon insuffisant, aucune conclusion · BTC net 4.29 €

|Score minimal test|Trades|R|Net €|
|---|---:|---:|---:|
|≥ 4|29|0.151199612098373|6.65|
|≥ 5|29|0.151199612098373|6.65|
|≥ 6|29|0.24327947816744092|7.29|
|≥ 7|29|0.270983061977906|9.55|

Verdict sur test réaliste **non concluant**
