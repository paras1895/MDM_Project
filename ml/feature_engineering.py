"""Shared feature engineering for PayGuard anomaly detection.

This module is Django-free and is used by both training (ml/train_model.py) and
inference (core/services/ml_service.py), so the exact same transformations are
applied in both places.

Four features are used, as specified in the project report:

1. transaction_amount              - amount of the current transaction (INR)
2. transactions_count_rolling_1h   - successful transactions on the same account
                                     in the previous rolling 60 minutes, INCLUDING
                                     the current transaction
3. account_risk_score              - synthetic account risk score (0-100), created
                                     independently of the injected scenario labels
4. seconds_since_previous_transaction - seconds since the previous successful
                                     transaction on the same account; the first
                                     transaction of an account has a missing value
                                     (NaN) which is imputed from training medians.

Identifier fields, KYC status, device IDs, ground-truth labels and rule outcomes
are deliberately excluded from the feature matrix.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FEATURE_COLUMNS = [
    "transaction_amount",
    "transactions_count_rolling_1h",
    "account_risk_score",
    "seconds_since_previous_transaction",
]

FEATURE_DESCRIPTIONS = {
    "transaction_amount": "Transaction amount in INR.",
    "transactions_count_rolling_1h": (
        "Number of successful transactions on the same account in the rolling previous "
        "60 minutes, including the current transaction."
    ),
    "account_risk_score": "Synthetic account risk score between 0 and 100.",
    "seconds_since_previous_transaction": (
        "Seconds since the previous successful transaction on the same account. "
        "Missing for an account's first transaction and imputed with the training median."
    ),
}

ROLLING_WINDOW_SECONDS = 3600


def build_feature_frame(
    transactions: pd.DataFrame,
    accounts: pd.DataFrame,
    *,
    include_non_successful: bool = False,
) -> pd.DataFrame:
    """Return a chronological-per-account frame with the four model features.

    The returned frame keeps the original columns plus the engineered features.
    Rows are sorted by account and timestamp; callers that need an order matching
    their input should join back on ``transaction_id``.
    """
    required = {"transaction_id", "account_id", "transaction_timestamp", "amount", "transaction_status"}
    missing = required - set(transactions.columns)
    if missing:
        raise ValueError(f"transactions frame is missing columns: {sorted(missing)}")

    df = transactions.copy()
    df["transaction_timestamp"] = pd.to_datetime(df["transaction_timestamp"], utc=True)
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    if not include_non_successful:
        df = df[df["transaction_status"].astype(str).str.upper() == "SUCCESS"].copy()

    df = df.sort_values(
        ["account_id", "transaction_timestamp", "transaction_id"], kind="mergesort"
    ).reset_index(drop=True)

    counts = np.ones(len(df), dtype=int)
    seconds_since_previous = np.full(len(df), np.nan, dtype=float)

    if len(df):
        # Work with numpy datetime64 values and timedeltas instead of integer
        # nanoseconds: pandas 3 may store microsecond resolution, and assuming a
        # unit here silently turns the one-hour window into the wrong duration.
        # tz-aware columns can return an object array, so normalise through UTC
        # and strip the timezone before converting to a plain datetime64 array.
        timestamps = (
            df["transaction_timestamp"]
            .dt.tz_convert("UTC")
            .dt.tz_localize(None)
            .to_numpy()
            .astype("datetime64[ns]")
        )
        window = np.timedelta64(ROLLING_WINDOW_SECONDS, "s")
        one_second = np.timedelta64(1, "s")
        for _, positions in df.groupby("account_id", sort=False, observed=True).indices.items():
            pos = np.sort(np.asarray(positions))
            account_ts = timestamps[pos]
            left = np.searchsorted(account_ts, account_ts - window, side="left")
            counts[pos] = np.arange(1, len(pos) + 1) - left
            if len(pos) > 1:
                gaps = np.diff(account_ts) / one_second
                seconds_since_previous[pos[1:]] = gaps.astype(float)

    df["transactions_count_rolling_1h"] = counts
    df["seconds_since_previous_transaction"] = seconds_since_previous
    df["transaction_amount"] = df["amount"]

    risk = accounts[["account_id", "account_risk_score"]].copy()
    risk["account_risk_score"] = pd.to_numeric(risk["account_risk_score"], errors="coerce")
    df = df.merge(risk, on="account_id", how="left")

    return df


def feature_matrix(frame: pd.DataFrame) -> pd.DataFrame:
    """Select and order the model feature columns (may contain NaN)."""
    missing = [c for c in FEATURE_COLUMNS if c not in frame.columns]
    if missing:
        raise ValueError(f"feature frame is missing columns: {missing}")
    return frame[FEATURE_COLUMNS].astype(float)


def feature_baseline(frame: pd.DataFrame) -> dict[str, dict[str, float]]:
    """Descriptive statistics of the training baseline, used for explanations."""
    matrix = feature_matrix(frame)
    baseline = {}
    for column in FEATURE_COLUMNS:
        series = matrix[column].dropna()
        baseline[column] = {
            "mean": round(float(series.mean()), 4) if len(series) else 0.0,
            "median": round(float(series.median()), 4) if len(series) else 0.0,
            "p95": round(float(series.quantile(0.95)), 4) if len(series) else 0.0,
            "p99": round(float(series.quantile(0.99)), 4) if len(series) else 0.0,
            "min": round(float(series.min()), 4) if len(series) else 0.0,
            "max": round(float(series.max()), 4) if len(series) else 0.0,
        }
    return baseline
