import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error
from statsmodels.tsa.holtwinters import ExponentialSmoothing

DATE_CANDIDATES = ["date", "month", "registration_month", "month_year"]
VALUE_CANDIDATES = ["registrations", "registration_count", "count", "ev_registrations", "new_registrations"]


def load_data(path):
    df = pd.read_csv(path)
    if "state" in df.columns:
        df = df[df["state"].astype(str).str.strip().str.lower().isin(["gujarat", "gj"])]
    if "fuel" in df.columns:
        fuel = df["fuel"].astype(str)
        is_hybrid = fuel.str.contains("hybrid", case=False, na=False)
        is_battery_ev = fuel.str.contains(
            r"electric|pure\s*ev|battery operated", case=False, na=False, regex=True
        )
        df = df[is_battery_ev & ~is_hybrid]
    return df


def _find_column(df, candidates):
    lower = {c.lower(): c for c in df.columns}
    for candidate in candidates:
        if candidate in lower:
            return lower[candidate]
    return None


def prepare_monthly_series(df):
    if df.empty:
        raise ValueError("No rows available after filtering for Gujarat EV records.")
    date_col = _find_column(df, DATE_CANDIDATES)
    value_col = _find_column(df, VALUE_CANDIDATES)
    if date_col is None or value_col is None:
        raise ValueError("CSV must include a date/month column and a registrations/count column.")

    data = df[[date_col, value_col]].copy()
    data[date_col] = pd.to_datetime(data[date_col], errors="coerce")
    data[value_col] = pd.to_numeric(data[value_col], errors="coerce")
    data = data.dropna()
    data = data[data[value_col] >= 0]
    if data.empty:
        raise ValueError("No valid date and non-negative registration values found.")

    data["month"] = data[date_col].dt.to_period("M").dt.to_timestamp()
    series = data.groupby("month")[value_col].sum().sort_index()
    full_index = pd.date_range(series.index.min(), series.index.max(), freq="MS")
    series = series.reindex(full_index, fill_value=0).astype(float)
    series.index.name = "date"
    series.name = "registrations"
    return series.to_frame()


def _fit_hw(train, steps):
    if len(train) >= 24:
        model = ExponentialSmoothing(
            train,
            trend="add",
            seasonal="add",
            seasonal_periods=12,
            initialization_method="estimated",
        ).fit(optimized=True)
    else:
        model = ExponentialSmoothing(
            train,
            trend="add",
            seasonal=None,
            initialization_method="estimated",
        ).fit(optimized=True)
    pred = model.forecast(steps)
    return pred.clip(lower=0)


def forecast_ev_registrations(monthly_df, horizon_years=3, scenario_pct=0.0):
    series = monthly_df["registrations"].astype(float)
    steps = int(horizon_years * 12)
    metrics = {}
    model_name = "Holt-Winters Exponential Smoothing"

    if len(series) >= 30:
        train, test = series.iloc[:-12], series.iloc[-12:]
        try:
            validation = _fit_hw(train, len(test))
            metrics = {
                "MAE": float(mean_absolute_error(test, validation)),
                "RMSE": float(np.sqrt(mean_squared_error(test, validation))),
            }
        except Exception:
            metrics = {}

    try:
        baseline = _fit_hw(series, steps)
    except Exception:
        model_name = "Linear Trend (fallback)"
        x = np.arange(len(series))
        slope, intercept = np.polyfit(x, series.values, 1)
        future_x = np.arange(len(series), len(series) + steps)
        baseline = pd.Series(
            np.maximum(0, intercept + slope * future_x),
            index=pd.date_range(
                series.index[-1] + pd.offsets.MonthBegin(1), periods=steps, freq="MS"
            ),
        )

    multiplier = max(0.0, 1.0 + (scenario_pct / 100.0))
    adjusted = (baseline * multiplier).clip(lower=0)

    out = pd.DataFrame(
        {
            "baseline_predicted": baseline.values,
            "predicted": adjusted.values,
        },
        index=baseline.index,
    )
    out.index.name = "date"
    return out, metrics, model_name


def annual_summary(monthly_df, forecast_df):
    actual = monthly_df["registrations"].groupby(monthly_df.index.year).sum()
    predicted = forecast_df["predicted"].groupby(forecast_df.index.year).sum()
    years = sorted(set(actual.index).union(set(predicted.index)))
    out = pd.DataFrame(index=years)
    out.index.name = "year"
    out["registrations"] = actual
    out["predicted_registrations"] = predicted
    combined = actual.combine_first(predicted)
    out["growth_percent"] = combined.pct_change() * 100
    return out


def estimate_infrastructure_impact(
    annual_df,
    evs_per_charger=30,
    avg_charger_kw=5.0,
    coincidence_factor=0.25,
):
    """Convert annual predicted EV registrations into charging station and peak grid load needs."""
    future = annual_df[annual_df["predicted_registrations"].notna()].copy()
    if future.empty:
        return pd.DataFrame()

    future["new_evs_predicted"] = future["predicted_registrations"].round().astype(int)
    future["new_public_chargers_needed"] = np.ceil(
        future["new_evs_predicted"] / max(1, evs_per_charger)
    ).astype(int)
    # Peak added load in MW = (New EVs * avg kW draw * coincidence factor) / 1000
    future["added_peak_load_mw"] = (
        future["new_evs_predicted"] * avg_charger_kw * coincidence_factor / 1000.0
    ).round(2)
    future["cumulative_added_load_mw"] = future["added_peak_load_mw"].cumsum().round(2)
    return future[
        [
            "new_evs_predicted",
            "new_public_chargers_needed",
            "added_peak_load_mw",
            "cumulative_added_load_mw",
        ]
    ]
