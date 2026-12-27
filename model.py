"""
model.py — builds a causal feature matrix from past rounds, trains regression
and classification models, compares them honestly with naive baselines,
saves the best models to model.joblib and prints the next-round prediction.

Run:  python model.py
Outputs: model.joblib, outputs/model_metrics.json

Design notes
  * Every feature for round t uses only rounds t-1, t-2, ... (shift/rolling on
    the shifted series). No leakage from the target round.
  * Time-ordered split: first 70% of usable rows = train, last 30% = test.
    Rows are never shuffled.
  * Regression target is log(multiplier) (multiplicative, heavy-tailed), with
    metrics also reported on the raw multiplier scale.
  * Classifiers predict P(multiplier >= 2x / 5x / 10x).
  * A walk-forward (expanding window) evaluation of the regressors is added
    because a single 53-row holdout is noisy.
"""
from __future__ import annotations

import json
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    RandomForestClassifier,
    RandomForestRegressor,
)
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (
    accuracy_score,
    brier_score_loss,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
    roc_auc_score,
)
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

import stats_core as sc

warnings.filterwarnings("ignore", category=FutureWarning)

ROOT = sc.ROOT
OUT = sc.OUTPUT_DIR
OUT.mkdir(exist_ok=True)
MODEL_PATH = ROOT / "model.joblib"
SEED = 42
TEST_FRACTION = 0.30
CLASS_THRESHOLDS = [2.0, 5.0, 10.0]

FEATURES = [
    "lag_1", "lag_2", "lag_3", "lag_4", "lag_5",
    "log_lag_1", "log_lag_2", "log_lag_3", "log_lag_4", "log_lag_5",
    "roll_mean_5", "roll_mean_10", "roll_mean_20",
    "roll_std_5", "roll_std_10", "roll_std_20",
    "roll_median_10", "roll_max_10",
    "roll_frac_ge2_10", "roll_frac_ge5_10",
    "low_streak", "high_streak", "prev_below_2",
    "prev_gap_seconds", "roll_mean_gap_10",
    "round_index", "minutes_since_start",
]


# --------------------------------------------------------------------------- #
# Feature engineering (strictly causal)
# --------------------------------------------------------------------------- #
def build_features(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (features, extended_frame). One extra row is appended for the
    *next* round (multiplier = NaN); its feature row is the prediction row."""
    d = df.copy().reset_index(drop=True)
    n = len(d)
    med_gap = float(d["gap_seconds"].median()) if d["gap_seconds"].notna().any() else 15.0

    future = pd.DataFrame(
        [
            {
                "round_index": n,
                "timestamp": d["timestamp"].iloc[-1] + pd.Timedelta(seconds=med_gap),
                "multiplier": np.nan,
                "gap_seconds": med_gap,
            }
        ]
    )
    ext = pd.concat(
        [d[["round_index", "timestamp", "multiplier", "gap_seconds"]], future],
        ignore_index=True,
    )
    m = ext["multiplier"]
    past = m.shift(1)

    f = pd.DataFrame(index=ext.index)
    for k in range(1, 6):
        f[f"lag_{k}"] = m.shift(k)
        f[f"log_lag_{k}"] = np.log(m.shift(k))

    for w in (5, 10, 20):
        f[f"roll_mean_{w}"] = past.rolling(w).mean()
        f[f"roll_std_{w}"] = past.rolling(w).std()

    f["roll_median_10"] = past.rolling(10).median()
    f["roll_max_10"] = past.rolling(10).max()
    f["roll_frac_ge2_10"] = (past >= 2).rolling(10).mean()
    f["roll_frac_ge5_10"] = (past >= 5).rolling(10).mean()

    def trailing(mask: np.ndarray) -> np.ndarray:
        out = np.zeros(len(mask), dtype=float)
        c = 0
        for i, v in enumerate(mask):
            c = c + 1 if v else 0
            out[i] = c
        return out

    low_past = (past < 2).fillna(False).to_numpy()
    f["low_streak"] = trailing(low_past)
    f["high_streak"] = trailing(~low_past)
    f["prev_below_2"] = low_past.astype(float)

    # A round's own gap (timestamp_t - timestamp_{t-1}) is only known once round
    # t has ENDED, and longer rounds have larger multipliers, so using it would
    # leak the outcome. Only the gap of the PREVIOUS round is known beforehand.
    prev_gap = ext["gap_seconds"].astype(float).shift(1)
    f["prev_gap_seconds"] = prev_gap
    f["roll_mean_gap_10"] = prev_gap.rolling(10).mean()
    f["round_index"] = ext["round_index"].astype(float)
    prev_ts = ext["timestamp"].shift(1)
    f["minutes_since_start"] = (
        (prev_ts - ext["timestamp"].iloc[0]).dt.total_seconds() / 60.0
    ).astype(float)

    return f[FEATURES], ext


def training_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series, pd.DataFrame]:
    """Feature rows with a known target and complete features."""
    f, ext = build_features(df)
    y = ext["multiplier"].astype(float)
    usable = f.notna().all(axis=1) & y.notna()
    return f.loc[usable], y.loc[usable], ext


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
def regression_metrics(y_true_raw: np.ndarray, pred_log: np.ndarray) -> dict:
    pred_raw = np.exp(pred_log)
    return {
        "mae_raw": float(mean_absolute_error(y_true_raw, pred_raw)),
        "rmse_raw": float(np.sqrt(mean_squared_error(y_true_raw, pred_raw))),
        "r2_raw": float(r2_score(y_true_raw, pred_raw)),
        "mae_log": float(mean_absolute_error(np.log(y_true_raw), pred_log)),
        "rmse_log": float(np.sqrt(mean_squared_error(np.log(y_true_raw), pred_log))),
        "r2_log": float(r2_score(np.log(y_true_raw), pred_log)),
    }


def classification_metrics(y_true: np.ndarray, proba: np.ndarray) -> dict:
    pred = (proba >= 0.5).astype(int)
    auc = float(roc_auc_score(y_true, proba)) if len(np.unique(y_true)) > 1 else float("nan")
    return {
        "accuracy": float(accuracy_score(y_true, pred)),
        "auc": auc,
        "brier": float(brier_score_loss(y_true, proba)),
        "positive_rate_true": float(y_true.mean()),
        "positive_rate_predicted": float(pred.mean()),
    }


def make_regressors() -> dict:
    return {
        "Ridge": Pipeline([("scaler", StandardScaler()), ("ridge", Ridge(alpha=1.0))]),
        "RandomForest": RandomForestRegressor(
            n_estimators=400, min_samples_leaf=3, max_features=0.6, random_state=SEED
        ),
        "HistGradientBoosting": HistGradientBoostingRegressor(
            max_iter=300, learning_rate=0.05, max_depth=3, min_samples_leaf=10,
            l2_regularization=1.0, random_state=SEED,
        ),
    }


def make_classifiers() -> dict:
    return {
        "LogisticRegression": Pipeline(
            [("scaler", StandardScaler()), ("clf", LogisticRegression(C=0.2, max_iter=3000))]
        ),
        "RandomForest": RandomForestClassifier(
            n_estimators=400, min_samples_leaf=3, max_features=0.6, random_state=SEED
        ),
        "HistGradientBoosting": HistGradientBoostingClassifier(
            max_iter=200, learning_rate=0.05, max_depth=2, min_samples_leaf=12,
            l2_regularization=1.0, random_state=SEED,
        ),
    }


def walk_forward(
    X: pd.DataFrame, y_raw: pd.Series, y_log: np.ndarray, n_splits: int = 5
) -> pd.DataFrame:
    """Expanding-window CV: train on the past, test on the next block."""
    tscv = TimeSeriesSplit(n_splits=n_splits)
    rows = []
    for model_name in ["Baseline: last value", "Baseline: train mean", "Baseline: train median"] + list(
        make_regressors().keys()
    ):
        fold_maes_raw, fold_maes_log, fold_r2_log = [], [], []
        for tr, te in tscv.split(X):
            Xtr, Xte = X.iloc[tr], X.iloc[te]
            ytr_raw, yte_raw = y_raw.iloc[tr].to_numpy(), y_raw.iloc[te].to_numpy()
            ytr_log, yte_log = y_log[tr], y_log[te]
            if model_name == "Baseline: last value":
                pred_log = np.log(Xte["lag_1"].to_numpy(float))
            elif model_name == "Baseline: train mean":
                pred_log = np.full(len(te), np.log(ytr_raw.mean()))
            elif model_name == "Baseline: train median":
                pred_log = np.full(len(te), np.log(np.median(ytr_raw)))
            else:
                mdl = make_regressors()[model_name]
                mdl.fit(Xtr, ytr_log)
                pred_log = np.asarray(mdl.predict(Xte), dtype=float)
            pred_raw = np.exp(pred_log)
            fold_maes_raw.append(mean_absolute_error(yte_raw, pred_raw))
            fold_maes_log.append(mean_absolute_error(yte_log, pred_log))
            fold_r2_log.append(r2_score(yte_log, pred_log) if len(te) > 1 else np.nan)
        rows.append(
            {
                "model": model_name,
                "wf_mae_raw_mean": float(np.mean(fold_maes_raw)),
                "wf_mae_raw_std": float(np.std(fold_maes_raw)),
                "wf_mae_log_mean": float(np.mean(fold_maes_log)),
                "wf_mae_log_std": float(np.std(fold_maes_log)),
                "wf_r2_log_mean": float(np.nanmean(fold_r2_log)),
                "wf_folds": n_splits,
            }
        )
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# Prediction helpers (used by app.py too)
# --------------------------------------------------------------------------- #
def _next_row(df: pd.DataFrame) -> pd.DataFrame:
    f, _ = build_features(df)
    return f.iloc[[-1]]


def predict_next(df: pd.DataFrame, bundle: dict) -> dict:
    """Predict the NEXT round from the latest data using a saved bundle."""
    x_next = _next_row(df)
    pred_log = float(bundle["regressor"]["model"].predict(x_next)[0])
    pred_median = float(np.exp(pred_log))
    smear = float(bundle.get("smearing_factor", 1.0))
    q10, q90 = bundle["residual_quantiles"]["q10"], bundle["residual_quantiles"]["q90"]
    hist_q10, hist_q90 = np.percentile(df["multiplier"], [10, 90])

    probs = {}
    for t in CLASS_THRESHOLDS:
        key = f"{t:g}"
        clf = bundle["classifiers"][key]["model"]
        p_model = float(clf.predict_proba(x_next)[0, 1])
        k = int((df["multiplier"] >= t).sum())
        n = len(df)
        lo, hi = sc.wilson_ci(k, n)
        probs[f"{t:g}x"] = {
            "threshold": t,
            "model_prob": p_model,
            "historical_rate": k / n,
            "history_count": k,
            "history_n": n,
            "history_ci": [lo, hi],
            "classifier": bundle["classifiers"][key]["name"],
            "classifier_test_auc": bundle["classifiers"][key]["test_auc"],
        }

    return {
        "feature_row": x_next.iloc[0].to_dict(),
        "predicted_log": pred_log,
        "predicted_multiplier": pred_median,
        "expected_multiplier": pred_median * smear,
        "smearing_factor": smear,
        # multipliers cannot fall below 1.0x, so the lower bound is floored there
        "interval_80": [float(max(1.0, np.exp(pred_log + q10))), float(np.exp(pred_log + q90))],
        "historical_interval_80": [float(hist_q10), float(hist_q90)],
        "naive_last_multiplier": float(df["multiplier"].iloc[-1]),
        "probabilities": probs,
        "last_timestamp": str(df["timestamp"].iloc[-1]),
        "last_multiplier": float(df["multiplier"].iloc[-1]),
        "rounds_used": int(len(df)),
    }


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> None:
    df = sc.load_data()
    X_all, y_all, ext = training_frame(df)
    n = len(X_all)
    n_train = int(round(n * (1 - TEST_FRACTION)))
    X_train, X_test = X_all.iloc[:n_train], X_all.iloc[n_train:]
    y_train, y_test = y_all.iloc[:n_train], y_all.iloc[n_train:]
    y_train_log = np.log(y_train.to_numpy())
    y_test_log = np.log(y_test.to_numpy())

    print("=" * 78)
    print("MODEL TRAINING — next-multiplier prediction")
    print("=" * 78)
    print(f"  rounds in file              : {len(df)}")
    print(f"  rows with complete features : {n} (first 19 dropped for 20-round windows)")
    print(f"  time-ordered split          : train {n_train} rows "
          f"({df['timestamp'].iloc[0]} -> {df['timestamp'].iloc[n_train - 1]})")
    print(f"                                test  {n - n_train} rows "
          f"({df['timestamp'].iloc[n_train]} -> {df['timestamp'].iloc[-1]})")
    print(f"  features                    : {len(FEATURES)}")

    # ---------------- Regression ----------------
    reg_rows = []
    # baselines
    baseline_preds = {
        "Baseline: last value": np.log(X_test["lag_1"].to_numpy(float)),
        "Baseline: train mean": np.full(len(y_test), np.log(y_train.mean())),
        "Baseline: train median": np.full(len(y_test), np.log(np.median(y_train))),
    }
    for name, pred_log in baseline_preds.items():
        m = regression_metrics(y_test.to_numpy(), pred_log)
        m.update({"model": name, "is_baseline": True})
        reg_rows.append(m)

    fitted = {}
    for name, mdl in make_regressors().items():
        mdl.fit(X_train, y_train_log)
        pred_log = np.asarray(mdl.predict(X_test), dtype=float)
        m = regression_metrics(y_test.to_numpy(), pred_log)
        m.update({"model": name, "is_baseline": False})
        reg_rows.append(m)
        fitted[name] = mdl

    reg_table = pd.DataFrame(reg_rows)
    reg_table = reg_table[
        ["model", "is_baseline", "mae_raw", "rmse_raw", "r2_raw", "mae_log", "rmse_log", "r2_log"]
    ].sort_values("mae_log")
    print()
    print("REGRESSION (target = log multiplier) — holdout metrics")
    print(reg_table.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    best_baseline = reg_table[reg_table["is_baseline"]].sort_values("mae_log").iloc[0]
    best_model_row = reg_table[~reg_table["is_baseline"]].sort_values("mae_log").iloc[0]
    beats_baseline = bool(best_model_row["mae_log"] < best_baseline["mae_log"])
    print(f"\n  best baseline: {best_baseline['model']} (MAE log {best_baseline['mae_log']:.3f}) vs "
          f"best model: {best_model_row['model']} (MAE log {best_model_row['mae_log']:.3f}) -> "
          f"model {'BEATS' if beats_baseline else 'does NOT beat'} the baseline")

    # walk-forward evaluation
    wf = walk_forward(X_all, y_all, np.log(y_all.to_numpy()), n_splits=5)
    print()
    print("WALK-FORWARD (5 expanding folds) — regression")
    print(wf.to_string(index=False, float_format=lambda v: f"{v:.4f}"))

    # pick best non-baseline by holdout MAE on log scale
    model_rows = reg_table[~reg_table["is_baseline"]].sort_values("mae_log")
    best_name = str(model_rows.iloc[0]["model"])
    best_reg = fitted[best_name]
    print(f"\n  Selected regressor: {best_name} (lowest holdout MAE on log scale)")

    # smearing factor (Duan) for E[Y] on the raw scale, from TRAIN residuals only
    train_pred_log = best_reg.predict(X_train)
    resid_train = y_train_log - np.asarray(train_pred_log, dtype=float)
    smearing = float(np.mean(np.exp(resid_train)))

    # residual quantiles from TEST for an 80% prediction interval
    test_pred_log = np.asarray(best_reg.predict(X_test), dtype=float)
    resid_test = y_test_log - test_pred_log
    resid_q = {"q10": float(np.quantile(resid_test, 0.10)), "q90": float(np.quantile(resid_test, 0.90))}

    # feature importance (permutation on the test set, log-scale MAE)
    pi = permutation_importance(
        best_reg, X_test, y_test_log, scoring="neg_mean_absolute_error",
        n_repeats=30, random_state=SEED,
    )
    importance = (
        pd.DataFrame({"feature": FEATURES, "importance": pi.importances_mean, "std": pi.importances_std})
        .sort_values("importance", ascending=False)
        .reset_index(drop=True)
    )
    print("\n  Top 10 features (permutation importance, test MAE increase on log scale):")
    print(importance.head(10).to_string(index=False, float_format=lambda v: f"{v:.4f}"))

    # ---------------- Classification ----------------
    print()
    print("=" * 78)
    print("CLASSIFICATION — P(next multiplier >= threshold)")
    print("=" * 78)
    clf_metrics = {}
    classifiers = {}
    for t in CLASS_THRESHOLDS:
        ytr = (y_train >= t).astype(int).to_numpy()
        yte = (y_test >= t).astype(int).to_numpy()
        rows = []
        base = float(ytr.mean())
        # baseline: constant train base rate (equiv. DummyClassifier prior)
        m = classification_metrics(yte, np.full(len(yte), base))
        m.update({"model": "Baseline: train base rate", "is_baseline": True})
        rows.append(m)
        fitted_c = {}
        for name, mdl in make_classifiers().items():
            mdl.fit(X_train, ytr)
            proba = mdl.predict_proba(X_test)[:, 1]
            m = classification_metrics(yte, proba)
            m.update({"model": name, "is_baseline": False})
            rows.append(m)
            fitted_c[name] = mdl
        tab = pd.DataFrame(rows)[
            ["model", "is_baseline", "accuracy", "auc", "brier", "positive_rate_true", "positive_rate_predicted"]
        ].sort_values("auc", ascending=False)
        print(f"\n  threshold >= {t:g}x  (positive class: {int(yte.sum())}/{len(yte)} test rounds, "
              f"train base rate {base:.3f})")
        print(tab.to_string(index=False, float_format=lambda v: f"{v:.3f}"))

        # select best non-baseline by AUC
        best_row = tab[~tab["is_baseline"]].sort_values("auc", ascending=False).iloc[0]
        best_cname = str(best_row["model"])
        clf_metrics[f"{t:g}"] = {
            "threshold": t,
            "train_base_rate": base,
            "test_positive_rate": float(yte.mean()),
            "test_n": int(len(yte)),
            "selected": best_cname,
            "rows": tab.to_dict(orient="records"),
        }
        classifiers[f"{t:g}"] = {
            "name": best_cname,
            "model": fitted_c[best_cname],
            "test_auc": float(best_row["auc"]),
            "test_accuracy": float(best_row["accuracy"]),
            "test_brier": float(best_row["brier"]),
        }

    # ---------------- Bundle ----------------
    bundle = {
        "features": FEATURES,
        "regressor": {"name": best_name, "model": best_reg, "target": "log_multiplier"},
        "classifiers": classifiers,
        "regression_metrics": reg_table.to_dict(orient="records"),
        "walk_forward": wf.to_dict(orient="records"),
        "classification_metrics": clf_metrics,
        "feature_importance": importance.to_dict(orient="records"),
        "smearing_factor": smearing,
        "residual_quantiles": resid_q,
        "split": {
            "n_rows": int(n),
            "n_train": int(n_train),
            "n_test": int(n - n_train),
            "train_start": str(df["timestamp"].iloc[0]),
            "train_end": str(df["timestamp"].iloc[n_train - 1]),
            "test_start": str(df["timestamp"].iloc[n_train]),
            "test_end": str(df["timestamp"].iloc[-1]),
            "test_fraction": TEST_FRACTION,
        },
        "honest_summary": {
            "best_baseline": str(best_baseline["model"]),
            "best_baseline_mae_log": float(best_baseline["mae_log"]),
            "best_model_mae_log": float(best_model_row["mae_log"]),
            "model_beats_baseline": beats_baseline,
        },
    }

    # next-round prediction using ALL data (features of the appended next row)
    pred = predict_next(df, bundle)
    bundle["next_prediction"] = pred

    print()
    print("=" * 78)
    print("NEXT-ROUND PREDICTION (from the latest data)")
    print("=" * 78)
    print(f"  last round: {pred['last_timestamp']} at {pred['last_multiplier']:.2f}x")
    print(f"  predicted multiplier (median) : {pred['predicted_multiplier']:.3f}x")
    print(f"  estimated expected value      : {pred['expected_multiplier']:.3f}x  (smearing factor {smearing:.3f})")
    print(f"  80% prediction interval       : [{pred['interval_80'][0]:.3f}x, {pred['interval_80'][1]:.3f}x]")
    print(f"  historical 10-90% range       : [{pred['historical_interval_80'][0]:.3f}x, "
          f"{pred['historical_interval_80'][1]:.3f}x]")
    print(f"  naive 'last value' forecast   : {pred['naive_last_multiplier']:.3f}x")
    print("  probabilities:")
    for k, p in pred["probabilities"].items():
        print(f"    P(next >= {k:>4s}): model {p['model_prob']:.3f} ({p['classifier']}) | "
              f"historical {p['historical_rate']:.3f} [{p['history_ci'][0]:.3f}, {p['history_ci'][1]:.3f}] "
              f"({p['history_count']}/{p['history_n']})")

    joblib.dump(bundle, MODEL_PATH, compress=3)
    metrics_out = {
        "split": bundle["split"],
        "regression": reg_table.to_dict(orient="records"),
        "walk_forward": wf.to_dict(orient="records"),
        "classification": clf_metrics,
        "feature_importance": importance.to_dict(orient="records"),
        "smearing_factor": smearing,
        "residual_quantiles": resid_q,
        "selected_regressor": best_name,
        "next_prediction": {k: v for k, v in pred.items() if k != "feature_row"},
    }
    (OUT / "model_metrics.json").write_text(json.dumps(metrics_out, indent=2, default=float), encoding="utf-8")
    print(f"\nSaved model bundle : {MODEL_PATH}")
    print(f"Saved metrics      : {OUT / 'model_metrics.json'}")


if __name__ == "__main__":
    main()





