"""Honest forecasting for crash-game multipliers.

A crash multiplier X follows a heavy-tailed law with P(X >= k) = c / k. If the game
is genuinely memoryless, no model can forecast the next round from the past: every
round is independent and the only defensible forecast is the base distribution.

This module therefore builds several candidate models (power-law base, empirical,
first-order Markov, and a small random forest on lag features) and then evaluates
them with a *strict walk-forward* backtest in which each prediction is made using
only rounds that occurred before it.  The walk-forward log-loss score is what
decides whether any model actually adds value; ``signal_report`` separately tests
whether the sequence shows any memory at all.

All functions are deterministic (RNGs are seeded) and tolerant of tiny inputs.
"""


def _survival(k, c):
    """Survival probability P(X >= k) for the power-law model."""
    import numpy as np

    k = float(k)
    if not np.isfinite(k):
        return 0.0
    if k <= 0.0:
        return 1.0
    return min(c / k, 1.0)


def fit_power_law_c(m, edges):
    """Least-squares fit of c from S_k = P(X >= k) ~ c / k."""
    import numpy as np

    m = np.asarray(m, dtype=float).ravel()
    edges = np.asarray(edges, dtype=float).ravel()
    finite = [float(k) for k in edges if np.isfinite(k) and k > 1.0]
    if len(m) == 0 or not finite:
        return 0.5
    num = 0.0
    den = 0.0
    for k in finite:
        S = float(np.mean(m >= k))
        num += S / k
        den += 1.0 / (k * k)
    if den <= 0.0:
        return 0.5
    c = num / den
    return float(np.clip(c, 0.5, 0.999))


def power_law_distribution(edges, c):
    """Bin probabilities of the power-law model over the given intervals."""
    import numpy as np

    edges = np.asarray(edges, dtype=float).ravel()
    K = len(edges) - 1
    if K <= 0:
        return np.zeros(0)
    S = np.array([_survival(k, c) for k in edges], dtype=float)
    probs = np.empty(K, dtype=float)
    probs[0] = 1.0 - S[1]
    for i in range(1, K):
        probs[i] = S[i] - S[i + 1]
    probs = np.maximum(probs, 0.0)
    tot = probs.sum()
    if tot <= 0.0:
        return np.full(K, 1.0 / K)
    return probs / tot


def instant_share(y, n_classes):
    """Smoothed share of the rounds below 1.5 that crash exactly at 1.00."""
    import numpy as np

    y = np.asarray(y, dtype=int).ravel()
    c0 = float(np.sum(y == 0)) if n_classes > 0 else 0.0
    c1 = float(np.sum(y == 1)) if n_classes > 1 else 0.0
    share = (c0 + 0.5) / (c0 + c1 + 1.0)
    return float(np.clip(share, 0.002, 0.5))


def _n_classes(edges, instant):
    """Number of rows the model must predict: edges plus the optional instant bin."""
    import numpy as np

    edges = np.asarray(edges, dtype=float).ravel()
    if instant and len(edges) >= 2 and edges[0] <= 1.0 + 1e-9:
        return len(edges)
    return len(edges) - 1


def power_law_with_instant(edges, c, share):
    """Power-law probabilities with the first range split into instant / rest."""
    import numpy as np

    base = power_law_distribution(edges, c)
    if share is None or len(base) == 0:
        return base
    part = float(base[0]) * float(share)
    return np.concatenate([[part, float(base[0]) - part], base[1:]])


def empirical_distribution(y, n_classes, alpha=2.0):
    """Laplace-smoothed histogram over n_classes intervals."""
    import numpy as np

    if n_classes <= 0:
        return np.zeros(0)
    y = np.asarray(y, dtype=int).ravel()
    y = y[(y >= 0) & (y < n_classes)]
    counts = np.bincount(y, minlength=n_classes).astype(float)[:n_classes]
    total = counts.sum()
    return (counts + alpha) / (total + alpha * n_classes)


def markov_next(y, n_classes, alpha=6.0):
    """First-order Markov prediction, rows smoothed toward the marginal."""
    import numpy as np

    if n_classes <= 0:
        return np.zeros(0)
    y = np.asarray(y, dtype=int).ravel()
    marginal = empirical_distribution(y, n_classes)
    if len(y) == 0:
        return marginal
    T = np.zeros((n_classes, n_classes), dtype=float)
    for i in range(len(y) - 1):
        a, b = int(y[i]), int(y[i + 1])
        if 0 <= a < n_classes and 0 <= b < n_classes:
            T[a, b] += 1.0
    last = int(y[-1])
    if last < 0 or last >= n_classes:
        return marginal
    row = T[last]
    row_sum = row.sum()
    return (row + alpha * marginal) / (row_sum + alpha)


def _feature_row(m, y, i, n_classes, lags, window):
    """Single feature row describing the state just before round i."""
    import numpy as np

    logs_prev = np.log(np.maximum(m[i - lags:i], 1e-12))[::-1]
    win = np.log(np.maximum(m[i - window:i], 1e-12))
    mean = float(win.mean())
    std = float(win.std())
    frac = float(np.mean(m[i - window:i] < 1.5))
    prev_oh = np.zeros(n_classes, dtype=float)
    prev_oh[int(y[i - 1])] = 1.0
    prev2_oh = np.zeros(n_classes, dtype=float)
    prev2_oh[int(y[i - 2])] = 1.0
    run = 0
    j = i - 1
    while j >= 0 and m[j] < 1.5:
        run += 1
        j -= 1
    run_val = run / 10.0
    logmin = float(np.log(max(np.min(m[max(0, i - 3):i]), 1e-12)))
    return np.concatenate([logs_prev, [mean, std, frac], prev_oh, prev2_oh, [run_val, logmin]])


def build_features(m, y, n_classes, lags=5, window=10):
    """Build feature matrix, targets and the start index for one row per round."""
    import numpy as np

    m = np.asarray(m, dtype=float).ravel()
    y = np.asarray(y, dtype=int).ravel()
    n = len(m)
    start = max(lags, window, 2)
    d = lags + 5 + 2 * n_classes
    if n <= start:
        return np.empty((0, d)), np.empty((0,), dtype=int), n
    X = np.empty((n - start, d), dtype=float)
    targets = np.empty((n - start,), dtype=int)
    for idx, i in enumerate(range(start, n)):
        X[idx] = _feature_row(m, y, i, n_classes, lags, window)
        targets[idx] = y[i]
    return X, targets, start


def next_feature_row(m, y, n_classes, lags=5, window=10):
    """Feature row describing the situation now, shape (1, d) or None."""
    import numpy as np

    m = np.asarray(m, dtype=float).ravel()
    y = np.asarray(y, dtype=int).ravel()
    n = len(m)
    start = max(lags, window, 2)
    if n < start or n < 2:
        return None
    return _feature_row(m, y, n, n_classes, lags, window).reshape(1, -1)


def predict_all(m, y, edges, instant=True):
    """Return the four candidate forecasts for the next round."""
    import numpy as np

    m = np.asarray(m, dtype=float).ravel()
    y = np.asarray(y, dtype=int).ravel()
    edges = np.asarray(edges, dtype=float).ravel()
    K = _n_classes(edges, instant)

    empirical = empirical_distribution(y, K)
    out = {"empirical": empirical}

    try:
        c = fit_power_law_c(m, edges)
        share = instant_share(y, K) if K > len(edges) - 1 else None
        out["power_law"] = power_law_with_instant(edges, c, share)
    except Exception:
        out["power_law"] = empirical

    try:
        out["markov"] = markov_next(y, K)
    except Exception:
        out["markov"] = empirical

    try:
        from sklearn.ensemble import RandomForestClassifier

        X, targets, _ = build_features(m, y, K)
        row = next_feature_row(m, y, K)
        if row is None or len(X) < 2:
            out["random_forest"] = empirical
        else:
            rf = RandomForestClassifier(
                n_estimators=80, max_depth=3, min_samples_leaf=8,
                random_state=0, n_jobs=1,
            )
            rf.fit(X, targets)
            proba = rf.predict_proba(row)[0]
            full = np.zeros(K, dtype=float)
            for j, cls in enumerate(rf.classes_):
                full[int(cls)] = proba[j]
            out["random_forest"] = full
    except Exception:
        out["random_forest"] = empirical

    return out


def _log_loss(p, y_true):
    import numpy as np

    p = np.clip(np.asarray(p, dtype=float), 1e-12, 1.0)
    return float(-np.log(p[y_true]))


def _brier(p, y_true, n_classes):
    import numpy as np

    onehot = np.zeros(n_classes, dtype=float)
    onehot[y_true] = 1.0
    return float(np.sum((np.asarray(p, dtype=float) - onehot) ** 2))


def walk_forward(m, y, edges, window=60, min_train=40, instant=True):
    """Strict walk-forward backtest returning (scores, cumulative losses)."""
    import numpy as np
    import pandas as pd

    keys = ["power_law", "empirical", "markov", "random_forest"]
    score_cols = ["log_loss", "brier", "accuracy", "top2", "n"]
    m = np.asarray(m, dtype=float).ravel()
    y = np.asarray(y, dtype=int).ravel()
    edges = np.asarray(edges, dtype=float).ravel()
    K = _n_classes(edges, instant)
    n = len(m)
    start_i = max(min_train + 10, n - window)
    n_rounds = n - start_i

    if n_rounds < 12 or start_i < 0 or K <= 0:
        return (
            pd.DataFrame(columns=score_cols, index=keys, dtype=float),
            pd.DataFrame(columns=keys, dtype=float),
        )

    r_loss = {k: [] for k in keys}
    r_brier = {k: [] for k in keys}
    r_acc = {k: [] for k in keys}
    r_top2 = {k: [] for k in keys}
    round_indices = []

    for i in range(start_i, n):
        preds = predict_all(m[:i], y[:i], edges, instant=instant)
        y_true = int(y[i])
        for k in keys:
            p = np.asarray(preds[k], dtype=float)
            s = p.sum()
            if s > 0:
                p = p / s
            r_loss[k].append(_log_loss(p, y_true))
            r_brier[k].append(_brier(p, y_true, K))
            r_acc[k].append(1.0 if int(np.argmax(p)) == y_true else 0.0)
            order = np.argsort(p)[::-1]
            r_top2[k].append(1.0 if y_true in order[:2] else 0.0)
        round_indices.append(i)

    losses = pd.DataFrame(index=round_indices, columns=keys, dtype=float)
    for k in keys:
        arr = np.asarray(r_loss[k], dtype=float)
        losses[k] = np.cumsum(arr) / np.arange(1, len(arr) + 1)

    score_rows = {}
    for k in keys:
        score_rows[k] = {
            "log_loss": float(np.mean(r_loss[k])),
            "brier": float(np.mean(r_brier[k])),
            "accuracy": float(np.mean(r_acc[k])),
            "top2": float(np.mean(r_top2[k])),
            "n": int(len(round_indices)),
        }
    scores = pd.DataFrame(score_rows).T[score_cols]
    return scores, losses


def _acf(x, n_lags=8):
    import numpy as np

    x = np.asarray(x, dtype=float).ravel()
    n = len(x)
    out = np.zeros(n_lags, dtype=float)
    if n < 3:
        return out
    xc = x - np.mean(x)
    denom = float(np.dot(xc, xc))
    if denom <= 0.0:
        return out
    for k in range(1, n_lags + 1):
        if k < n:
            out[k - 1] = float(np.dot(xc[k:], xc[:-k]) / denom)
    return out


def _runs_test(m):
    """Runs test above and below the median (normal approximation)."""
    import math

    import numpy as np

    m = np.asarray(m, dtype=float).ravel()
    n = len(m)
    if n < 3:
        return 1.0
    med = np.median(m)
    above = m > med
    n_pos = int(above.sum())
    n_neg = n - n_pos
    if n_pos == 0 or n_neg == 0:
        return 1.0
    runs = 1
    for i in range(1, n):
        if above[i] != above[i - 1]:
            runs += 1
    mean = 2.0 * n_pos * n_neg / n + 1.0
    var = 2.0 * n_pos * n_neg * (2.0 * n_pos * n_neg - n) / (n * n * (n - 1))
    if var <= 0:
        return 1.0
    z = (runs - mean) / math.sqrt(var)
    p = 1.0 - math.erf(abs(z) / math.sqrt(2.0))
    return float(min(max(p, 0.0), 1.0))


def _transition_table(y, K):
    import numpy as np

    tbl = np.zeros((K, K), dtype=float)
    if len(y) < 2 or K <= 0:
        return tbl
    for i in range(len(y) - 1):
        a, b = int(y[i]), int(y[i + 1])
        if 0 <= a < K and 0 <= b < K:
            tbl[a, b] += 1.0
    return tbl


def _chi2_statistic(tbl):
    import numpy as np

    total = tbl.sum()
    if total <= 0:
        return 0.0
    row = tbl.sum(axis=1, keepdims=True)
    col = tbl.sum(axis=0, keepdims=True)
    expected = row * col / total
    mask = expected > 0
    if not np.any(mask):
        return 0.0
    return float(np.sum((tbl[mask] - expected[mask]) ** 2 / expected[mask]))


def _permutation_test(y, K, n_perm=800, seed=0):
    import numpy as np

    y = np.asarray(y, dtype=int).ravel()
    if len(y) < 3 or K <= 0:
        return None
    obs = _chi2_statistic(_transition_table(y, K))
    rng = np.random.default_rng(seed)
    count = 0
    for _ in range(n_perm):
        ys = rng.permutation(y)
        if _chi2_statistic(_transition_table(ys, K)) >= obs:
            count += 1
    return float((1 + count) / (1 + n_perm))


def signal_report(m, y, edges, instant=True):
    """Summarise whether the multiplier sequence shows any memory."""
    import numpy as np

    m = np.asarray(m, dtype=float).ravel()
    y = np.asarray(y, dtype=int).ravel()
    edges = np.asarray(edges, dtype=float).ravel()
    K = _n_classes(edges, instant)
    n = len(m)

    c = fit_power_law_c(m, edges) if n > 0 else 0.5

    ks_stat = None
    ks_p = None
    try:
        from scipy import stats as _stats

        u = np.clip(c / np.maximum(m, 1e-12), 0.0, 1.0)
        res = _stats.kstest(u, "uniform")
        ks_stat = float(res.statistic)
        ks_p = float(res.pvalue)
    except Exception:
        ks_stat = None
        ks_p = None

    logm = np.log(np.maximum(m, 1e-12))
    acf = _acf(logm, 8)
    acf_band = float(2.75 / np.sqrt(n)) if n > 0 else float("inf")

    runs_p = _runs_test(m)
    perm_p = _permutation_test(y, K, n_perm=800, seed=0) if K > 0 else None
    house_edge = 1.0 - c

    any_signal = False
    if ks_p is not None and ks_p < 0.05:
        any_signal = True
    if runs_p is not None and runs_p < 0.05:
        any_signal = True
    if perm_p is not None and perm_p < 0.05:
        any_signal = True
    if n > 0 and np.any(np.abs(acf) > acf_band):
        any_signal = True

    if any_signal:
        verdict = (
            "The sequence shows some statistical memory, but this is fragile and "
            "must be confirmed by the walk-forward score before trusting it."
        )
    else:
        verdict = (
            "The sequence shows no memory: it behaves like a memoryless draw, so "
            "the base distribution is the only trustworthy forecast."
        )

    return {
        "ks_stat": ks_stat,
        "ks_p": ks_p,
        "acf": acf,
        "acf_band": acf_band,
        "runs_p": runs_p,
        "perm_p": perm_p,
        "c": c,
        "house_edge": house_edge,
        "any_signal": any_signal,
        "verdict": verdict,
    }

