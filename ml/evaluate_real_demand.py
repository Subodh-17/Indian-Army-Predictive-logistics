"""How the forecaster does on real demand: two years of daily sales of a UK gift wholesaler.

Everything else in this folder is measured on generated data. This uses "Online Retail II" (Daqing Chen, UCI Machine Learning Repository,
doi 10.24432/C5CG6D, CC BY 4.0). It is shop demand, not military supply use, but it has what the generated data lacks: closed days, days without
any use, one very large order, seasons, and items that fade out. The file is not kept in this repository.

    python ml/evaluate_real_demand.py online_retail_II.xlsx              first year only, for choosing between methods
    python ml/evaluate_real_demand.py online_retail_II.xlsx --final      also the second year, which played no part in any choice

Needs openpyxl. .github/workflows/real-demand.yml downloads the file and runs this.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.ml.forecaster import MLForecaster  # noqa: E402
from app.services.forecasting import fit_and_forecast  # noqa: E402

HISTORY, H, STEP, ITEMS = 110, 14, 14, 50  # 110 days of history is what the application keeps


def daily_sales(path: Path):
    """(units sold, items x calendar days) from the workbook. Cancelled invoices and non-product codes (postage, fees) are left out."""
    import pandas as pd

    df = pd.concat(pd.read_excel(path, sheet_name=None, usecols=["Invoice", "StockCode", "Quantity", "InvoiceDate"], dtype={"Invoice": str, "StockCode": str}))
    df = df[~df.Invoice.str.startswith("C") & (df.Quantity > 0) & df.StockCode.str.match(r"^\d{5}")]
    df = df.drop_duplicates()  # the two sheets share nine days
    df["day"] = df.InvoiceDate.dt.normalize()
    table = df.pivot_table(index="StockCode", columns="day", values="Quantity", aggfunc="sum", fill_value=0)
    return table.reindex(columns=pd.date_range(table.columns.min(), table.columns.max()), fill_value=0)


def score(rows: np.ndarray, methods: dict) -> dict:
    """WAPE and bias over days 1-14, every item weighted by its own recent mean; items with no recent sales are skipped."""
    err, bias, total = dict.fromkeys(methods, 0.0), dict.fromkeys(methods, 0.0), 0.0
    crashed, scored = dict.fromkeys(methods, 0), 0
    for y in rows.astype(float):
        for t in range(HISTORY, y.size - H + 1, STEP):
            past, future = y[t - HISTORY : t], y[t : t + H]
            size = past[-28:].mean()
            if size <= 0:
                continue
            guess = {}
            for name, method in methods.items():
                try:
                    guess[name] = np.asarray(method(past), float)[:H]
                except ZeroDivisionError:
                    crashed[name] += 1
                    guess[name] = np.zeros(H)
            for name, g in guess.items():
                err[name] += np.abs(g - future).sum() / size
                bias[name] += (g - future).sum() / size
            total += future.sum() / size
            scored += 1
    return {n: {"wape": round(err[n] / total, 4), "bias": round(bias[n] / total, 4), "crashed": crashed[n]} for n in methods} | {"forecasts": scored}


def main() -> None:
    table = daily_sales(Path(sys.argv[1]))
    trained = MLForecaster.load(ROOT / "ml" / "artifacts")
    methods = {
        "statistical (used by the application)": lambda p: fit_and_forecast(p.tolist(), 0.0, [0.0] * (p.size + H), H)[1],
        "trained model (not used)": lambda p: trained.predict(p, H).values,
        "same day last week": lambda p: np.resize(p[-7:], H),
        "mean of last 28 days": lambda p: np.full(H, p[-28:].mean()),
    }
    year = 365
    spans = {"first year": table.iloc[:, :year]}
    if "--final" in sys.argv:
        spans["second year"] = table.iloc[:, year - HISTORY :]
    out = {"source": "Online Retail II, doi 10.24432/C5CG6D, CC BY 4.0", "items": ITEMS, "horizon_days": H, "history_days": HISTORY}
    for name, part in spans.items():
        first = part.iloc[:, :HISTORY]  # items are chosen on the first history window only, never on days that are scored
        top = part.loc[(first > 0).sum(axis=1).sort_values(ascending=False, kind="stable").index[:ITEMS]].to_numpy()
        out[name] = {
            "from": str(part.columns[HISTORY].date()),
            "to": str(part.columns[-1].date()),
            "days without use": round(float((top == 0).mean()), 3),
            "single items": score(top, methods),
            "whole shop": score(part.to_numpy().sum(axis=0, keepdims=True), methods),
        }
    text = json.dumps(out, indent=2)
    print(text)
    if "--final" in sys.argv:
        (ROOT / "ml" / "reports" / "real_demand_eval.json").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
