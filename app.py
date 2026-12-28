"""Live outlook for the next crash-game multiplier.

Reads an Excel workbook that another program keeps appending to, and shows the
probability that the next multiplier lands in each interval: the instant crash
(=1.00), then 1.01-1.5, 1.5-2.5, 2.5-3.5, 3.5-4.5, 4.5-5.5, 5.5-10, 10-15,
15-20 and 20+.

The workbook is watched, not just read: every render compares its mtime and
size, reloads on change, refits the models and shows how the probabilities
moved. Each forecast is also written to a small ledger, and scored against the
round that actually arrived, so the screen keeps its own live scoreboard.

Everything about predictability is backtested. For a memoryless game the honest
answer is that these are base rates, not a forecast — the banner says so.
"""

import inspect
import json
import os
import tempfile
from datetime import datetime

import numpy as np
import pandas as pd
import streamlit as st

import multiplier_data as md
import multiplier_models as mm
from multiplier_data import (
    DEFAULT_EDGES,
    assign_bins,
    bin_labels,
    load_dataset,
    parse_edges,
)
from multiplier_models import predict_all, signal_report, walk_forward

st.set_page_config(page_title="Crash multiplier intervals", page_icon="📈", layout="wide")

MODELS = ["power_law", "empirical", "markov", "random_forest"]
MODEL_LABELS = {
    "power_law": "Power law (memoryless)",
    "empirical": "Empirical frequencies",
    "markov": "Markov (previous interval)",
    "random_forest": "Random forest (lags)",
}
SIGNAL_TOL = 0.02   # log-loss gain needed to call a model better than the baseline
NOISE_TOL = 0.03    # below this, differences are inside sampling noise
LEDGER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prediction_ledger.json")

# --------------------------------------------------------------------------- #
# sidebar
# --------------------------------------------------------------------------- #
with st.sidebar:
    st.caption("**Live file**")
    path = st.text_input(
        "Path to the Excel file",
        value="multipliers.xlsx",
        help="Full path to the workbook on this computer. Rows are expected to be appended as rounds happen.",
    )
    upload = st.file_uploader("…or a one-off snapshot", type=["xlsx", "xlsm", "xls"])
    live = st.toggle("Live refresh", value=True)
    every = st.slider("Check for new rows every (seconds)", 1, 60, 3)
    st.caption(
        "The app runs on this computer, so it can watch your file directly. "
        "On a server it could not see a local disk — use the snapshot upload there."
    )
    st.divider()
    st.caption("**Model**")
    model_choice = st.selectbox(
        "Distribution model",
        ["auto"] + MODELS,
        format_func=lambda key: "auto (lowest walk-forward log loss)" if key == "auto" else MODEL_LABELS[key],
        help="'auto' refits all four and keeps the one that scored best out-of-sample.",
    )
    window = st.slider("Backtest window (last N rounds)", 20, 300, 60, step=10)
    edges_text = st.text_input(
        "Interval edges",
        value=", ".join(f"{e:g}" for e in DEFAULT_EDGES[:-1]),
        help="Comma-separated lower bounds. The top row is always open-ended, and a first edge of 1.0 adds the '=1.00' row automatically.",
    )


# --------------------------------------------------------------------------- #
# cached loaders / model runs
# --------------------------------------------------------------------------- #
@st.cache_data(show_spinner=False, max_entries=8)
def load_path_cached(path_str: str, mtime_ns: int, size: int):
    """Re-read the workbook only when its mtime or size actually changed."""
    return load_dataset(path_str)


@st.cache_data(show_spinner=False, max_entries=8)
def load_upload_cached(name: str, payload: bytes):
    suffix = os.path.splitext(name)[1] or ".xlsx"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as handle:
        handle.write(payload)
        tmp_path = handle.name
    return load_dataset(tmp_path)


@st.cache_data(show_spinner=False, max_entries=8)
def backtest_cached(m_key, y_key, edges_key, window: int, instant: bool):
    """Walk-forward refits a random forest per round, so cache the result."""
    return walk_forward(
        np.asarray(m_key, dtype=float),
        np.asarray(y_key, dtype=int),
        list(edges_key),
        window=window,
        instant=instant,
    )


@st.cache_data(show_spinner=False, max_entries=8)
def signal_cached(m_key, y_key, edges_key, instant: bool):
    """The permutation test costs ~0.7 s, so it must not run every refresh."""
    return signal_report(
        np.asarray(m_key, dtype=float),
        np.asarray(y_key, dtype=int),
        list(edges_key),
        instant=instant,
    )


@st.cache_data(show_spinner=False, max_entries=8)
def predict_cached(m_key, y_key, edges_key, instant: bool):
    return predict_all(
        np.asarray(m_key, dtype=float),
        np.asarray(y_key, dtype=int),
        list(edges_key),
        instant=instant,
    )


def wide() -> dict:
    """Streamlit renamed use_container_width to width='stretch'; support both."""
    if "width" in inspect.signature(st.dataframe).parameters:
        return {"width": "stretch"}
    return {"use_container_width": True}


def file_signature(path_str: str):
    stat = os.stat(path_str)
    return stat.st_mtime_ns, stat.st_size


def load_source():
    """Workbook for the current sidebar selection, plus its signature."""
    if upload is not None:
        return load_upload_cached(upload.name, upload.getvalue()), None
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"{path!r} was not found. Fix: type the full path of your workbook in the sidebar."
        )
    mtime_ns, size = file_signature(path)
    return load_path_cached(path, mtime_ns, size), (mtime_ns, size)


# --------------------------------------------------------------------------- #
# prediction ledger — what did we say, and what happened
# --------------------------------------------------------------------------- #
def load_ledger() -> list:
    try:
        with open(LEDGER_FILE, "r", encoding="utf-8") as handle:
            return list(json.load(handle).get("entries", []))
    except Exception:
        return []


def save_ledger(entries: list) -> None:
    try:
        tmp = LEDGER_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump({"entries": entries[-2000:]}, handle)
        os.replace(tmp, LEDGER_FILE)
    except Exception:
        pass  # read-only folder: the scoreboard then lives in this session only


def score_ledger(entries: list, y: np.ndarray, n_now: int) -> pd.DataFrame:
    """Score every stored forecast whose round has since arrived."""
    rows = []
    seen: dict = {}
    for entry in entries:
        anchor = int(entry.get("n", -1))
        if anchor < 0 or anchor >= n_now:
            continue
        seen[anchor] = entry          # one score per round, latest forecast wins
    for anchor, entry in seen.items():
        probs = np.asarray(entry.get("probs", []), dtype=float)
        if probs.size == 0:
            continue
        outcome = int(y[anchor])
        if outcome >= probs.size:
            continue
        p = max(float(probs[outcome]), 1e-12)
        onehot = np.zeros_like(probs)
        onehot[outcome] = 1.0
        top = int(np.argmax(probs))
        order = np.argsort(probs)[::-1][:2]
        labels = entry.get("labels", [])
        rows.append(
            {
                "round": anchor + 1,
                "predicted for": entry.get("at", ""),
                "model": MODEL_LABELS.get(entry.get("model", ""), entry.get("model", "")),
                "top pick": labels[top] if top < len(labels) else str(top),
                "actual": labels[outcome] if outcome < len(labels) else str(outcome),
                "p(actual)": float(p),
                "log loss": float(-np.log(p)),
                "brier": float(np.sum((probs - onehot) ** 2)),
                "hit": int(top == outcome),
                "top2": int(outcome in order),
            }
        )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def lower_bounds(edges: list, instant: bool) -> list:
    """Lower bound of every displayed row, instant row first when present."""
    return ([1.0] + list(edges[:-1])) if instant else list(edges[:-1])


def tail_prob(probs: np.ndarray, lowers: list, threshold: float) -> float:
    """P(X >= threshold): sum of rows whose lower bound is at least threshold."""
    total = 0.0
    for prob, low in zip(probs, lowers):
        if low >= threshold:
            total += float(prob)
    return total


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
    return "n/a" if not np.isfinite(v) else f"{v * 100:.2f}%"


def ago_text(when: float | None) -> str:
    if when is None:
        return "unknown"
    secs = max(0.0, datetime.now().timestamp() - when)
    if secs < 90:
        return f"{secs:.0f}s ago"
    if secs < 7200:
        return f"{secs / 60:.0f} min ago"
    return f"{secs / 3600:.1f} h ago"


# --------------------------------------------------------------------------- #
# page
# --------------------------------------------------------------------------- #
@st.fragment(run_every=(every if live else None))
def render_body():
    # ---- load ---------------------------------------------------------------
    try:
        data, signature = load_source()
    except Exception as exc:
        st.error(f"Could not read the workbook: {exc}")
        st.stop()

    # ---- edges --------------------------------------------------------------
    try:
        edges = [float(e) for e in parse_edges(edges_text)]
    except Exception as exc:
        st.error(f"Could not parse the interval edges ({exc}). Fix: comma-separated numbers like 1, 1.5, 2.5, 10")
        st.stop()

    instant = md.uses_instant(edges)
    labels = bin_labels(edges, instant)
    nb = len(labels)

    m = np.asarray(data.multipliers, dtype=float)
    y = assign_bins(m, edges, instant)
    n = int(m.size)

    if n < 2:
        st.error("The workbook holds fewer than 2 usable rounds. Fix: check the multiplier column.")
        st.stop()

    if n < nb:
        st.warning(f"Only {n} rounds for {nb} intervals — probabilities are still mostly the smoothing prior.")

    # ---- models -------------------------------------------------------------
    m_key = tuple(m.tolist())
    y_key = tuple(int(v) for v in y)
    edges_key = tuple(edges)

    if n >= 60:
        scores, losses = backtest_cached(m_key, y_key, edges_key, window, instant)
    else:
        scores, losses = pd.DataFrame(), pd.DataFrame()

    preds = predict_cached(m_key, y_key, edges_key, instant)
    report = signal_cached(m_key, y_key, edges_key, instant)

    if model_choice == "auto":
        chosen = str(scores["log_loss"].idxmin()) if (not scores.empty and "log_loss" in scores) else "empirical"
    else:
        chosen = model_choice

    probs = np.asarray(preds.get(chosen, preds["empirical"]), dtype=float)
    if probs.size != nb or not np.all(np.isfinite(probs)) or probs.sum() <= 0:
        chosen, probs = "empirical", np.asarray(preds["empirical"], dtype=float)
    probs = probs / probs.sum()
    power_law = np.asarray(preds["power_law"], dtype=float)
    empirical = np.asarray(preds["empirical"], dtype=float)

    # ---- what changed since the last render ---------------------------------
    state = st.session_state
    prev = state.get("prev_view")
    delta_pp = None
    new_rows = 0
    if prev is not None:
        new_rows = max(0, n - int(prev.get("n", n)))
        if new_rows > 0 and prev.get("labels") == labels and prev.get("model") == chosen:
            delta_pp = (probs - np.asarray(prev["probs"], dtype=float)) * 100.0
        if new_rows > 0 or prev.get("model") != chosen:
            state["refit_at"] = datetime.now()
    if prev is None or int(prev.get("n", -1)) != n or prev.get("model") != chosen:
        state["refit_at"] = state.get("refit_at") or datetime.now()
    state["prev_view"] = {"n": n, "model": chosen, "labels": labels, "probs": probs.tolist()}

    # ---- ledger -------------------------------------------------------------
    entries = load_ledger()
    if entries and int(entries[-1].get("n", -1)) > n:
        # the file went backwards: a restarted feed or a different workbook
        entries = []
    last = entries[-1] if entries else None
    if last is None or int(last.get("n", -1)) != n or last.get("model") != chosen:
        entries.append(
            {
                "n": n,
                "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "model": chosen,
                "labels": labels,
                "probs": [round(float(p), 6) for p in probs],
            }
        )
        save_ledger(entries)
    scored = score_ledger(entries, y, n)

    # ---- header -------------------------------------------------------------
    st.title("Next multiplier — probability by interval")
    refit = state.get("refit_at")
    st.caption(
        f"{n:,} rounds · last round {data.last_time if data.last_time else 'unknown'} · "
        f"file changed {ago_text(data.updated_at.timestamp() if data.updated_at else None)} · "
        f"model refitted {refit.strftime('%H:%M:%S') if refit else '—'}"
        + (f" · **{new_rows} new round(s) since the last view**" if new_rows else "")
    )
    st.caption(
        ("Watching " + "**" + str(path) + "**" if upload is None else "Using an uploaded snapshot (not live)")
        + (f" · re-checking every {every}s" if live and upload is None else " · live refresh off")
    )

    # ---- metrics ------------------------------------------------------------
    top_i = int(np.argmax(probs))
    lowers = lower_bounds(edges, instant)
    cols = st.columns(5)
    cols[0].metric("Last multiplier", f"{m[-1]:.2f}x")
    if instant:
        cols[1].metric("P(next = 1.00)", f"{probs[0] * 100:.2f}%")
        cols[2].metric("Most likely interval", labels[top_i], f"{probs[top_i] * 100:.1f}%")
        cols[3].metric("P(next ≥ 2.5x)", f"{tail_prob(probs, lowers, 2.5) * 100:.1f}%")
        cols[4].metric("P(next ≥ 5.5x)", f"{tail_prob(probs, lowers, 5.5) * 100:.1f}%")
    else:
        cols[1].metric("Most likely interval", labels[top_i], f"{probs[top_i] * 100:.1f}%")
        cols[2].metric("P(next ≥ 2.5x)", f"{tail_prob(probs, lowers, 2.5) * 100:.1f}%")
        cols[3].metric("P(next ≥ 5.5x)", f"{tail_prob(probs, lowers, 5.5) * 100:.1f}%")
        cols[4].metric("Expected value 1/Σp", "n/a")

    # ---- verdict ------------------------------------------------------------
    if not scores.empty:
        pl_loss = float(scores["log_loss"].get("power_law", np.nan))
        best_name = str(scores["log_loss"].idxmin())
        best_loss = float(scores["log_loss"].min())
        beats = bool(np.isfinite(pl_loss) and best_loss < pl_loss - SIGNAL_TOL)
        gain = pl_loss - best_loss
        if report.get("any_signal") and beats:
            st.success(
                f"{MODEL_LABELS.get(best_name, best_name)} scores {gain:.4f} log loss better than the memoryless "
                "baseline and a signal test agrees. Treat it as a lead to watch, not a settled edge."
            )
        elif not report.get("any_signal") and beats:
            st.warning(
                f"{MODEL_LABELS.get(best_name, best_name)} happened to score {gain:.4f} log loss better than the "
                "memoryless baseline in this window, but no signal test confirms any structure. On a sample this "
                f"size a gap under ~{NOISE_TOL:.2f} is usually luck, so read the table as base rates."
            )
        elif report.get("any_signal") and not beats:
            st.warning(
                "A signal test flagged something, but no model turns it into a better forecast out-of-sample. "
                "Read the table as base rates until a model actually wins."
            )
        else:
            st.info(
                "These percentages are the base distribution of this game, not a forecast of the next round. "
                f"No model beats the memoryless baseline by more than {SIGNAL_TOL:.2f} log loss and the signal "
                "tests are quiet, so each round behaves as if independent of the last one."
            )

    # ---- tabs ---------------------------------------------------------------
    tab_next, tab_live, tab_signals, tab_backtest, tab_data = st.tabs(
        ["Next round", "Live track record", "Signals", "Backtest", "Data"]
    )

    # ---- tab: next round ----------------------------------------------------
    with tab_next:
        table = pd.DataFrame(
            {
                "Interval": labels,
                "Next round %": probs * 100.0,
                "Δ vs last update (pp)": delta_pp if delta_pp is not None else np.zeros(nb),
                "Empirical %": empirical * 100.0,
                "Memoryless %": power_law * 100.0,
                "Low edge": lowers,
            }
        )
        st.dataframe(
            table.drop(columns=["Low edge"]).round(2),
            hide_index=True,
            **wide(),
            column_config={
                "Next round %": st.column_config.ProgressColumn("Next round %", min_value=0.0, max_value=100.0, format="%.2f%%"),
                "Δ vs last update (pp)": st.column_config.NumberColumn(
                    "Δ vs last update (pp)", format="%+.2f",
                    help="Percentage points moved since the previous refresh. Blanks would mean no new round.",
                ),
            },
        )
        if delta_pp is None:
            st.caption("Δ column fills in the moment a new row arrives and the models refit.")
        st.bar_chart(table.set_index("Interval")[["Next round %", "Empirical %", "Memoryless %"]], height=320)

        st.divider()
        st.caption("**What the columns mean** — `Next round %`: the chosen model's probability for the next round. "
                   "`Empirical %`: observed frequency in the whole file. `Memoryless %`: the power-law base "
                   "(P(X ≥ k) = c/k) with the same instant share. The =1.00 row is kept apart because it is an "
                   "instant crash, not a range.")
        st.metric("Implied house edge", pct(report.get("house_edge")))

    # ---- tab: live track record --------------------------------------------
    with tab_live:
        st.caption("Every refresh writes the current forecast to a ledger; when the next row lands it is scored "
                   "against what actually happened. This is the only table that cannot be fitted after the fact.")
        if scored.empty:
            st.info("No forecast has been scored yet — it fills in as soon as the next round is appended.")
        else:
            recent = scored.tail(200)
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Predictions scored", f"{len(scored):,}")
            c2.metric("Mean log loss", f"{recent['log loss'].mean():.4f}")
            c3.metric("Top-1 hit rate", f"{recent['hit'].mean() * 100:.1f}%")
            c4.metric("Top-2 hit rate", f"{recent['top2'].mean() * 100:.1f}%")
            st.dataframe(
                recent.tail(15).iloc[::-1].round(4),
                hide_index=True,
                **wide(),
            )
            rolling = scored.set_index("round")["log loss"].cumsum() / np.arange(1, len(scored) + 1)
            st.line_chart(pd.DataFrame({"cumulative mean log loss": rolling}), height=220)
            st.caption("A stable line near the memoryless baseline is exactly what an unpredictable game looks like.")

    # ---- tab: signals -------------------------------------------------------
    with tab_signals:
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Uniformity (KS) p", f"{float(report.get('ks_p') or np.nan):.3f}")
        s2.metric("Autocorrelation band", band_text(report.get("acf_band")))
        s3.metric("Runs test p", f"{float(report.get('runs_p') or np.nan):.3f}")
        s4.metric("Interval→interval p", f"{float(report.get('perm_p') or np.nan):.3f}")
        st.caption(f"**Verdict:** {report.get('verdict', 'n/a')} — p above 0.05 means no evidence against independence.")
        acf = np.asarray(report.get("acf", []), dtype=float).ravel()
        if acf.size:
            st.line_chart(
                pd.DataFrame({"autocorrelation": acf}, index=pd.RangeIndex(1, acf.size + 1, name="lag")),
                height=220,
            )
            st.caption("All lags should stay inside the band; a point outside it is the only place a real pattern could hide.")

    # ---- tab: backtest ------------------------------------------------------
    with tab_backtest:
        if scores.empty:
            st.info("Not enough rounds for a walk-forward backtest yet (needs about 60). Keep appending.")
        else:
            table = scores.copy()
            table["vs memoryless"] = table["log_loss"] - float(scores["log_loss"].get("power_law", np.nan))
            st.dataframe(table.sort_values("log_loss").round(4), **wide())
            st.caption(f"Walk-forward over the last {window} rounds: each model is refit on the past only and "
                       f"scored on the next round. Differences under about {NOISE_TOL:.2f} log loss are noise here.")
            st.line_chart(losses, height=260)
            st.caption("Cumulative mean log loss by round — curves crossing each other are not separating.")

    # ---- tab: data ----------------------------------------------------------
    with tab_data:
        d1, d2, d3 = st.columns(3)
        d1.metric("Rounds loaded", f"{n:,}")
        d2.metric("Invalid rows dropped", f"{int(getattr(data, 'dropped_invalid', 0)):,}")
        d3.metric("Duplicate rows dropped", f"{int(getattr(data, 'dropped_duplicate', 0)):,}")
        for warning in list(getattr(data, "warnings", []) or []):
            st.warning(str(warning))
        counts = np.bincount(y, minlength=nb)[:nb]
        st.bar_chart(pd.DataFrame({"rounds": counts}, index=pd.Index(labels, name="Interval")), height=260)
        st.caption("Counts per interval across the whole file.")
        st.divider()
        st.caption("**Last 15 rounds**")
        tail = data.frame.tail(15).iloc[::-1].copy()
        tail["interval"] = [labels[i] for i in assign_bins(tail["multiplier"], edges, instant)]
        st.dataframe(tail, **wide())


render_body()

