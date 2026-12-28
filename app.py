"""Live outlook for the next crash-game multiplier.

Reads an Excel workbook of past rounds, fits several models and shows the
probability that the next multiplier lands in each interval. Every claim about
predictability is backtested; the default answer is "these are base rates of
the game, not a forecast of the next round".
"""

import os
import tempfile

import numpy as np
import pandas as pd
import streamlit as st

from multiplier_data import DEFAULT_EDGES, assign_bins, bin_labels, edges_to_text, load_dataset, parse_edges
from multiplier_models import (
    fit_power_law_c,
    power_law_distribution,
    predict_all,
    signal_report,
    walk_forward,
)

st.set_page_config(page_title="Crash Multiplier Outlook", page_icon="📈", layout="wide")

MODELS = ["power_law", "empirical", "markov", "random_forest"]
MODEL_LABELS = {
    "power_law": "Power law / memoryless",
    "empirical": "Empirical bins",
    "markov": "Markov chain",
    "random_forest": "Random forest",
}
SIGNAL_TOL = 0.02  # log loss improvement needed to count as a real edge
NOISE_TOL = 0.03  # differences below this are noise at these sample sizes

with st.sidebar:
    st.caption("**Data source**")
    path = st.text_input("Excel file path", value="multipliers.xlsx")
    #upload = st.file_uploader("… or use a one-off snapshot", type=["xlsx", "xlsm", "xls"])
    upload = "/Users/edinhobenite/Documents/Python/historico_aviator.xlsx"
    live = st.toggle("Live refresh", value=True)
    every = st.slider("Refresh every (seconds)", 2, 120, 5)
    st.divider()
    st.caption("**Model**")
    model_choice = st.selectbox(
        "Distribution model",
        ["auto"] + MODELS,
        format_func=lambda key: "auto (lowest walk-forward log loss)" if key == "auto" else MODEL_LABELS[key],
    )
    window = st.slider("Backtest window (last N rounds)", 20, 300, 60, step=10)
    edges_text = st.text_input("Interval edges", value=edges_to_text(DEFAULT_EDGES))


@st.cache_data(show_spinner=False)
def load_path_cached(path: str, mtime: float, size: int):
    """The workbook is re-read only when its mtime or size changes."""
    return load_dataset(path)


@st.cache_data(show_spinner=False)
def load_upload_cached(name: str, payload: bytes):
    suffix = os.path.splitext(name)[1] or ".xlsx"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
        handle.write(payload)
        tmp_path = handle.name
    return load_dataset(tmp_path)


def load_source():
    """Return the parsed dataset for the current sidebar selection."""
    if upload is not None:
        return load_upload_cached(upload.name, upload.getvalue())
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"{path!r} was not found. Fix: put the workbook next to app.py "
            "or type its full path in the sidebar."
        )
    stat = os.stat(path)
    return load_path_cached(path, stat.st_mtime, stat.st_size)


@st.cache_data(show_spinner=False)
def backtest_cached(m_key, y_key, edges_key, window: int):
    """Walk-forward refits a random forest per round, so cache it."""
    m = np.asarray(m_key, dtype=float)
    y = np.asarray(y_key, dtype=int)
    return walk_forward(m, y, list(edges_key), window=window)


@st.cache_data(show_spinner=False)
def predict_cached(m_key, y_key, edges_key):
    m = np.asarray(m_key, dtype=float)
    y = np.asarray(y_key, dtype=int)
    return predict_all(m, y, list(edges_key))


def tail_prob(probs: np.ndarray, edges: list, threshold: float) -> float:
    """Probability of all bins whose lower edge is at or above `threshold`."""
    start = len(probs)
    for i, low in enumerate(edges[:-1]):
        if low >= threshold:
            start = i
            break
    return float(np.sum(probs[start:]))


def band_text(band) -> str:
    try:
        arr = np.asarray(band, dtype=float).ravel()
        arr = arr[np.isfinite(arr)]
        return f"±{float(np.max(np.abs(arr))):.3f}" if arr.size else "n/a"
    except Exception:
        return "n/a"


def pct(value) -> str:
    try:
        v = float(value)
    except Exception:
        return "n/a"
    if not np.isfinite(v):
        return "n/a"
    return f"{v * 100:.2f}%" if abs(v) <= 1.0 else f"{v:.2f}%"


@st.fragment(run_every=(every if live else None))
def render_body():
    # ---- load the workbook -------------------------------------------------
    try:
        data = load_source()
    except Exception as exc:
        st.error(f"Could not read the workbook: {exc}\n\nFix: check the path or re-upload a valid .xlsx snapshot in the sidebar.")
        st.stop()

    # ---- parse the interval edges -----------------------------------------
    try:
        edges = [float(e) for e in parse_edges(edges_text)]
        if len(edges) < 2:
            raise ValueError("need at least two edges")
        if any(b <= a for a, b in zip(edges, edges[1:])):
            raise ValueError("edges must be strictly increasing")
    except Exception as exc:
        st.error(f"Could not parse the interval edges ({exc}). Fix: enter comma-separated numbers such as 1, 1.5, 2, 5, 10 — you typed {edges_text!r}.")
        st.stop()

    m = np.asarray(data.multipliers, dtype=float)
    if m.size < max(window + 5, 30):
        st.warning(f"Only {m.size} usable rounds are loaded — the backtest needs at least {max(window + 5, 30)}. Fix: lower the backtest window or wait for more rounds.")
        st.stop()

    y = assign_bins(m, edges)
    labels = bin_labels(edges)
    nb = len(labels)
    m_key, y_key, edges_key = tuple(m.tolist()), tuple(int(v) for v in y), tuple(edges)

    # ---- models + backtest -------------------------------------------------
    try:
        scores, losses = backtest_cached(m_key, y_key, edges_key, window)
        if not isinstance(scores, pd.DataFrame) or scores.empty or "power_law" not in scores.index:
            raise ValueError("the backtest returned no comparable scores")
        preds = predict_cached(m_key, y_key, edges_key)
        report = signal_report(m, y, edges)
    except Exception as exc:
        st.error(f"Model fitting failed: {exc}\n\nFix: widen the edges, or check that the workbook holds valid multipliers.")
        st.stop()

    chosen = str(scores["log_loss"].idxmin()) if model_choice == "auto" else model_choice
    probs = np.asarray(preds[chosen], dtype=float)
    total = float(probs.sum())
    probs = probs / total if total > 0 else np.full(nb, 1.0 / nb)
    power_law = np.asarray(preds["power_law"], dtype=float)
    empirical = np.asarray(preds["empirical"], dtype=float)

    # ---- live caption ------------------------------------------------------
    if st.session_state.get("start_n") is None:
        st.session_state["start_n"] = int(data.n)
    new_rounds = int(data.n) - int(st.session_state["start_n"])
    last_txt = "unknown" if data.last_time is None else str(pd.Timestamp(data.last_time))
    st.caption(
        f"{int(data.n):,} rounds loaded · last round {last_txt} · {new_rounds:,} new since this page opened "
        f"· model: {MODEL_LABELS.get(chosen, chosen)}"
    )

    # ---- honest verdict banner --------------------------------------------
    pl_loss = float(scores["log_loss"]["power_law"])
    best_name = str(scores["log_loss"].idxmin())
    best_loss = float(scores["log_loss"].min())
    beats = bool(np.isfinite(pl_loss) and best_loss < pl_loss - SIGNAL_TOL)
    any_signal = bool(report.get("any_signal"))
    if any_signal and beats:
        st.success(f"A model ({MODEL_LABELS.get(best_name, best_name)}) beats the memoryless baseline by {pl_loss - best_loss:.4f} log loss and the signal report agrees. Even so, treat it as a hint to re-check as more rounds arrive.")
    elif not any_signal and not beats:
        st.info("These percentages are the base distribution of this game, not a forecast of the next round. No model beats the memoryless (power-law) baseline by more than "
                f"{SIGNAL_TOL:.2f} log loss and every signal test came back quiet, so each round is effectively independent of the last.")
    else:
        st.warning(f"Mixed evidence: signal_report().any_signal={any_signal}, best model {MODEL_LABELS.get(best_name, best_name)} "
                   f"is {pl_loss - best_loss:+.4f} log loss vs memoryless. Until they agree, read the table as a base distribution.")

    # ---- metrics row -------------------------------------------------------
    top_i = int(np.argmax(probs))
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Last multiplier", f"{m[-1]:.2f}x")
    c2.metric("Most likely interval", labels[top_i], f"{probs[top_i] * 100:.1f}%")
    c3.metric("P(next ≥ 2.0x)", f"{tail_prob(probs, edges, 2.0) * 100:.1f}%")
    c4.metric("P(next ≥ 5.0x)", f"{tail_prob(probs, edges, 5.0) * 100:.1f}%")

    frames = pd.DataFrame({
        "Interval": labels,
        "Next round %": probs * 100.0,
        "Empirical %": empirical * 100.0,
        "P(X ≥ lower) %": np.cumsum(power_law[::-1])[::-1] * 100.0,
        "Memoryless %": power_law * 100.0,
    })

    tab_next, tab_signals, tab_backtest, tab_data = st.tabs(["Next round", "Signals", "Backtest", "Data"])

    # ---- tab: next round ---------------------------------------------------
    with tab_next:
        left, right = st.columns([3, 1])
        with left:
            pct_col = st.column_config.ProgressColumn(min_value=0.0, max_value=100.0, format="%.1f%%")
            st.dataframe(
                frames,
                hide_index=True,
                use_container_width=True,
                column_config={
                    "Next round %": st.column_config.ProgressColumn("Next round %", min_value=0.0, max_value=100.0, format="%.1f%%"),
                    "Empirical %": pct_col,
                    "P(X ≥ lower) %": pct_col,
                    "Memoryless %": pct_col,
                },
            )
            st.divider()
            st.bar_chart(frames.set_index("Interval")[["Next round %", "Empirical %", "Memoryless %"]])
        with right:
            st.caption("**How to read this**")
            st.caption("`Next round %` is the selected model. `Memoryless %` is the power-law base: what the game pays by construction. "
                       "`Empirical %` is the raw bin frequency. `P(X ≥ lower) %` is the tail above each interval's lower edge, "
                       "so it starts near 100% and falls to 0%.")
            st.divider()
            st.metric("Implied house edge", pct(report.get("house_edge")))

    # ---- tab: signals ------------------------------------------------------
    with tab_signals:
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("KS p-value", f"{float(report.get('ks_p', np.nan)):.3f}")
        s2.metric("Autocorrelation band", band_text(report.get("acf_band")))
        s3.metric("Runs p-value", f"{float(report.get('runs_p', np.nan)):.3f}")
        s4.metric("Permutation p-value", f"{float(report.get('perm_p', np.nan)):.3f}")
        st.caption(f"**Verdict:** {report.get('verdict', 'n/a')} — a p-value above 0.05 means no evidence against a memoryless sequence.")
        acf = np.asarray(report.get("acf", []), dtype=float).ravel()
        if acf.size:
            st.line_chart(pd.DataFrame({"Autocorrelation": acf}, index=pd.RangeIndex(1, acf.size + 1, name="Lag")))
            st.caption("A memoryless sequence should sit inside the autocorrelation band at every lag. Points outside the band are the only place a real pattern could hide.")
        else:
            st.caption("No autocorrelation profile was returned for this sample.")

    # ---- tab: backtest -----------------------------------------------------
    with tab_backtest:
        table = scores.copy()
        table["vs memoryless"] = table["log_loss"] - pl_loss
        table = table.sort_values("log_loss")
        st.dataframe(table.round(4), use_container_width=True)
        st.caption(f"Scores are walk-forward over the last {window} rounds; `vs memoryless` is log loss minus the power-law baseline. "
                   f"Differences under about {NOISE_TOL:.2f} are noise at this sample size.")
        if isinstance(losses, pd.DataFrame) and not losses.empty:
            st.line_chart(losses)
            st.caption("Cumulative mean log loss by round — curves that cross each other constantly are not separating.")

    # ---- tab: data ---------------------------------------------------------
    with tab_data:
        d1, d2, d3 = st.columns(3)
        d1.metric("Rounds loaded", f"{int(data.n):,}")
        d2.metric("Invalid rows dropped", f"{int(getattr(data, 'dropped_invalid', 0)):,}")
        d3.metric("Duplicate rows dropped", f"{int(getattr(data, 'dropped_duplicate', 0)):,}")
        for warning in list(getattr(data, "warnings", []) or []):
            st.warning(str(warning))
        counts = np.bincount(y, minlength=nb)[:nb]
        st.bar_chart(pd.DataFrame({"Rounds": counts}, index=pd.Index(labels, name="Interval")))
        st.caption("Rounds per interval in the whole file — the 'Next round %' column should converge to the same shape.")
        st.divider()
        st.caption("**Last 15 rounds**")
        st.dataframe(data.frame.tail(15), use_container_width=True)


render_body()
