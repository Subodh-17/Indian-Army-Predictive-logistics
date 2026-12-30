# Limitations and assumptions

## What the data is
Everything the application displays is a **fictional illustrative scenario with simulated telemetry**. It is not Indian Army data and nothing here has been validated against real operations. Public terrain, road or weather data are not used. The ISOMORPH benchmark (used only to train/evaluate the model artefacts) is simulator output about a US supply chain.

## Model assumptions
* Default forecaster: weather-adjusted EWMA + damped trend + weekly seasonality (deterministic). The trained LightGBM model is **not promoted** (scenario holdout h1-14: 4.34% vs 4.00% WAPE) and is shown only as a preview. The scenario history is generated from the statistical model's own structure, which favours it.
* The 4% error is therefore the best case. `ml/stress_statistical_forecast.py` scores the same forecaster on invented demand that breaks its assumptions (error over days 1 to 14, same day last week in brackets): a different weekly pattern 4.2% (5.4%), a wrong weather outlook 4.5% (5.4%), one-day spikes 7.1% (11.0%), a sudden lasting change 9.4% (11.3%), all together 14.8% (16.8%). The limits for spikes and jumps were tuned on other random series of the same kind, so expect less gain on real demand. Real demand has not been tested at all.
* Benchmark accuracy figures were not re-run in V7 and describe simulator data, not the application's data.
* Inventory risk is rule-based (days of supply thresholds, 14-day horizon). It is **not a probability** and the thresholds are not calibrated against real operations. The earliest and latest stock-out are not a probability for the date and never change the status. They are close together here because the scenario history is generated and very regular; real data would spread them further.
* The shortage-onset model cannot be fed by this application's data (no on-hand history, no in-transit or backlog ledger) and is not used for status.
* Priority-score weights are fixed documented assumptions (`GET /api/priority/weights`).

## Logistics assumptions
* **Feasible route** means: at least one vehicle is available at the serving depot **and** the corridor is not closed (weather risk below 0.85, reached only at maximum scenario severity on the most exposed corridor). Not modelled: escort and fuel limits, bridge/axle limits, time windows, driver hours, hostile action, cargo compatibility. A road is closed by the weather rule or because the user closes it in a scenario; the application receives no live road reports. Feasible means "feasible under these constraints", never "guaranteed".
* ETA = distance / effective speed; effective speed = nominal x (1 - 0.45 road) x (1 - 0.35 terrain risk) x (1 - 0.3 weather risk), floor 8 km/h. Fictional coefficients.
* The route score adds route risk to travel time in days. Road, terrain and weather are part of the risk and also slow the vehicles, so they count twice, on purpose: a bad road is both more dangerous and slower. It does mean the score favours safe roads more strongly than the risk weights alone suggest.
* Allocation is a two-pass heuristic, not an optimal solver. First every critical item gets its minimum need: the quantity that leaves 3 days of forecast use once it arrives, never more than its full need. Bases with the fewest open routes go first in this pass. Then all items are topped up to their full need in priority order. When a minimum cannot be met, the plan names the item, the missing quantity and the reason. In rare tight cases another plan could have met a minimum that this one misses. A vehicle serves one route per plan and only its own depot's corridors; one depot shipment per item is bounded by depot stock and the vehicles' remaining capacity; there is no multi-leg routing, no trip scheduling and no return loads.
* Backlog and in-transit inventory are not accounted for in the application (see above); replenishment quantities do not subtract stock already on its way. Use that cannot happen because the stock has run out is not added to the need.
* The vehicle availability control makes every vehicle carry less. It does not remove single vehicles, which would hit some bases harder. To remove whole vehicles, take their depot out of use.
* Scenario comparisons are only as fair as their starting state: the compare endpoint reports `same_baseline` and warns when stock changed between runs.
* Status and the overall risk index measure days of stock, route risk and fleet capacity, not isolation. A base that no route reaches can therefore look better in them than a base with a long delay; compare scenarios also by "Needs that no route can reach" and "Deliveries smaller than in the baseline plan".
* A need whose shortfall grows only because the need itself grew is not listed among the smaller deliveries.
* The corridor-closure rule is a V7 addition and deliberately deviates from the original V3 calculations only at extreme weather severity (checked against the V3 fixtures). The need no longer counts use that cannot happen because the stock has run out, so in the two heavy V3 scenarios it is 1,400 and 1,550 units lower than in V3.

## Deployment status (V7.1)
Docker image builds, `docker compose up` and persistence across container restarts were **not executed** (no Docker; image registries unreachable from the verification environment); the Compose design was validated by the compose-spec schema, hadolint, tests and an equivalent non-container stack. Render was not deployed. On Render the API runs as the database owner unless a second role is created by hand, and the correct proxy range for per-client rate limits is unknown. See `DEPLOYMENT.md`.

## Security and operations
Single-tenant (no organisation isolation). No MFA, password recovery, encryption at rest, independent security review or penetration test. Rate limits and lock-outs are per process. Map tiles come from a third-party host unless removed. Docker images, Render deployment and hosted TLS were not executed in the verification environment. No backups or restore procedure is provided. Only headless Chromium was used for browser tests; no screen-reader sessions.

## Interface
The web client is split by page: about 50 KB for the shell, with the map (297 KB) and chart (416 KB) libraries loaded only by the pages that use them. Tile imagery could not be loaded in the test sandbox, so map imagery was never visually verified (markers, routes and layout were). The What-If, forecast and map pages are English-only.
