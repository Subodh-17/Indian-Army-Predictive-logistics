import math

import pytest

from app.services import forecasting as F
from app.services.domain import ND, NF

FLAT_W = [0.0] * (ND + NF)


def test_constant_history_gives_flat_forecast_up_to_season():
    hist = [100.0] * ND
    fit, fut = F.fit_and_forecast(hist, 0.0, FLAT_W)
    assert fit[0] is None and len(fit) == ND and len(fut) == NF
    # de-seasonalised level is ~constant, so the forecast is just the weekly season around ~100
    for k, v in enumerate(fut):
        assert v == pytest.approx(100 * F.weekly_season(ND + k) / F.weekly_season(0) * 1.0, rel=0.12)


def test_weather_raises_forecast_for_sensitive_supply_only():
    hist = [100.0] * ND
    w = [0.2] * ND + [0.9] * NF
    _, sens = F.fit_and_forecast(hist, 0.6, w)
    _, insens = F.fit_and_forecast(hist, 0.0, w)
    assert sum(sens) > sum(insens) * 1.1


def test_model_generated_series_has_low_backtest_error():
    w = [0.3 + 0.2 * math.sin(d / 8) for d in range(ND + NF)]
    hist = [round(200 * (1 + 0.6 * 0.5 * w[d]) * F.weekly_season(d)) for d in range(ND)]
    fit, _ = F.fit_and_forecast(hist, 0.5, w)
    bt = F.backtest(hist, fit)
    assert bt.mape < 3 and 0 <= bt.coverage <= 100 and bt.rmse >= 0


def test_confidence_formula_and_labels():
    assert F.confidence(3.7, 7)["value"] == round(100 - 3.7 * (1 + 7 / 30))
    assert F.confidence(0.0, 30)["label"] == "HIGH"
    assert F.confidence(20, 30)["value"] < F.confidence(20, 7)["value"]  # longer horizon -> lower confidence
    assert F.confidence(80, 30)["value"] == 0 and F.confidence(80, 30)["label"] == "LOW"  # clamped at 0


def test_interval_band_widens_with_horizon():
    band = F.interval_band([100] * 30, 10)
    assert band[0][0] < 100 < band[0][1]
    assert (band[29][1] - band[29][0]) > (band[0][1] - band[0][0])


def test_forecast_matches_v3_golden(snap):
    import json, pathlib

    g = json.loads((pathlib.Path(__file__).parent / "golden_v3.json").read_text())
    for it in g["items"]:
        p = next(p for p in snap.positions if p.location_id == it["l"] and p.supply_id == it["t"])
        assert p.f7 == pytest.approx(it["f7"], abs=1e-9)


def test_seven_14_30_day_totals_increase():
    _, fut = F.fit_and_forecast([100] * ND, 0.2, FLAT_W)
    assert sum(fut[:7]) < sum(fut[:14]) < sum(fut[:30])


def test_backtest_excludes_zero_demand_days_from_mape():
    actual = [0.0, 100.0, 0.0, 200.0]
    fit = [10.0, 110.0, 20.0, 180.0]
    bt = F.backtest(actual, fit, window=4)
    # Only days with positive actuals (100 and 200) contribute: (10/100 + 20/200) / 2 * 100 = 10.0%
    assert bt.mape == pytest.approx(10.0)
    assert bt.rmse > 0 and bt.cv > 0


def test_backtest_handles_all_zero_and_empty_series():
    bt_zero = F.backtest([0.0] * 10, [5.0] * 10, window=10)
    assert bt_zero.mape == 0.0 and bt_zero.cv == 0.0 and bt_zero.rmse == pytest.approx(5.0)
    bt_empty = F.backtest([], [], window=10)
    assert bt_empty == F.Backtest(0.0, 0.0, 0.0, 100.0)


def _weekday_history(factors, days=110, base=1000.0, shift=0):
    return [base * factors[(d + shift) % 7] * (1 + 0.03 * math.sin(d * 12.9898)) for d in range(days)]


def test_a_weekly_pattern_that_differs_from_the_built_in_curve_is_learned():
    week = [1.3, 1.1, 1.0, 1.0, 0.95, 0.65, 1.0]
    hist = _weekday_history(week)
    _, fut = F.fit_and_forecast(hist, 0.0, [0.0] * 140)
    err = sum(abs(v - 1000 * week[(110 + k) % 7]) for k, v in enumerate(fut[:14])) / 14000
    assert err < 0.04, err
    assert F.weekly_profile(hist[:48]) is None, "too little history: keep the built-in curve"


def test_the_scenario_and_one_off_spikes_keep_the_built_in_curve():
    from app import seed_data as SD

    ds, sens = SD.build_dataset(), {n: s for n, _, s in SD.SUPPLY_ROWS}
    for (loc, sup), h in ds["history"].items():
        dry = [v / F.weather_adj(sens[sup], ds["weather"][d]) for d, v in enumerate(h)]
        assert F.weekly_profile(dry) is None, (loc, sup)
    curve = [1000 * F.weekly_season(d) * (1 + 0.03 * math.sin(d * 12.9898)) for d in range(110)]
    for d in (30, 61, 97):
        curve[d] *= 3
    assert F.weekly_profile(curve) is None
    assert F.weekly_profile([0.0] * 110) is None


def test_on_demand_it_did_not_generate_the_forecaster_beats_repeating_last_week():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ml"))
    import stress_statistical_forecast as X

    for breaks in ({"week"}, {"week", "weather", "outlook", "shift", "spikes"}):
        s = X.score(breaks)
        assert s["statistical"] < s["same day last week"], (breaks, s)


def test_weekly_profile_does_not_peek_into_holdout_when_fitting_candidate(monkeypatch):
    seen_lengths = []
    orig = F._weekday_means

    def spy(base, start, end):
        seen_lengths.append((len(base), start, end))
        return orig(base, start, end)

    monkeypatch.setattr(F, "_weekday_means", spy)
    week = [1.3, 1.1, 1.0, 1.0, 0.95, 0.65, 1.0]
    hist = _weekday_history(week)
    F.weekly_profile(hist)
    assert seen_lengths[0] == (len(hist) - 21, 0, len(hist) - 21), "candidate factors must only see base[:cut]"


def test_committed_forecast_stress_report_matches_current_forecaster():
    import json
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "ml"))
    import stress_statistical_forecast as X

    saved = json.loads((root / "ml" / "reports" / "forecast_stress_eval.json").read_text(encoding="utf-8"))
    got = {name: X.score(b) for name, b in X.CASES.items()}
    assert got == saved["wape"], "ml/reports/forecast_stress_eval.json is stale; re-run python ml/stress_statistical_forecast.py"


@pytest.mark.parametrize("length", [1, 7, 13])
def test_fit_and_forecast_handles_short_history_without_zero_division(length):
    hist = [100.0 + d for d in range(length)]
    w = [0.1] * (length + NF)
    fit, fut = F.fit_and_forecast(hist, 0.2, w, nf=NF)
    assert len(fit) == length and fit[0] is None
    assert len(fut) == NF and all(math.isfinite(v) and v >= 0 for v in fut)


def test_fit_and_forecast_rejects_empty_history():
    with pytest.raises(ValueError, match="history must be non-empty"):
        F.fit_and_forecast([], 0.2, [0.0] * NF, nf=NF)


def _flat_curve(days=110, base=1000.0):
    return [base * F.weekly_season(d) * (1 + 0.03 * math.sin(d * 12.9898)) for d in range(days)]


def test_a_one_day_spike_does_not_move_the_forecast_but_still_counts_as_error():
    calm, spiky = _flat_curve(), _flat_curve()
    spiky[107] *= 2
    (fit_a, fut_a), (fit_b, fut_b) = (F.fit_and_forecast(h, 0.0, FLAT_W) for h in (calm, spiky))
    assert sum(fut_b) == pytest.approx(sum(fut_a), rel=0.01)
    assert F.backtest(spiky, fit_b).rmse > F.backtest(calm, fit_a).rmse * 1.5


@pytest.mark.parametrize("factor", [0.7, 1.4])
def test_a_lasting_jump_is_followed_within_days(factor):
    h = _flat_curve()
    h[102:] = [v * factor for v in h[102:]]
    _, fut = F.fit_and_forecast(h, 0.0, FLAT_W)
    assert sum(fut[:7]) / 7 == pytest.approx(1000 * factor, rel=0.05)


def test_steady_history_leaves_ordinary_demand_alone():
    for h in (_flat_curve(), [1000 * (1 + 0.01 * d) for d in range(110)], [0.0] * 110, [5.0] * 20):
        assert F.steady_history(h) == h


@pytest.mark.parametrize(
    ("name", "used"),
    [
        ("closed one day a week", lambda d: d % 7 != 5),
        ("closed two days a week", lambda d: d % 7 < 5),
        ("used every third day", lambda d: d % 3 == 0),
    ],
)
def test_demand_with_unused_days_is_forecast_at_its_real_level(name, used):
    """Real demand has days without use. The generated scenario has none, which hid a crash and forecasts thousands of times too high."""
    hist = [100.0 + d % 5 if used(d) else 0.0 for d in range(110)]
    fit, fut = F.fit_and_forecast(hist, 0.0, [0.0] * 140)
    recent = sum(hist[-28:]) / 28
    assert sum(fut[:28]) / 28 == pytest.approx(recent, rel=0.1), name
    assert max(fut) < 2 * max(hist) and len(fit) == len(hist)


def test_a_weekly_closing_day_stays_closed_in_the_forecast():
    _, fut = F.fit_and_forecast([0.0 if d % 7 == 5 else 100.0 for d in range(110)], 0.0, [0.0] * 140)
    assert [v == 0 for v in fut[:14]] == [(110 + k) % 7 == 5 for k in range(14)]


def test_ten_idle_days_in_a_row_do_not_blow_up_the_forecast():
    _, fut = F.fit_and_forecast([0.0 if 75 <= d < 85 else 100.0 for d in range(110)], 0.0, [0.0] * 140)
    assert max(fut) < 130


def test_a_closing_day_that_started_recently_errs_on_the_high_side():
    """Eight weeks of closing is under one day in ten, so the usual method runs and reads the closed days as one-off dips."""
    hist = [100.0 if d < 54 or d % 7 != 5 else 0.0 for d in range(110)]
    _, fut = F.fit_and_forecast(hist, 0.0, [0.0] * 140)
    assert 1 <= sum(fut[:28]) / sum(hist[-28:]) < 1.2
