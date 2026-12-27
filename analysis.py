"""
analysis.py — statistical analysis of the multiplier history.

Run:  python analysis.py
Outputs: printed report, PNG figures in ./outputs/ and outputs/analysis_results.json

Sections
  1. Data quality
  2. Descriptive statistics
  3. Distribution shape and fit (log-normal, Pareto tail, fair crash law)
  4. Multiplier bands and tail probabilities
  5. Time series, trend and rolling means
  6. Randomness: ACF/PACF, Ljung-Box, runs test, ADF, lag correlations
  7. Streaks and conditional behaviour
  8. Verdict: is the sequence predictable?
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

import stats_core as sc

OUT = sc.OUTPUT_DIR
OUT.mkdir(exist_ok=True)

plt.rcParams.update(
    {
        "figure.dpi": 110,
        "savefig.dpi": 140,
        "axes.grid": True,
        "grid.alpha": 0.3,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "font.size": 10,
    }
)
ACCENT = "#2563eb"
ACCENT2 = "#f97316"
GREY = "#64748b"


def save_json(obj, path: Path) -> None:
    def default(o):
        if isinstance(o, (np.floating, np.integer)):
            return o.item()
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, (pd.Timestamp,)):
            return str(o)
        raise TypeError(type(o))

    path.write_text(json.dumps(obj, indent=2, default=default), encoding="utf-8")


def main() -> None:
    df = sc.load_data()
    clean = df.attrs["cleaning"]
    n = len(df)

    # ---------------- 1. Data quality -----------------
    print("=" * 78)
    print("1. DATA QUALITY")
    print("=" * 78)
    for k, v in clean.items():
        print(f"  {k:26s}: {v}")
    print(f"  time span                 : {df['timestamp'].min()} -> {df['timestamp'].max()}")
    print(f"  unique multipliers        : {df['multiplier'].nunique()} of {n}")
    print(f"  most frequent values      : {df['multiplier'].value_counts().head(5).to_dict()}")
    gaps = sc.gap_stats(df)
    print(f"  gap between rounds (s)    : mean {gaps['gap_mean_s']:.1f}, median {gaps['gap_median_s']:.1f}, "
          f"min {gaps['gap_min_s']:.0f}, max {gaps['gap_max_s']:.0f}")
    # confirm the Historico_Recente column agrees with the sequence itself
    m = df["multiplier"].to_numpy()
    mismatch = 0
    for i in range(4, n):
        prev = [float(v.strip().replace("x", "")) for v in str(df.loc[i, "recent_history"]).split("|")]
        actual = [m[i], m[i - 1], m[i - 2], m[i - 3]]
        if any(abs(a - b) > 0.011 for a, b in zip(prev, actual)):
            mismatch += 1
    print(f"  Historico_Recente mismatches vs sequence: {mismatch} of {n - 4} checked rows")

    # ---------------- 2. Descriptive stats -----------------
    desc = sc.descriptive(df)
    print()
    print("=" * 78)
    print("2. DESCRIPTIVE STATISTICS (multiplier)")
    print("=" * 78)
    for k in ["n", "mean", "median", "std", "min", "max", "iqr", "cv",
              "geometric_mean", "skewness", "kurtosis_excess"]:
        print(f"  {k:16s}: {desc[k]:.4f}" if isinstance(desc[k], float) else f"  {k:16s}: {desc[k]}")
    print("  quantiles       :", {k: round(v, 3) for k, v in desc["quantiles"].items()})

    # ---------------- 3. Distribution -----------------
    dt = sc.distribution_tests(df)
    ln = dt["lognormal"]
    print()
    print("=" * 78)
    print("3. DISTRIBUTION SHAPE AND FIT")
    print("=" * 78)
    print(f"  log-normal fit  : mu={ln['mu_log']:.4f}, sigma={ln['sigma_log']:.4f}, "
          f"implied median={ln['implied_median']:.3f}, implied mean={ln['implied_mean']:.3f}")
    print(f"  KS vs log-normal (fitted): D={ln['ks_stat']:.4f}, p={ln['ks_p']:.4g}")
    print(f"  KS vs normal on log scale: D={dt['normal_on_log']['ks_stat']:.4f}, p={dt['normal_on_log']['ks_p']:.4g}")
    print(f"  Shapiro-Wilk on log scale: W={dt['shapiro_log']['stat']:.4f}, p={dt['shapiro_log']['p']:.4g}")
    a = dt["anderson_log"]
    print(f"  Anderson-Darling (log)   : A2={a['stat']:.4f}, p={a['p']:.4g}, "
          f"reject normality={a['reject_normality_5pct']}")
    print(f"  KS vs fair crash law F(x)=1-1/x: D={dt['fair_crash_cdf']['ks_stat']:.4f}, "
          f"p={dt['fair_crash_cdf']['ks_p']:.4g}")
    for key, t in dt["tail_index"].items():
        print(f"  Hill tail index ({key}): alpha={t['hill_alpha']:.3f} (tail n={t['tail_n']})")

    # ---------------- 4. Bands / tail probs -----------------
    bands = sc.band_table(df)
    th = sc.threshold_table(df)
    print()
    print("=" * 78)
    print("4. MULTIPLIER BANDS AND TAIL PROBABILITIES")
    print("=" * 78)
    for _, r in bands.iterrows():
        print(f"  {r['band']:14s} {int(r['count']):4d}  {r['share_pct']:5.1f}%")
    print()
    for _, r in th.iterrows():
        print(f"  P(X >= {r['threshold']:>5.1f}x) = {r['empirical_prob']:.3f} "
              f"[{r['ci_low']:.3f}, {r['ci_high']:.3f}]  (n={int(r['count_ge'])}, fair-crash 1/t = {r['theoretical_1_over_t']:.3f})")

    # ---------------- 5. Time series -----------------
    rnd = sc.randomness_tests(df)
    lagt = sc.lag_table(df, 10)
    print()
    print("=" * 78)
    print("5. TIME SERIES / TREND")
    print("=" * 78)
    tr = rnd["trend"]
    print(f"  OLS slope of log multiplier: {tr['slope_log_per_round']:+.5f} per round, "
          f"R2={tr['r_squared']:.4f}, p={tr['p_value']:.3g}")
    r10 = sc.rolling_series(df, 10)
    print(f"  rolling mean (10) range   : {r10['rolling_mean_10'].min():.3f} .. {r10['rolling_mean_10'].max():.3f}")
    print(f"  cumulative mean final     : {r10['cum_mean'].iloc[-1]:.3f}")

    # ---------------- 6. Randomness -----------------
    print()
    print("=" * 78)
    print("6. RANDOMNESS TESTS")
    print("=" * 78)
    for _, r in rnd["table"].iterrows():
        flag = "REJECT H0" if r["significant_5pct"] else "not significant"
        print(f"  {r['test']:58s} stat={r['statistic']:8.3f}  p={r['p_value']:.4g}  [{flag}]")
    print()
    print("  Lag correlations of log multiplier (next vs k rounds earlier):")
    for _, r in lagt.iterrows():
        print(f"    lag {int(r['lag']):2d}: Pearson r={r['pearson_r']:+.3f} (p={r['pearson_p']:.3f}) | "
              f"Spearman rho={r['spearman_r']:+.3f} (p={r['spearman_p']:.3f})")
    print(f"  significant Pearson lags at 5%: {int((lagt['pearson_p'] < 0.05).sum())} of {len(lagt)} "
          f"(expected by chance: {0.05 * len(lagt):.1f})")
    cond = rnd["conditional"]
    print(f"  P(next >= 2x | prev < 2x)  = {cond['p_next_ge2_given_prev_low']:.3f} (n={cond['n_prev_low']})")
    print(f"  P(next >= 2x | prev >= 2x) = {cond['p_next_ge2_given_prev_high']:.3f} (n={cond['n_prev_high']})")
    print(f"  Fisher exact p={cond['fisher_p']:.3f}, odds ratio={cond['fisher_odds_ratio']:.3f}")

    # ---------------- 7. Streaks -----------------
    st = sc.streak_info(df)
    print()
    print("=" * 78)
    print("7. STREAKS (threshold 2x)")
    print("=" * 78)
    print(f"  longest run below 2x      : {st['longest_low_run']} rounds")
    print(f"  longest run at/above 2x   : {st['longest_high_run']} rounds")
    print(f"  low blocks                 : {st['n_low_blocks']}, mean length {st['mean_low_block']:.2f}, "
          f"max {st['max_low_block']}")
    print(f"  observed runs={st['observed_runs']}, expected if random={st['expected_runs_if_random']:.1f}")
    print("  P(next >= 2x) after k consecutive sub-2x rounds:")
    for _, r in st["conditional_table"].iterrows():
        print(f"    k={int(r['k_consecutive_low'])}: {r['wins']}/{int(r['n_cases'])} = {r['p_next_ge2']:.3f} "
              f"[{r['ci_low']:.3f}, {r['ci_high']:.3f}]")

    # ---------------- Figures -----------------
    x = df["multiplier"].to_numpy()
    lx = df["log_multiplier"].to_numpy()

    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    shown = x[x <= 30]
    ax[0].hist(shown, bins=40, color=ACCENT, alpha=0.85, edgecolor="white")
    ax[0].axvline(x.mean(), color=ACCENT2, ls="--", label=f"mean {x.mean():.2f}")
    ax[0].axvline(np.median(x), color=GREY, ls=":", label=f"median {np.median(x):.2f}")
    ax[0].set_xlabel("multiplier (rounds above 30x omitted)")
    ax[0].set_ylabel("rounds")
    ax[0].set_title("Raw multiplier distribution (right-skewed)")
    ax[0].text(0.98, 0.95, f"{int((x > 30).sum())} rounds >30x not shown\n(max {x.max():.1f}x)",
               transform=ax[0].transAxes, ha="right", va="top", fontsize=8, color=GREY)
    ax[0].legend(fontsize=8)
    ax[1].hist(lx, bins=30, color=ACCENT, alpha=0.85, edgecolor="white", density=True)
    grid = np.linspace(lx.min(), lx.max(), 200)
    ax[1].plot(grid, stats.norm.pdf(grid, ln["mu_log"], ln["sigma_log"]), color=ACCENT2, lw=2,
               label="fitted normal on log")
    ax[1].set_xlabel("log(multiplier)")
    ax[1].set_ylabel("density")
    ax[1].set_title("log(multiplier) vs fitted normal")
    ax[1].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "01_distribution_hist.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(bands["band"], bands["count"], color=ACCENT, alpha=0.9)
    for i, v in enumerate(bands["count"]):
        ax.text(i, v + 0.8, str(int(v)), ha="center", fontsize=8)
    ax.set_title("Rounds per multiplier band")
    ax.set_ylabel("rounds")
    ax.tick_params(axis="x", rotation=35)
    fig.tight_layout()
    fig.savefig(OUT / "02_multiplier_bands.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 1.9))
    ax.boxplot(x, orientation="horizontal", widths=0.5, patch_artist=True,
               boxprops=dict(facecolor="#bfdbfe", edgecolor=ACCENT),
               medianprops=dict(color=ACCENT2, lw=2),
               flierprops=dict(marker="o", markersize=3, markerfacecolor=GREY, alpha=0.6))
    ax.set_xlabel("multiplier")
    ax.set_yticks([])
    ax.set_title("Box plot of multipliers (outliers shown as dots)")
    fig.tight_layout()
    fig.savefig(OUT / "03_boxplot.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(11, 4))
    ax.plot(df["timestamp"], x, color="#93c5fd", lw=0.9, marker="o", ms=2.5, label="multiplier")
    ax.plot(df["timestamp"], r10["rolling_mean_10"], color=ACCENT, lw=2, label="rolling mean (10)")
    ax.plot(df["timestamp"], r10["cum_mean"], color=ACCENT2, lw=1.5, ls="--", label="cumulative mean")
    ax.set_yscale("log")
    ax.set_ylabel("multiplier (log scale)")
    ax.set_title("Multiplier over time with rolling and cumulative means")
    ax.legend(fontsize=8, loc="upper right")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(OUT / "04_timeseries_rolling.png")
    plt.close(fig)

    ap = sc.acf_pacf(df, 30)
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
    ax[0].stem(ap["lags"], ap["acf"], basefmt=" ")
    ax[0].axhline(ap["band"], color=ACCENT2, ls="--", lw=1)
    ax[0].axhline(-ap["band"], color=ACCENT2, ls="--", lw=1)
    ax[0].set_title("ACF of log multiplier")
    ax[0].set_xlabel("lag (rounds)")
    ax[1].stem(ap["lags"], ap["pacf"], basefmt=" ")
    ax[1].axhline(ap["band"], color=ACCENT2, ls="--", lw=1)
    ax[1].axhline(-ap["band"], color=ACCENT2, ls="--", lw=1)
    ax[1].set_title("PACF of log multiplier")
    ax[1].set_xlabel("lag (rounds)")
    fig.tight_layout()
    fig.savefig(OUT / "05_acf_pacf.png")
    plt.close(fig)

    surv = sc.survival_table(df)
    fig, ax = plt.subplots(figsize=(7.5, 5))
    ax.step(surv["t"], surv["survival"], where="post", color=ACCENT, label="empirical P(X >= t)")
    tt = np.geomspace(1, surv["t"].max(), 100)
    ax.plot(tt, 1 / tt, color=ACCENT2, ls="--", label="fair crash law 1/t")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("t (multiplier)")
    ax.set_ylabel("P(X >= t)")
    ax.set_title("Tail survival: empirical vs 1/t")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "06_survival_tail.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(8, 4.5))
    xs = np.sort(x)
    ax.step(xs, np.arange(1, n + 1) / n, where="post", color=ACCENT, label="empirical CDF")
    ax.plot(tt, 1 - 1 / tt, color=ACCENT2, ls="--", label="fair crash CDF 1-1/x")
    ax.plot(np.sort(np.exp(lx)), stats.lognorm.cdf(np.sort(np.exp(lx)), ln["sigma_log"], 0, np.exp(ln["mu_log"])),
            color=GREY, ls=":", label="fitted log-normal CDF")
    ax.set_xscale("log")
    ax.set_xlabel("multiplier (log scale)")
    ax.set_ylabel("F(x)")
    ax.set_title("ECDF vs candidate distributions")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "07_ecdf_fits.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(6, 4))
    ax.scatter(lx[:-1], lx[1:], s=14, alpha=0.65, color=ACCENT)
    b = np.polyfit(lx[:-1], lx[1:], 1)
    g = np.linspace(lx.min(), lx.max(), 50)
    ax.plot(g, np.polyval(b, g), color=ACCENT2, lw=1.5, label=f"fit: r={lagt.loc[0, 'pearson_r']:+.3f}")
    ax.set_xlabel("log multiplier, round t")
    ax.set_ylabel("log multiplier, round t+1")
    ax.set_title("Next round vs previous round (lag-1 scatter)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "08_lag1_scatter.png")
    plt.close(fig)

    # ---------------- Verdict -----------------
    # ADF is a stationarity test (rejecting unit root = no memory), so the
    # predictability verdict is based on the dependence tests only.
    tests = rnd["table"].copy()
    dependence = tests[~tests["test"].str.startswith("ADF")]
    n_sig = int(dependence["significant_5pct"].sum())
    n_dep = int(len(dependence))
    lag_sig = int((lagt["pearson_p"] < 0.05).sum())
    n_lags = int(len(lagt))
    verdict = sc.predictability_verdict(rnd, lagt, dt, desc)
    print()
    print("=" * 78)
    print("8. VERDICT")
    print("=" * 78)
    print("  " + verdict)
    print(f"  Dependence tests significant at 5%: {n_sig} of {n_dep}; "
          f"lag correlations: {lag_sig} of {n_lags}")

    # ---------------- Save JSON -----------------
    results = {
        "dataset": {
            "source_file": sc.DATA_PATH.name,
            "cleaning": clean,
            "gaps": gaps,
            "historico_recente_mismatches": mismatch,
            "historico_recente_rows_checked": n - 4,
        },
        "descriptive": desc,
        "bands": bands.to_dict(orient="records"),
        "thresholds": th.to_dict(orient="records"),
        "distribution": dt,
        "randomness": {
            "tests": rnd["table"].to_dict(orient="records"),
            "trend": rnd["trend"],
            "conditional": rnd["conditional"],
            "lag_correlations": lagt.to_dict(orient="records"),
            "significant_dependence_tests_at_5pct": n_sig,
            "total_dependence_tests": n_dep,
            "significant_lag_correlations_at_5pct": lag_sig,
            "total_lag_correlations": n_lags,
        },
        "streaks": {
            "threshold": st["threshold"],
            "longest_low_run": st["longest_low_run"],
            "longest_high_run": st["longest_high_run"],
            "n_low_blocks": st["n_low_blocks"],
            "mean_low_block": st["mean_low_block"],
            "observed_runs": st["observed_runs"],
            "expected_runs_if_random": st["expected_runs_if_random"],
            "conditional": st["conditional_table"].to_dict(orient="records"),
        },
        "verdict": verdict,
        "figures": sorted(p.name for p in OUT.glob("*.png")),
    }
    save_json(results, OUT / "analysis_results.json")
    print(f"\nSaved: {OUT / 'analysis_results.json'}")
    print(f"Figures: {', '.join(sorted(p.name for p in OUT.glob('*.png')))}")


if __name__ == "__main__":
    main()




