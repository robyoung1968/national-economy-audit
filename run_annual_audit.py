import datetime
import json
import os
import requests


def fetch_fred_data(series_id):
    api_key = os.environ.get("FRED_API_KEY")
    url = (
        f"https://api.stlouisfed.org/fred/series/observations"
        f"?series_id={series_id}&api_key={api_key}&file_type=json"
        f"&sort_order=desc&observation_start=2008-01-01"
    )
    try:
        res = requests.get(url, timeout=30)
        res.raise_for_status()
        return res.json().get("observations", [])
    except Exception as e:
        print(f"Error fetching {series_id}: {e}")
        return []


def aggregate_yearly(observations, mode="average", return_counts=False):
    yearly_map = {}
    for obs in observations:
        val = obs.get("value")
        if val in (None, ".", ""):
            continue
        year = obs["date"][:4]
        yearly_map.setdefault(year, []).append(float(val))

    final_data = {}
    counts = {}
    for year, values in yearly_map.items():
        if not values:
            continue
        counts[year] = len(values)
        if mode == "sum":
            final_data[year] = sum(values)
        else:
            final_data[year] = sum(values) / len(values)

    return (final_data, counts) if return_counts else final_data


def annualize_ytd(value, months_reported):
    if 0 < months_reported < 12:
        return (value / months_reported) * 12
    return value


# --- FETCH DATA SERIES ---
gdp_nominal_obs = fetch_fred_data("GDP")      # Nominal GDP (billions, quarterly SAAR)
gdp_real_obs = fetch_fred_data("GDPC1")        # Real GDP (chained billions, quarterly SAAR)
total_trade_obs = fetch_fred_data("BOPGSTB")   # Total Goods & Services BOP balance (millions, monthly)

# Component Trade (Monthly Balance of Payments, millions)
goods_obs = fetch_fred_data("BOPGTB")
services_obs = fetch_fred_data("BOPSTB")

# --- AGGREGATE DATA BY YEAR ---
gdp_nom_final = aggregate_yearly(gdp_nominal_obs, mode="average")
gdp_real_final = aggregate_yearly(gdp_real_obs, mode="average")

total_raw, total_counts = aggregate_yearly(total_trade_obs, mode="sum", return_counts=True)
goods_raw, goods_counts = aggregate_yearly(goods_obs, mode="sum", return_counts=True)
services_raw, services_counts = aggregate_yearly(services_obs, mode="sum", return_counts=True)

# Dynamic calculation check for the active calendar year
current_year = str(datetime.datetime.now().year)

annual_economy = []
for year in sorted(gdp_nom_final.keys(), reverse=True):
    g_val = goods_raw.get(year, 0.0) / 1000.0
    s_val = services_raw.get(year, 0.0) / 1000.0
    has_total = year in total_raw
    t_val = total_raw.get(year, 0.0) / 1000.0 if has_total else (g_val + s_val)

    # Handle Current-Year Linear Annualization for Monthly Subsets
    is_annualized = False
    if year == current_year:
        g_months = goods_counts.get(year, 0)
        s_months = services_counts.get(year, 0)
        t_months = total_counts.get(year, 0)

        if 0 < g_months < 12:
            g_val = annualize_ytd(g_val, g_months)
            is_annualized = True
        if 0 < s_months < 12:
            s_val = annualize_ytd(s_val, s_months)
            is_annualized = True

        if has_total:
            if 0 < t_months < 12:
                t_val = annualize_ytd(t_val, t_months)
                is_annualized = True
        else:
            # Keep fallback strictly additive when BOPGSTB is absent
            t_val = g_val + s_val

    # Calculate inflation-adjusted Real Headline growth rate
    real_growth = 0.0
    current_real = gdp_real_final.get(year)
    prev_year = str(int(year) - 1)
    prev_real = gdp_real_final.get(prev_year)

    if current_real and prev_real:
        real_growth = (current_real - prev_real) / prev_real

    annual_economy.append({
        "year": year,
        "gdp_nominal": gdp_nom_final.get(year, 0.0),
        "gdp_growth_real": real_growth,
        "trade_total": t_val,
        "trade_goods": g_val,
        "trade_services": s_val,
        "trade_is_annualized": is_annualized,
    })

# --- PIPELINE DEPLOYMENT WRITE ---
# Saved straight to the root directory file to match repository setup
with open("annual_data.json", "w") as f:
    json.dump(annual_economy, f, indent=4)

print(
    f"Annual Update Complete: {len(annual_economy)} records. "
    f"Sample 2024 Real Growth: {gdp_real_final.get('2024')}"
)
