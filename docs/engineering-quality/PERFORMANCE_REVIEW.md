# Predictive Logistics: performance review

| Measure | Result |
|---|---|
| 27 read routes, 20 calls each, local database | slowest is /api/forecast: 90 ms median, 107 ms p95. All others at most 33 ms median |
| Live site after sleeping | about 33 s for the first answer (free Render instance) |
| API runtime | no longer installs or loads scikit-learn and joblib |

Forecast error on demand its formula did not create (WAPE, days 1 to 14; lower is better):

| Situation | Forecast | Same day last week |
|---|---|---|
| Demand as the scenario makes it | 4.0% | 5.5% |
| Different weekly pattern (was 11.2% before) | 4.1% | 5.4% |
| Weather effect differs | 4.3% | 5.9% |
| Lasting change in demand | 10.0% | 11.3% |
| Random spikes | 10.1% | 11.0% (a 28-day mean gives 9.7%) |
| All together (was 20.2%) | 16.2% | 16.8% |

All of this is simulated demand. It says nothing about accuracy on real supply data.

## Findings

None found.

## Evidence and limits

Work of 26 December 2026, on the branch `fix/engineering-excellence`, starting from commit `c09c43c` and checked at `4fe4b9c`. Nothing was deployed. Times come from one Windows laptop and vary between runs.
