"""
app.py — Streamlit dashboard for the crash-multiplier history.

Run:  streamlit run app.py

Tabs
  Overview    : KPI cards, time series with rolling mean, distribution and bands
  Distribution: fits, ECDF/survival, box plot, tail probabilities with CIs
  Randomness  : Ljung-Box, runs test, ADF, ACF/PACF, lag table, streaks, verdict
  Model       : holdout + walk-forward performance vs naive baselines, feature importance
  Predict next: next-round estimate and P(>=2x/5x/10x) with historical base rates
"""
from __future__ import annotations

from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import streamlit as st
from scipy import stats

import model as mdl
import stats_core as sc

ROOT = Path(__file__).resolve().parent
MODEL_PATH = ROOT / "model.joblib"

ACCENT = "#2563eb"
ACCENT2 = "#f97316"
GREY = "#64748b"
LIGHT = "#93c5fd"

st.set_page_config(
    page_title="Multiplier Sequence Lab",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1320px;}
      div[data-testid="stMetric"] {
          background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 12px;
          padding: 0.85rem 1rem 0.7rem 1rem;
      }
      div[data-testid="stMetricLabel"] p {font-size: 0.78rem; color: #475569;}
      div[data-testid="stMetricValue"] {font-size: 1.55rem;}
      h1 {letter-spacing: -0.02em;}
      .small-note {font-size: 0.82rem; color: #64748b;}
    </style>
    """,
    unsafe_allow_html=True,
)

plt.rcParams.update(
    {
        "figure.dpi": 110,
        "axes.grid": True,
        "grid.alpha": 0.28,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "font.size": 9.5,
        "axes.titlesize": 10.5,
        "axes.titleweight": "bold",
        "figure.facecolor": "white",
    }
)


# --------------------------------------------------------------------------- #
# Cached loaders
# --------------------------------------------------------------------------- #
@st.cache_data(show_spinner=False)
def get_data() -> pd.DataFrame:
    return sc.load_data()


@st.cache_resource(show_spinner=False)
def get_bundle() -> dict:
    return joblib.load(MODEL_PATH)


@st.cache_data(show_spinner=False)
def get_analysis() -> dict:
    df = get_data()
    return {
        "desc": sc.descriptive(df),
        "dist": sc.distribution_tests(df),
        "rnd": sc.randomness_tests(df),
        "lags": sc.lag_table(df, 10),
        "acf": sc.acf_pacf(df, 30),
        "bands": sc.band_table(df),
        "thresh": sc.threshold_table(df),
        "streaks": sc.streak_info(df),
        "surv": sc.survival_table(df),
        "gaps": sc.gap_stats(df),
        "rolling": sc.rolling_series(df, 10),
    }


# --------------------------------------------------------------------------- #
# Chart helpers
# --------------------------------------------------------------------------- #
def _style(ax, title: str = "", xlabel: str = "", ylabel: str = "") -> None:
    if title:
        ax.set_title(title)
    if xlabel:
        ax.set_xlabel(xlabel)
    if ylabel:
        ax.set_ylabel(ylabel)


def fig_timeseries(df: pd.DataFrame, rolling: pd.DataFrame) -> plt.Figure:
    fig, ax = plt.subplots(figsize=(12, 3.8))
    ax.plot(df["timestamp"], df["multiplier"], color=LIGHT, lw=0.9, marker="o", ms=3, label="multiplier")
    ax.plot(df["timestamp"], rolling["rolling_mean_10"], color=ACCENT, lw=2, label="rolling mean (10)")
    ax.plot(df["timestamp"], rolling["cum_mean"], color=ACCENT2, lw=1.6, ls="--", label="cumulative mean")
    ax.set_yscale("log")
    ax.set_ylabel("multiplier (log scale)")
    ax.legend(loc="upper right", fontsize=8, frameon=False, ncol=3)
    fig.autofmt_xdate()
    fig.tight_layout()
    return fig


def fig_hist_raw(df: pd.DataFrame) -> plt.Figure:
    x = df["multiplier"].to_numpy()
    fig, ax = plt.subplots(figsize=(6.4, 3.9))
    ax.hist(x[x <= 30], bins=40, color=ACCENT, alpha=0.88, edgecolor="white")
    ax.axvline(x.mean(), color=ACCENT2, ls="--", lw=1.5, label=f"mean {x.mean():.2f}x")
    ax.axvline(np.median(x), color=GREY, ls=":", lw=1.5, label=f"median {np.median(x):.2f}x")
    _style(ax, "Raw multiplier distribution (right-skewed)", "multiplier (above 30x omitted)", "rounds")
    ax.text(0.98, 0.95, f"{int((x > 30).sum())} rounds >30x not shown\n(max {x.max():.1f}x)",
            transform=ax.transAxes, ha="right", va="top", fontsize=8, color=GREY)
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    return fig


def fig_hist_log(df: pd.DataFrame, dist: dict) -> plt.Figure:
    lx = df["log_multiplier"].to_numpy()
    ln = dist["lognormal"]
    fig, ax = plt.subplots(figsize=(6.4, 3.9))
    ax.hist(lx, bins=30, color=ACCENT, alpha=0.88, edgecolor="white", density=True)
    grid = np.linspace(lx.min(), lx.max(), 200)
    ax.plot(grid, stats.norm.pdf(grid, ln["mu_log"], ln["sigma_log"]), color=ACCENT2, lw=2,
            label="fitted normal on log")
    _style(ax, "log(multiplier) vs fitted normal", "log(multiplier)", "density")
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    return fig


def fig_bands(bands: pd.DataFrame) -> plt.Figure:
    fig, ax = plt.subplots(figsize=(6.4, 3.9))
    bars = ax.bar(bands["band"], bands["count"], color=ACCENT, alpha=0.9)
    for rect, v in zip(bars, bands["count"]):
        ax.text(rect.get_x() + rect.get_width() / 2, v + 0.8, str(int(v)), ha="center", fontsize=8)
    _style(ax, "Rounds per multiplier band", "", "rounds")
    ax.tick_params(axis="x", rotation=40, labelsize=8)
    ax.set_ylim(0, bands["count"].max() * 1.18)
    fig.tight_layout()
    return fig


def fig_box(df: pd.DataFrame) -> plt.Figure:
    fig, ax = plt.subplots(figsize=(6.4, 1.9))
    ax.boxplot(df["multiplier"], orientation="horizontal", widths=0.5, patch_artist=True,
               boxprops=dict(facecolor="#bfdbfe", edgecolor=ACCENT),
               medianprops=dict(color=ACCENT2, lw=2),
               flierprops=dict(marker="o", markersize=3, markerfacecolor=GREY, alpha=0.6))
    _style(ax, "Box plot of multipliers", "multiplier", "")
    ax.set_yticks([])
    fig.tight_layout()
    return fig


def fig_ecdf(df: pd.DataFrame, dist: dict) -> plt.Figure:
    x = np.sort(df["multiplier"].to_numpy())
    n = len(x)
    ln = dist["lognormal"]
    tt = np.geomspace(1, x.max(), 200)
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    ax.step(x, np.arange(1, n + 1) / n, where="post", color=ACCENT, label="empirical CDF")
    ax.plot(tt, 1 - 1 / tt, color=ACCENT2, ls="--", lw=1.8, label="fair crash CDF 1 - 1/x")
    ax.plot(tt, stats.lognorm.cdf(tt, ln["sigma_log"], 0, np.exp(ln["mu_log"])),
            color=GREY, ls=":", lw=1.8, label="fitted log-normal CDF")
    ax.set_xscale("log")
    _style(ax, "ECDF vs candidate distributions", "multiplier (log scale)", "F(x)")
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    return fig


def fig_survival(surv: pd.DataFrame) -> plt.Figure:
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    ax.step(surv["t"], surv["survival"], where="post", color=ACCENT, label="empirical P(X >= t)")
    ax.plot(surv["t"], 1 / surv["t"], color=ACCENT2, ls="--", lw=1.8, label="fair crash law 1/t")
    ax.set_xscale("log")
    ax.set_yscale("log")
    _style(ax, "Tail survival: empirical vs 1/t", "t (multiplier)", "P(X >= t)")
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    return fig


def fig_acf(ap: dict) -> plt.Figure:
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.4))
    for i, key in enumerate(["acf", "pacf"]):
        ax[i].stem(ap["lags"], ap[key], basefmt=" ")
        ax[i].axhline(ap["band"], color=ACCENT2, ls="--", lw=1)
        ax[i].axhline(-ap["band"], color=ACCENT2, ls="--", lw=1)
        _style(ax[i], f"{key.upper()} of log multiplier", "lag (rounds)", "correlation")
    fig.tight_layout()
    return fig


def fig_importance(imp: pd.DataFrame, top: int = 12) -> plt.Figure:
    d = imp.head(top).iloc[::-1]
    fig, ax = plt.subplots(figsize=(7.4, 4.4))
    ax.barh(d["feature"], d["importance"], xerr=d["std"], color=ACCENT, alpha=0.9,
            error_kw=dict(ecolor=GREY, lw=1, capsize=2))
    _style(ax, "Feature importance (permutation, test set)", "increase in log-MAE when shuffled", "")
    ax.tick_params(axis="y", labelsize=8.5)
    fig.tight_layout()
    return fig


def fig_prob_compare(pred: dict) -> plt.Figure:
    keys = list(pred["probabilities"].keys())
    model_p = [pred["probabilities"][k]["model_prob"] for k in keys]
    hist_p = [pred["probabilities"][k]["historical_rate"] for k in keys]
    lo = [pred["probabilities"][k]["history_ci"][0] for k in keys]
    hi = [pred["probabilities"][k]["history_ci"][1] for k in keys]
    y = np.arange(len(keys))
    fig, ax = plt.subplots(figsize=(6.6, 3.2))
    ax.barh(y + 0.18, hist_p, height=0.34, color=GREY, alpha=0.85, label="historical rate")
    ax.errorbar(hist_p, y + 0.18, xerr=[np.array(hist_p) - np.array(lo), np.array(hi) - np.array(hist_p)],
                fmt="none", ecolor="#334155", capsize=3, lw=1.2)
    ax.barh(y - 0.18, model_p, height=0.34, color=ACCENT, alpha=0.9, label="model probability")
    ax.set_yticks(y, keys)
    ax.set_xlim(0, 1)
    _style(ax, "P(next multiplier >= threshold): model vs history", "probability", "")
    ax.legend(fontsize=8, frameon=False, loc="lower right")
    fig.tight_layout()
    return fig


# --------------------------------------------------------------------------- #
# Load
# --------------------------------------------------------------------------- #
df = get_data()
bundle = get_bundle()
an = get_analysis()
desc, dist, rnd, lagt, ap = an["desc"], an["dist"], an["rnd"], an["lags"], an["acf"]
bands, thresh, streaks, surv, rolling = an["bands"], an["thresh"], an["streaks"], an["surv"], an["rolling"]
split = bundle["split"]
honest = bundle["honest_summary"]

# --------------------------------------------------------------------------- #
# Header + sidebar
# --------------------------------------------------------------------------- #
st.title("Multiplier Sequence Lab")
st.caption(
    f"Crash-multiplier history · {len(df)} rounds · {desc['start']} → {desc['end']} "
    f"({desc['span_hours']:.2f} h) · source: {sc.DATA_PATH.name}"
)

st.warning(
    "**Responsible use.** This dashboard describes one hour of observed outcomes. The statistical tests "
    "show the sequence behaves like independent random draws, so no model here can reliably predict the "
    "next multiplier — the model is included to demonstrate and to *measure* that absence of signal. "
    "Do not use it to place real bets: crash games carry a house edge, so any staking strategy has a "
    "negative expected return regardless of the prediction."
)

with st.sidebar:
    st.header("Dataset")
    st.write(f"**{sc.DATA_PATH.name}**")
    st.write(f"{len(df)} rounds · {desc['span_hours']:.2f} h")
    st.write(f"Missing cells: **{df.attrs['cleaning']['missing_cells']}** · duplicates: **{df.attrs['cleaning']['duplicate_rows']}**")
    st.write(f"Gap between rounds: median **{an['gaps']['gap_median_s']:.0f}s** "
             f"(mean {an['gaps']['gap_mean_s']:.1f}s)")
    st.metric("Last recorded round", f"{df['multiplier'].iloc[-1]:.2f}x")
    st.caption(f"at {df['timestamp'].iloc[-1]}")
    st.divider()
    st.header("Model")
    st.write(f"Regressor: **{bundle['regressor']['name']}**")
    st.write(f"Features: **{len(bundle['features'])}** (lags, rolling stats, streaks, gaps)")
    st.write(f"Train / test: **{split['n_train']} / {split['n_test']}** rows (time-ordered)")
    st.write(f"Models stored in **model.joblib**")
    st.divider()
    st.caption("Rebuild everything: `python analysis.py` then `python model.py`, then `streamlit run app.py`.")

# --------------------------------------------------------------------------- #
# Tabs
# --------------------------------------------------------------------------- #
tab_overview, tab_dist, tab_random, tab_model, tab_predict = st.tabs(
    ["Overview", "Distribution", "Randomness", "Model", "Predict next"]
)

# ============================== OVERVIEW =================================== #
with tab_overview:
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Rounds", f"{desc['n']}")
    c2.metric("Mean", f"{desc['mean']:.2f}x")
    c3.metric("Median", f"{desc['median']:.2f}x")
    c4.metric("Maximum", f"{desc['max']:.2f}x")
    c5.metric("P(X ≥ 2x)", f"{100 * float(thresh.loc[thresh['threshold'] == 2.0, 'empirical_prob'].iloc[0]):.1f}%")
    c6.metric("Last round", f"{df['multiplier'].iloc[-1]:.2f}x")

    st.pyplot(fig_timeseries(df, rolling))

    col_a, col_b = st.columns(2)
    with col_a:
        st.pyplot(fig_hist_raw(df))
    with col_b:
        st.pyplot(fig_bands(bands))

    with st.expander("Descriptive statistics (full)"):
        q = pd.DataFrame({"quantile": list(desc["quantiles"].keys()), "value": list(desc["quantiles"].values())})
        q["multiplier"] = q["value"].map(lambda v: f"{v:.3f}x")
        left, right = st.columns(2)
        with left:
            st.dataframe(q[["quantile", "multiplier"]], hide_index=True, width="stretch")
        with right:
            stats_df = pd.DataFrame(
                {
                    "statistic": ["n", "mean", "median", "std", "IQR", "min", "max", "CV",
                                  "geometric mean", "skewness", "excess kurtosis", "distinct values"],
                    "value": [str(desc["n"]), f"{desc['mean']:.4f}", f"{desc['median']:.4f}",
                              f"{desc['std']:.4f}", f"{desc['iqr']:.4f}", f"{desc['min']:.4f}",
                              f"{desc['max']:.4f}", f"{desc['cv']:.4f}", f"{desc['geometric_mean']:.4f}",
                              f"{desc['skewness']:.4f}", f"{desc['kurtosis_excess']:.4f}",
                              str(desc["unique_values"])],
                }
            )
            st.dataframe(stats_df, hide_index=True, width="stretch")
        st.caption(
            "The distribution is extremely right-skewed (skewness 5.18, excess kurtosis 32.3): "
            "the median is 2.03x while the mean is pulled to 4.77x by rare large crashes. "
            "The 1st and 5th percentiles are at the 1.00x–1.02x floor."
        )

# ============================== DISTRIBUTION =============================== #
with tab_dist:
    st.markdown("##### Shape and fit")
    col_a, col_b = st.columns(2)
    with col_a:
        st.pyplot(fig_hist_log(df, dist))
    with col_b:
        st.pyplot(fig_ecdf(df, dist))

    col_a, col_b = st.columns(2)
    with col_a:
        st.pyplot(fig_survival(surv))
    with col_b:
        st.pyplot(fig_box(df))

    ln = dist["lognormal"]
    fit_rows = [
        {"model": "Log-normal on multiplier", "details": f"mu={ln['mu_log']:.3f}, sigma={ln['sigma_log']:.3f} "
         f"(implied median {ln['implied_median']:.2f}x, mean {ln['implied_mean']:.2f}x)",
         "test": "KS", "stat": ln["ks_stat"], "p_value": ln["ks_p"],
         "conclusion": "rejected at 5%" if ln["ks_p"] < 0.05 else "not rejected"},
        {"model": "Normal on log(multiplier)", "details": "same fit expressed on the log scale",
         "test": "KS", "stat": dist["normal_on_log"]["ks_stat"], "p_value": dist["normal_on_log"]["ks_p"],
         "conclusion": "rejected at 5%" if dist["normal_on_log"]["ks_p"] < 0.05 else "not rejected"},
        {"model": "Normality of log(multiplier)", "details": "Shapiro-Wilk",
         "test": "Shapiro-Wilk", "stat": dist["shapiro_log"]["stat"], "p_value": dist["shapiro_log"]["p"],
         "conclusion": "log-normal rejected"},
        {"model": "Fair crash law  F(x) = 1 - 1/x", "details": "P(X >= x) = 1/x, x >= 1",
         "test": "KS", "stat": dist["fair_crash_cdf"]["ks_stat"], "p_value": dist["fair_crash_cdf"]["ks_p"],
         "conclusion": "consistent with data" if dist["fair_crash_cdf"]["ks_p"] >= 0.05 else "rejected at 5%"},
    ]
    fit_df = pd.DataFrame(fit_rows)
    st.markdown("##### Distribution fit tests")
    st.dataframe(
        fit_df, hide_index=True, width="stretch",
        column_config={
            "model": st.column_config.TextColumn("candidate distribution", width="medium"),
            "details": st.column_config.TextColumn("parameters / form", width="large"),
            "stat": st.column_config.NumberColumn("statistic", format="%.4f"),
            "p_value": st.column_config.NumberColumn("p-value", format="%.4g"),
        },
    )
    st.caption(
        f"The log-normal is clearly rejected (KS p={ln['ks_p']:.2g}; the log values are strongly "
        f"left-skewed, not normal). The data is statistically indistinguishable from the fair crash law "
        f"1 - 1/x (KS D={dist['fair_crash_cdf']['ks_stat']:.3f}, p={dist['fair_crash_cdf']['ks_p']:.2f}), "
        f"with a Hill tail index of {dist['tail_index']['xmin_2']['hill_alpha']:.2f} for x>=2 "
        "(a 1/x tail has alpha = 1.00)."
    )

    st.markdown("##### Tail probabilities  P(next multiplier >= t)")
    th_show = thresh.copy()
    th_show["empirical"] = th_show["empirical_prob"].map(lambda v: f"{100 * v:.1f}%")
    th_show["95% CI"] = th_show.apply(
        lambda r: f"[{100 * r['ci_low']:.1f}%, {100 * r['ci_high']:.1f}%]", axis=1
    )
    th_show["fair crash 1/t"] = th_show["theoretical_1_over_t"].map(lambda v: f"{100 * v:.1f}%")
    st.dataframe(
        th_show[["threshold", "count_ge", "empirical", "95% CI", "fair crash 1/t"]]
        .rename(columns={"threshold": "threshold (x)", "count_ge": "rounds >="}),
        hide_index=True, width="stretch",
    )
    st.caption(
        "Empirical tail rates sit inside the 95% Wilson intervals of the fair 1/t benchmark at every "
        "threshold from 1.5x to 50x — e.g. P(>=2x) = 51.5% [44.6%, 58.4%] vs 50.0% theoretical, "
        "P(>=5x) = 19.4% [14.5%, 25.5%] vs 20.0%. That is the signature of n fair, memoryless rounds."
    )

# ============================== RANDOMNESS ================================= #
with tab_random:
    verdict = sc.predictability_verdict(rnd, lagt, dist, desc)
    st.info("**Verdict — " + verdict + "**")

    t = rnd["table"].copy()
    t["significant at 5%"] = np.where(t["significant_5pct"], "yes", "no")
    t = t.rename(columns={"test": "test", "statistic": "statistic", "p_value": "p-value",
                          "null": "null hypothesis"})
    dep_mask = ~t["test"].str.startswith("ADF")
    n_dep = int(dep_mask.sum())
    n_dep_sig = int((t.loc[dep_mask, "significant at 5%"] == "yes").sum())
    st.markdown("##### Test results")
    st.dataframe(
        t[["test", "null hypothesis", "statistic", "p-value", "significant at 5%"]],
        hide_index=True, width="stretch",
        column_config={
            "statistic": st.column_config.NumberColumn(format="%.3f"),
            "p-value": st.column_config.NumberColumn(format="%.4g"),
        },
    )
    st.caption(
        f"{n_dep_sig} of {n_dep} dependence tests are significant at 5%. "
        "The ADF rows reject a unit root — that means the series is stationary (no persistent memory), "
        "which also argues against predictability. A non-significant Ljung-Box / runs test means "
        "we cannot reject 'independent random draws'."
    )

    st.markdown("##### Autocorrelation of log multiplier")
    st.pyplot(fig_acf(ap))
    lags_show = lagt.copy()
    lags_show["pearson_r"] = lags_show["pearson_r"].map(lambda v: f"{v:+.3f}")
    lags_show["pearson_p"] = lags_show["pearson_p"].map(lambda v: f"{v:.3f}")
    lags_show["spearman_r"] = lags_show["spearman_r"].map(lambda v: f"{v:+.3f}")
    lags_show["spearman_p"] = lags_show["spearman_p"].map(lambda v: f"{v:.3f}")
    st.dataframe(lags_show, hide_index=True, width="stretch")
    st.caption(
        "Bars inside the dashed ±1.96/√n band are indistinguishable from noise. At lag 7 the Pearson "
        "correlation is +0.175 (p=0.016); with 10 lags tested, roughly 0.5 false positives are expected "
        "by chance and this does not replicate under Spearman or under walk-forward evaluation."
    )

    st.markdown("##### Conditional behaviour and streaks")
    col_a, col_b = st.columns(2)
    cond = rnd["conditional"]
    with col_a:
        st.metric("P(next ≥ 2x | previous < 2x)", f"{100 * cond['p_next_ge2_given_prev_low']:.1f}%",
                  help=f"n={cond['n_prev_low']}")
        st.metric("P(next ≥ 2x | previous ≥ 2x)", f"{100 * cond['p_next_ge2_given_prev_high']:.1f}%",
                  help=f"n={cond['n_prev_high']}")
        st.caption(f"Difference not significant: Fisher exact p={cond['fisher_p']:.2f} "
                   f"(odds ratio {cond['fisher_odds_ratio']:.2f}).")
        st.metric("Longest sub-2x run", f"{streaks['longest_low_run']} rounds")
        st.metric("Longest ≥2x run", f"{streaks['longest_high_run']} rounds")
        st.caption(f"Observed runs: {streaks['observed_runs']} vs {streaks['expected_runs_if_random']:.1f} "
                   "expected if rounds were independent.")
    with col_b:
        st.markdown("**P(next ≥ 2x) after k consecutive sub-2x rounds**")
        cs = streaks["conditional_table"].copy()
        cs["p_next_ge2"] = cs["p_next_ge2"].map(lambda v: f"{100 * v:.1f}%")
        cs["95% CI"] = cs.apply(lambda r: f"[{100 * r['ci_low']:.1f}%, {100 * r['ci_high']:.1f}%]", axis=1)
        st.dataframe(cs[["k_consecutive_low", "n_cases", "wins", "p_next_ge2", "95% CI"]],
                     hide_index=True, width="stretch")
        st.caption("Flat around 47% regardless of streak length — no 'due' or 'hot' effect.")
        tr = rnd["trend"]
        st.markdown("**Trend**")
        st.write(f"OLS slope of log multiplier: {tr['slope_log_per_round']:+.5f} per round "
                 f"(R²={tr['r_squared']:.4f}, p={tr['p_value']:.2f}) — no drift over the hour.")

# ============================== MODEL ====================================== #
with tab_model:
    if honest["model_beats_baseline"]:
        st.success(
            f"Best model ({bundle['regressor']['name']}) beats the best baseline "
            f"({honest['best_baseline']}) on holdout log-MAE: "
            f"{honest['best_model_mae_log']:.3f} vs {honest['best_baseline_mae_log']:.3f}."
        )
    else:
        st.error(
            f"**The model does not beat a naive baseline.** Best regressor "
            f"({bundle['regressor']['name']}) has holdout MAE(log) = {honest['best_model_mae_log']:.3f}, "
            f"while simply predicting the training median achieves {honest['best_baseline_mae_log']:.3f}. "
            "Classification AUCs are near 0.5. This is the expected result for a memoryless sequence and "
            "is reported here rather than hidden: the model is a diagnostic, not a forecasting tool."
        )

    st.caption(
        f"Setup: {split['n_rows']} usable rows, {len(bundle['features'])} causal features, "
        f"time-ordered split {split['n_train']} train ({split['train_start']} → {split['train_end']}) / "
        f"{split['n_test']} test ({split['test_start']} → {split['test_end']}). "
        "Target = log(multiplier); no shuffling. Features for round t use only rounds < t."
    )

    st.markdown("##### Regression — holdout metrics (sorted by log-scale MAE)")
    reg = pd.DataFrame(bundle["regression_metrics"])
    reg["type"] = np.where(reg["is_baseline"], "baseline", "model")
    reg = reg.sort_values("mae_log")
    reg_show = reg[["model", "type", "mae_log", "rmse_log", "r2_log", "mae_raw", "rmse_raw", "r2_raw"]].rename(
        columns={"mae_log": "MAE (log)", "rmse_log": "RMSE (log)", "r2_log": "R² (log)",
                 "mae_raw": "MAE (x)", "rmse_raw": "RMSE (x)", "r2_raw": "R² (x)"}
    )
    st.dataframe(
        reg_show, hide_index=True, width="stretch",
        column_config={c: st.column_config.NumberColumn(format="%.4f") for c in
                       ["MAE (log)", "RMSE (log)", "R² (log)", "MAE (x)", "RMSE (x)", "R² (x)"]},
    )
    st.caption(
        "Raw-scale R² is negative for every model because one 81x round dominates the variance; "
        "the log scale is the meaningful yardstick. RandomForest and HistGradientBoosting land within "
        "noise of the train-median baseline; Ridge is worse."
    )

    st.markdown("##### Walk-forward validation (5 expanding folds, no leakage)")
    wf = pd.DataFrame(bundle["walk_forward"]).rename(
        columns={"model": "model", "wf_mae_raw_mean": "MAE raw (mean)",
                 "wf_mae_raw_std": "MAE raw ±", "wf_mae_log_mean": "MAE log (mean)",
                 "wf_mae_log_std": "MAE log ±", "wf_r2_log_mean": "R² log (mean)",
                 "wf_folds": "folds"}
    )
    st.dataframe(
        wf, hide_index=True, width="stretch",
        column_config={c: st.column_config.NumberColumn(format="%.3f") for c in
                       ["MAE raw (mean)", "MAE log (mean)", "R² log (mean)"]},
    )
    st.caption(
        "Across five expanding folds the train-median baseline still has the lowest mean log-MAE "
        f"({wf.loc[wf['model'] == 'Baseline: train median', 'MAE log (mean)'].iloc[0]:.3f}); "
        "every learned model is equal or worse. No fold shows stable out-of-sample skill."
    )

    st.markdown("##### Classification — P(next multiplier ≥ threshold)")
    for key in ["2", "5", "10"]:
        cm = bundle["classification_metrics"][key]
        clf_tab = pd.DataFrame(cm["rows"])[["model", "is_baseline", "accuracy", "auc", "brier"]].sort_values(
            "auc", ascending=False
        )
        clf_tab["type"] = np.where(clf_tab["is_baseline"], "baseline", "model")
        st.markdown(
            f"**≥ {key}x** — test positives {cm['test_positive_rate'] * 100:.0f}% "
            f"({int(round(cm['test_positive_rate'] * cm['test_n']))}/{cm['test_n']} rounds), "
            f"train base rate {cm['train_base_rate'] * 100:.1f}%, selected: {cm['selected']}"
        )
        st.dataframe(
            clf_tab[["model", "type", "accuracy", "auc", "brier"]], hide_index=True, width="stretch",
            column_config={c: st.column_config.NumberColumn(format="%.3f") for c in ["accuracy", "auc", "brier"]},
        )
    st.caption(
        "A constant 'predict the training base rate' classifier scores AUC 0.50; the learned classifiers "
        "sit between 0.28 and 0.69 across thresholds — i.e. no better than a coin flip, and sometimes worse. "
        "The 10x classifier sees only 6 positive test rounds, so its AUC is essentially noise."
    )

    st.markdown("##### Feature importance — best regressor")
    st.pyplot(fig_importance(pd.DataFrame(bundle["feature_importance"])))
    st.caption(
        "Importance is the increase in test log-MAE when a feature is shuffled (30 repeats, error bars = std). "
        "With no signal present, importances are tiny and unstable: top features change between splits. "
        "Note: a round's own timestamp gap was deliberately excluded — it is only known after the round ends "
        "and would leak the outcome (it produced a spurious R² of 0.99 during development)."
    )

# ============================== PREDICT ==================================== #
with tab_predict:
    pred = mdl.predict_next(df, bundle)
    probs = pred["probabilities"]

    st.markdown("##### Next-round estimate")
    st.caption(
        f"Using all {pred['rounds_used']} rounds; last observed round {pred['last_multiplier']:.2f}x at "
        f"{pred['last_timestamp']}. The next row's features are built causally from the history only."
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Predicted multiplier (median)", f"{pred['predicted_multiplier']:.2f}x")
    c2.metric("Estimated expected value", f"{pred['expected_multiplier']:.2f}x",
              help=f"exp(prediction) × smearing factor {pred['smearing_factor']:.3f} (Duan), "
                   "estimated from training residuals")
    c3.metric("80% prediction interval",
              f"{pred['interval_80'][0]:.2f}x – {pred['interval_80'][1]:.2f}x")
    c4.metric("Naive 'last value' forecast", f"{pred['naive_last_multiplier']:.2f}x")

    st.markdown("##### Probability of exceeding a threshold")
    prob_rows = []
    for k, p in probs.items():
        prob_rows.append(
            {
                "threshold": k,
                "model probability": f"{100 * p['model_prob']:.1f}%",
                "classifier": p["classifier"],
                "historical rate": f"{100 * p['historical_rate']:.1f}%",
                "historical 95% CI": f"[{100 * p['history_ci'][0]:.1f}%, {100 * p['history_ci'][1]:.1f}%]",
                "rounds >=": f"{p['history_count']}/{p['history_n']}",
                "classifier test AUC": f"{p['classifier_test_auc']:.2f}",
            }
        )
    st.dataframe(pd.DataFrame(prob_rows), hide_index=True, width="stretch")

    col_a, col_b = st.columns([1.15, 1])
    with col_a:
        st.pyplot(fig_prob_compare(pred))
    with col_b:
        st.markdown("**How to read this**")
        st.markdown(
            "- The model probability is nearly the historical base rate at 2x and 5x — the classifier has "
            "found no signal, which matches the statistical tests.\n"
            "- The **historical rate with its Wilson interval** is the better-calibrated estimate. "
            "At 10x the classifier (6 positive test cases) outputs a much lower number than the observed "
            "9.7%; trust neither over the 19/196 base rate.\n"
            "- The 80% interval uses test-set residual quantiles; it is wide and skewed by design.\n"
            "- 196 rounds is a small sample: these rates carry ±5–10 percentage points of uncertainty."
        )

    st.error(
        "**Do not bet on this.** Even a perfect median forecast is not a winning strategy: in a crash game "
        "the payout is set so that expected value is negative (roughly 1–3% house edge per round), and a "
        "prediction of e.g. 2x does not mean the next round will reach 2x with certainty — the 80% interval "
        "above already spans most of the plausible outcomes. Past multipliers do not change the odds."
    )

    with st.expander("Model details and assumptions"):
        st.markdown(
            f"- **Features ({len(bundle['features'])}):** lags 1–5 (raw and log), rolling mean/std over 5/10/20, "
            "rolling median/max over 10, fraction of last 10 rounds ≥2x and ≥5x, consecutive sub-2x and ≥2x "
            "streaks, previous-round-below-2 flag, previous round's gap and 10-round mean gap, round index "
            "and minutes since start.\n"
            f"- **Regressor:** {bundle['regressor']['name']} trained on log(multiplier); the point forecast is "
            "exp(prediction) — a median, not a mean. The expected-value estimate applies a Duan smearing "
            f"factor of {pred['smearing_factor']:.3f} learned from training residuals.\n"
            "- **Classifiers:** one binary model per threshold (2x, 5x, 10x); the selected model per threshold "
            "is the one with the highest holdout AUC among LogisticRegression, RandomForest and "
            "HistGradientBoosting.\n"
            f"- **Split:** {split['n_rows']} usable rows after 19 dropped for rolling windows; "
            f"{split['n_train']} train / {split['n_test']} test, time-ordered.\n"
            "- **Leakage control:** all features are shifted by at least one round; the current round's "
            "timestamp and gap are never used because duration reveals the multiplier.\n"
            "- **Caveat:** the sample is a single hour of one table; it cannot establish the generator's "
            "fairness, only that this sample is consistent with 1/x."
        )








