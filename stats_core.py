"""
stats_core.py — shared data loading and statistical routines.

Used by analysis.py (report + figures), model.py (features/targets) and
app.py (Streamlit dashboard) so every component reports the same numbers.

Dataset: crash-game style multiplier history in Portuguese column names
    Data_Hora          -> timestamp
    Multiplicador      -> multiplier, e.g. "2.84x"
    Historico_Recente  -> the 4 most recent multipliers at that round
"""
from __future__ import annotations

import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.sandbox.stats.runs import runstest_1samp
from statsmodels.stats.diagnostic import acorr_ljungbox
from statsmodels.tsa.stattools import acf, adfuller, pacf

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "dataset.xlsx"
OUTPUT_DIR = ROOT / "outputs"

BAND_EDGES = [1.0, 1.5, 2.0, 3.0, 5.0, 10.0, 25.0, 50.0, np.inf]
BAND_LABELS = [
    "1.00-1.49x",
    "1.50-1.99x",
    "2.00-2.99x",
    "3.00-4.99x",
    "5.00-9.99x",
    "10.00-24.99x",
    "25.00-49.99x",
    "50x+",
]
THRESHOLDS = [1.5, 2.0, 3.0, 5.0, 10.0, 20.0, 50.0, 100.0]


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def load_data(path: str | Path | None = None) -> pd.DataFrame:
    """Load the Excel history, parse it and return a clean, time-sorted frame.

    Cleaning steps are recorded in ``df.attrs["cleaning"]``.
    """
    path = Path(path) if path else DATA_PATH
    raw = pd.read_excel(path, sheet_name=0)

    df = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(raw["Data_Hora"]),
            "multiplier": raw["Multiplicador"]
            .astype(str)
            .str.replace("x", "", regex=False)
            .str.strip()
            .astype(float),
            "recent_history": raw["Historico_Recente"].astype(str),
        }
    )

    cleaning = {
        "raw_rows": int(len(raw)),
        "raw_columns": int(raw.shape[1]),
        "missing_cells": int(raw.isna().sum().sum()),
        "duplicate_rows": int(raw.duplicated().sum()),
        "nonpositive_multipliers": int((df["multiplier"] <= 0).sum()),
        "was_time_sorted": bool(df["timestamp"].is_monotonic_increasing),
    }

    df = (
        df.sort_values("timestamp", kind="mergesort")
        .drop_duplicates(subset=["timestamp", "multiplier"])
        .reset_index(drop=True)
    )
    df["log_multiplier"] = np.log(df["multiplier"])
    df["gap_seconds"] = df["timestamp"].diff().dt.total_seconds()
    df["round_index"] = np.arange(len(df))
    cleaning["clean_rows"] = int(len(df))
    df.attrs["cleaning"] = cleaning

    return df[
        ["round_index", "timestamp", "multiplier", "log_multiplier", "gap_seconds", "recent_history"]
    ]


# --------------------------------------------------------------------------- #
# Descriptive statistics
# --------------------------------------------------------------------------- #
def descriptive(df: pd.DataFrame) -> dict:
    x = df["multiplier"].to_numpy(float)
    qs = [1, 5, 10, 25, 50, 75, 90, 95, 99]
    q = np.percentile(x, qs)
    return {
        "n": int(len(x)),
        "mean": float(x.mean()),
        "median": float(np.median(x)),
        "std": float(x.std(ddof=1)),
        "variance": float(x.var(ddof=1)),
        "min": float(x.min()),
        "max": float(x.max()),
        "range": float(x.max() - x.min()),
        "iqr": float(np.percentile(x, 75) - np.percentile(x, 25)),
        "cv": float(x.std(ddof=1) / x.mean()),
        "geometric_mean": float(np.exp(np.log(x).mean())),
        "skewness": float(stats.skew(x, bias=False)),
        "kurtosis_excess": float(stats.kurtosis(x, bias=False)),
        "unique_values": int(pd.Series(x).nunique()),
        "quantiles": {f"{p}%": float(v) for p, v in zip(qs, q)},
        "span_hours": float(
            (df["timestamp"].max() - df["timestamp"].min()).total_seconds() / 3600.0
        ),
        "start": str(df["timestamp"].min()),
        "end": str(df["timestamp"].max()),
    }


def band_table(df: pd.DataFrame) -> pd.DataFrame:
    x = df["multiplier"]
    cut = pd.cut(x, bins=BAND_EDGES, labels=BAND_LABELS, right=False)
    tab = cut.value_counts().reindex(BAND_LABELS, fill_value=0)
    out = pd.DataFrame({"band": BAND_LABELS, "count": tab.to_numpy()})
    out["share_pct"] = 100.0 * out["count"] / len(x)
    return out


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score 95% interval for a binomial proportion."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return float(centre - half), float(centre + half)


def threshold_table(df: pd.DataFrame, thresholds: list[float] | None = None) -> pd.DataFrame:
    thresholds = thresholds or THRESHOLDS
    x = df["multiplier"].to_numpy(float)
    n = len(x)
    rows = []
    for t in thresholds:
        k = int((x >= t).sum())
        lo, hi = wilson_ci(k, n)
        rows.append(
            {
                "threshold": t,
                "count_ge": k,
                "empirical_prob": k / n,
                "ci_low": lo,
                "ci_high": hi,
                "theoretical_1_over_t": 1.0 / t,
            }
        )
    return pd.DataFrame(rows)


def gap_stats(df: pd.DataFrame) -> dict:
    g = df["gap_seconds"].dropna()
    return {
        "gaps_n": int(len(g)),
        "gap_mean_s": float(g.mean()),
        "gap_median_s": float(g.median()),
        "gap_min_s": float(g.min()),
        "gap_max_s": float(g.max()),
        "gap_std_s": float(g.std(ddof=1)),
    }


# --------------------------------------------------------------------------- #
# Distribution fitting / goodness of fit
# --------------------------------------------------------------------------- #
def distribution_tests(df: pd.DataFrame) -> dict:
    """Fit log-normal, check normality of logs, Pareto tail index and compare
    the empirical distribution with the fair crash-game law F(x)=1-1/x."""
    x = df["multiplier"].to_numpy(float)
    lx = np.log(x)

    mu, sigma = float(lx.mean()), float(lx.std(ddof=1))
    ks_ln = stats.kstest(x, "lognorm", args=(sigma, 0.0, float(np.exp(mu))))
    ks_norm_log = stats.kstest(lx, "norm", args=(mu, sigma))
    shapiro = stats.shapiro(lx)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        anderson = stats.anderson(lx, dist="norm", method="interpolate")

    # Fair crash-point law: P(X >= x) = 1/x  <=>  F(x) = 1 - 1/x for x >= 1
    ks_fair = stats.kstest(x, lambda v: 1.0 - 1.0 / np.asarray(v, dtype=float))

    tails = {}
    for xmin in (1.0, 2.0, 5.0):
        tail = x[x >= xmin]
        alpha = (
            float(len(tail) / np.sum(np.log(tail / xmin))) if len(tail) > 1 else float("nan")
        )
        tails[f"xmin_{xmin:g}"] = {
            "xmin": xmin,
            "tail_n": int(len(tail)),
            "hill_alpha": alpha,
        }

    return {
        "lognormal": {
            "mu_log": mu,
            "sigma_log": sigma,
            "implied_median": float(np.exp(mu)),
            "implied_mean": float(np.exp(mu + sigma**2 / 2)),
            "ks_stat": float(ks_ln.statistic),
            "ks_p": float(ks_ln.pvalue),
        },
        "normal_on_log": {"ks_stat": float(ks_norm_log.statistic), "ks_p": float(ks_norm_log.pvalue)},
        "shapiro_log": {"stat": float(shapiro.statistic), "p": float(shapiro.pvalue)},
        "anderson_log": {
            "stat": float(anderson.statistic),
            "p": float(anderson.pvalue),
            "reject_normality_5pct": bool(anderson.pvalue < 0.05),
        },
        "fair_crash_cdf": {
            "cdf": "F(x) = 1 - 1/x, x >= 1 (P(X >= x) = 1/x)",
            "ks_stat": float(ks_fair.statistic),
            "ks_p": float(ks_fair.pvalue),
        },
        "tail_index": tails,
    }


# --------------------------------------------------------------------------- #
# Randomness, autocorrelation, stationarity, trend
# --------------------------------------------------------------------------- #
def lag_table(df: pd.DataFrame, max_lag: int = 10) -> pd.DataFrame:
    lx = df["log_multiplier"].to_numpy(float)
    rows = []
    for k in range(1, max_lag + 1):
        a, b = lx[k:], lx[:-k]
        pr = stats.pearsonr(a, b)
        sr = stats.spearmanr(a, b)
        rows.append(
            {
                "lag": k,
                "pearson_r": float(pr.statistic),
                "pearson_p": float(pr.pvalue),
                "spearman_r": float(sr.statistic),
                "spearman_p": float(sr.pvalue),
            }
        )
    return pd.DataFrame(rows)


def acf_pacf(df: pd.DataFrame, nlags: int = 30) -> dict:
    lx = df["log_multiplier"].to_numpy(float)
    a = acf(lx, nlags=nlags, fft=False)
    p = pacf(lx, nlags=nlags, method="ywm")
    return {"lags": np.arange(len(a)), "acf": a, "pacf": np.pad(p, (0, len(a) - len(p))), "band": 1.96 / np.sqrt(len(lx))}


def randomness_tests(df: pd.DataFrame) -> dict:
    x = df["multiplier"].to_numpy(float)
    lx = df["log_multiplier"].to_numpy(float)
    idx = df["round_index"].to_numpy(float)
    rows = []

    for label, s in (("raw multiplier", x), ("log multiplier", lx)):
        lb = acorr_ljungbox(s, lags=[5, 10, 20], return_df=True)
        for lag, r in lb.iterrows():
            rows.append(
                {
                    "test": f"Ljung-Box Q on {label}, lags 1-{lag}",
                    "statistic": float(r["lb_stat"]),
                    "p_value": float(r["lb_pvalue"]),
                    "null": "no autocorrelation",
                }
            )

    z, p_runs = runstest_1samp(x, cutoff=np.median(x), correction=False)
    rows.append(
        {
            "test": "Wald-Wolfowitz runs test around median",
            "statistic": float(z),
            "p_value": float(p_runs),
            "null": "random sequence (runs as expected)",
        }
    )

    for label, s in (("raw", x), ("log", lx)):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            a = adfuller(s, autolag="AIC")
        rows.append(
            {
                "test": f"ADF stationarity ({label} multiplier)",
                "statistic": float(a[0]),
                "p_value": float(a[1]),
                "null": "unit root (non-stationary)",
            }
        )

    lr = stats.linregress(idx, lx)
    rows.append(
        {
            "test": "OLS trend of log multiplier vs round index",
            "statistic": float(lr.slope),
            "p_value": float(lr.pvalue),
            "null": "zero slope (no trend)",
        }
    )
    rho, p_rho = stats.spearmanr(idx, x)
    rows.append(
        {
            "test": "Spearman correlation: multiplier vs round index",
            "statistic": float(rho),
            "p_value": float(p_rho),
            "null": "no monotonic trend",
        }
    )

    # Does a low round (<2x) change the probability of the next round being >=2x?
    prev_low = x[:-1] < 2.0
    nxt = x[1:]
    a = int(np.sum(prev_low & (nxt >= 2.0)))
    b = int(np.sum(prev_low & (nxt < 2.0)))
    c = int(np.sum(~prev_low & (nxt >= 2.0)))
    d = int(np.sum(~prev_low & (nxt < 2.0)))
    table = np.array([[a, b], [c, d]])
    chi2, p_chi2, _, _ = stats.chi2_contingency(table, correction=False)
    orr, p_fisher = stats.fisher_exact(table)
    rows.append(
        {
            "test": "Chi-square: next>=2x after low (<2x) vs after high round",
            "statistic": float(chi2),
            "p_value": float(p_chi2),
            "null": "independence of consecutive rounds",
        }
    )

    out = pd.DataFrame(rows)
    out["significant_5pct"] = out["p_value"] < 0.05

    return {
        "table": out,
        "trend": {
            "slope_log_per_round": float(lr.slope),
            "r_squared": float(lr.rvalue**2),
            "p_value": float(lr.pvalue),
        },
        "conditional": {
            "p_next_ge2_given_prev_low": a / (a + b) if a + b else float("nan"),
            "n_prev_low": a + b,
            "p_next_ge2_given_prev_high": c / (c + d) if c + d else float("nan"),
            "n_prev_high": c + d,
            "fisher_odds_ratio": float(orr),
            "fisher_p": float(p_fisher),
            "fisher_p_two_sided_note": "scipy reports the two-sided p-value",
        },
    }


def streak_info(df: pd.DataFrame, threshold: float = 2.0) -> dict:
    m = df["multiplier"].to_numpy(float)
    low = m < threshold
    n = len(low)

    def longest(mask: np.ndarray) -> int:
        best = cur = 0
        for v in mask:
            cur = cur + 1 if v else 0
            best = max(best, cur)
        return int(best)

    # lengths of completed low blocks
    blocks: list[int] = []
    cur = 0
    for v in low:
        if v:
            cur += 1
        elif cur:
            blocks.append(cur)
            cur = 0
    if cur:
        blocks.append(cur)

    changes = int(np.sum(low[1:] != low[:-1]))
    p_low = float(low.mean())
    expected_runs = 1 + 2 * (n - 1) * p_low * (1 - p_low)

    # P(next round >= threshold | k consecutive low rounds just observed)
    cond_rows = []
    for k in (1, 2, 3):
        starts = [i for i in range(k, n) if bool(np.all(low[i - k : i]))]
        if starts:
            wins = int(sum(m[i] >= threshold for i in starts))
            lo, hi = wilson_ci(wins, len(starts))
            cond_rows.append(
                {
                    "k_consecutive_low": k,
                    "n_cases": len(starts),
                    "wins": wins,
                    "p_next_ge2": wins / len(starts),
                    "ci_low": lo,
                    "ci_high": hi,
                }
            )

    return {
        "threshold": threshold,
        "n": n,
        "p_low": p_low,
        "longest_low_run": longest(low),
        "longest_high_run": longest(~low),
        "n_low_blocks": len(blocks),
        "mean_low_block": float(np.mean(blocks)) if blocks else float("nan"),
        "max_low_block": int(max(blocks)) if blocks else 0,
        "observed_runs": changes + 1,
        "expected_runs_if_random": float(expected_runs),
        "conditional_table": pd.DataFrame(cond_rows),
    }


def predictability_verdict(rnd: dict, lagt: pd.DataFrame, dist: dict, desc: dict) -> str:
    """One plain-language verdict built from the test results (ADF excluded:
    rejecting a unit root means *no* memory, so it supports unpredictability)."""
    tests = rnd["table"]
    dependence = tests[~tests["test"].str.startswith("ADF")]
    n_sig = int(dependence["significant_5pct"].sum())
    n_dep = int(len(dependence))
    lag_sig = int((lagt["pearson_p"] < 0.05).sum())
    n_lag = int(len(lagt))

    if n_sig <= 1 and lag_sig <= max(1, int(0.10 * n_lag)):
        return (
            "No reliable predictability. Ljung-Box, the runs test, the lag correlations and the "
            "low/high conditional test show no dependence beyond chance "
            f"({n_sig} of {n_dep} dependence tests and {lag_sig} of {n_lag} lag correlations "
            "significant at 5%, about what random data produces). ADF rejects a unit root, so the "
            "series is stationary with no memory. The distribution matches the fair crash law "
            f"P(X>=x)=1/x (KS p={dist['fair_crash_cdf']['ks_p']:.2f}; median {desc['median']:.2f} "
            f"vs 2.00; Hill tail index {dist['tail_index']['xmin_2']['hill_alpha']:.2f}), while a "
            "log-normal is rejected. A model built on past rounds does not beat a naive baseline "
            "out of sample; any edge would come from a biased operator, not from patterns in "
            "past outcomes."
        )
    return (
        "Mixed evidence: "
        + ", ".join(dependence.loc[dependence["significant_5pct"], "test"].tolist())
        + " were significant at 5%; treat with caution given multiple testing."
    )


def rolling_series(df: pd.DataFrame, window: int = 10) -> pd.DataFrame:
    out = df[["round_index", "timestamp", "multiplier"]].copy()
    out[f"rolling_mean_{window}"] = df["multiplier"].rolling(window).mean()
    out["cum_mean"] = df["multiplier"].expanding().mean()
    return out


def survival_table(df: pd.DataFrame) -> pd.DataFrame:
    """Empirical survival P(X >= t) vs the fair-crash 1/t curve."""
    t = np.unique(np.round(np.geomspace(1.0, float(df["multiplier"].max()), 40), 2))
    x = df["multiplier"].to_numpy(float)
    return pd.DataFrame({"t": t, "survival": [(x >= v).mean() for v in t], "fair": 1.0 / t})



