# PayGuard model methodology — Isolation Forest

This document describes the anomaly-detection pipeline exactly as implemented in
`ml/feature_engineering.py`, `ml/train_model.py`, `ml/predict.py` and `ml/evaluate_model.py`.
All numbers below come from the actual training run recorded in
`reports/model_evaluation.json` and `ml/artifacts/model_metadata.json` for the dataset with
fingerprint `9134e303…` (seed 42).

## 1. Why unsupervised anomaly detection

PayGuard does not have a reliable fraud label for real-time transactions. The synthetic
scenario labels exist only to *evaluate* the pipeline; they are not available at scoring
time. Isolation Forest is therefore used as a one-class, unsupervised outlier detector over
transaction-level numerical features. Its purpose is to surface behaviour that the four
predefined rules do not encode.

The isolation principle: an isolation tree repeatedly splits the data on random features and
random split values. Points that are isolated after fewer splits are, on average, more
unusual. Averaging over many trees gives an anomaly score.

The score is **not** a fraud probability, and the model never declares a transaction
fraudulent. It creates an alert for a compliance officer to investigate.

## 2. Data used

* Source: `data/synthetic/transactions.csv` and `accounts.csv` (synthetic, seed 42).
* Only `transaction_status == "SUCCESS"` rows are scored (9,563 of 10,000), matching the
  monitoring rules. Failed and reversed transactions are excluded.
* `scenario_labels.csv` supplies `is_injected_risk` **only** for evaluation, partitioning
  and reporting. It is never a feature and never used for fitting.

## 3. Feature engineering

Four features, defined once in `ml/feature_engineering.py` and reused at inference time:

| Feature | Definition | Notes |
|---|---|---|
| `transaction_amount` | Amount of the current transaction in INR | Taken directly from the transaction |
| `transactions_count_rolling_1h` | Number of successful transactions on the **same account** in the rolling 60 minutes ending at the current timestamp, including the current transaction | Computed with `searchsorted` over the account's sorted timestamps; unit-safe (no nanosecond assumptions) |
| `account_risk_score` | Synthetic account risk score 0–100 from `accounts.csv` | Generated independently of injected labels |
| `seconds_since_previous_transaction` | Seconds since the previous successful transaction on the same account | The first transaction of each account has no previous transaction, so the value is `NaN` |

Explicitly **excluded** from the feature matrix:

* `customer_id`, `account_id`, `transaction_id`
* `device_id`
* `kyc_status` and all verification fields
* ground-truth scenario labels
* monitoring-rule outcomes
* transaction direction/type/channel (categorical context, not used by the model)

### Missing-value treatment

The first transaction of an account has no previous gap. `SimpleImputer(strategy="median")`
is fitted **on the training baseline only**, and that same fitted imputer is saved with the
model and applied at inference. The impurity is therefore handled consistently and without
using validation/test information. The UI explanation shows "missing value imputed with the
training median" when applicable.

### Rolling-count semantics

For each account, timestamps are sorted. For each position *i*, the window is
`[t_i − 3600 s, t_i]` (inclusive). The count is the number of account transactions inside
that window, including the current one. A burst of 12 payments inside five minutes therefore
produces counts of 11–12 during the burst, while typical accounts have a median count of 1.

## 4. Chronological split with intact scenarios

* 70% earliest transactions → training
* next 15% → validation
* final 15% → test

Cut points are the 70th and 85th percentiles of the simulation timestamps
(2026-09-01 to 2026-10-01 IST). To prevent leakage from an episode spanning a boundary, every
transaction of a scenario is assigned to the partition of that scenario's start time.

| Partition | Rows | Baseline normal rows used for fitting |
|---|---|---|
| Training | 6,696 | 5,099 |
| Validation | 1,436 | — |
| Test | 1,431 | — |

(Only successful transactions are included in these counts; the small differences from the
raw split are due to failed/reversed records.)

## 5. Model configuration

```python
IsolationForest(
    n_estimators=200,
    contamination="auto",
    max_samples="auto",
    random_state=42,
)
```

The forest is fitted on the **baseline normal training rows only** (5,099 transactions, i.e.
training rows minus injected scenarios). The default parameters were retained: no tuning
experiment produced a documented improvement worth deviating from the specification, so the
reported configuration is the specified one.

## 6. Anomaly score and threshold

* `raw = model.score_samples(X)`; lower raw values are more abnormal.
* PayGuard stores `anomaly_score = -raw`, so **higher values are more unusual**. The same
  definition is used in training, evaluation and inference.
* `decision_function()` is not used for alerting; the sign disagreement with a custom
  threshold would make the two consistent-looking outputs misleading. (The training report
  records a sanity check that the two directions agree.)
* Threshold selection: `threshold = quantile(anomaly scores of validation NORMAL rows, 0.99)`
  → target **1% validation false-positive rate**.
* Selected threshold: **0.65875414**.
* The test partition is never used to choose the threshold or alter parameters.

Because the threshold is strict, and because roughly 21% of test transactions belong to
injected scenarios, recall is naturally limited. This is reported honestly rather than
tuned on the test set.

## 7. Evaluation (test partition, 1,431 rows)

| Metric | Validation | Test |
|---|---|---|
| Precision | 0.9262 | 0.9417 |
| Recall | 0.3770 | 0.3129 |
| F1 score | 0.5359 | 0.4697 |
| False-positive rate | 0.0103 | 0.0054 |
| Average precision (PR-AUC) | 0.7644 | 0.7359 |
| TP / FP / FN / TN | 138 / 11 / 228 / 1,059 | 97 / 6 / 213 / 1,115 |
| Flagged | 149 | 103 |

Positive class = transactions belonging to any injected scenario (310 of 1,431 test rows).

### Detection by scenario family (test, episode-level)

| Scenario family | Episodes | Episodes with ≥1 flagged transaction | Rate |
|---|---|---|---|
| TRANSACTION_BURST | 11 | 11 | 1.000 |
| RAPID_FUND_MOVEMENT | 15 | 10 | 0.667 |
| KYC_VERIFICATION_GAP | 11 | 5 | 0.455 |
| SHARED_DEVICE | 20 | 0 | 0.000 |
| DORMANT_ACCOUNT_REACTIVATION | 3 | 3 | 1.000 |
| ODD_HOURS_ACTIVITY | 1 | 1 | 1.000 |
| ROUND_AMOUNT_TRANSFER | 1 | 1 | 1.000 |
| HIGH_VELOCITY_BELOW_RULE | 2 | 1 | 0.500 |

Interpretation:

* Bursts are detected well through the rolling-count feature.
* Shared-device episodes are **not detectable** by per-transaction amount/count features:
  device identity was deliberately excluded. This is exactly why rule R4 exists.
* KYC gaps are invisible to the model (KYC status excluded), which is why R1 exists.
* Rapid movement is partly detected through amount/count/gap signals but is fundamentally a
  relational pattern (R3).
* The additional non-rule scenarios in the test partition: 8 of 22 transactions flagged
  (rate 0.3636), including all dormant-reactivation, round-amount and odd-hour episodes.

## 8. Comparison with the rule engine (same test partition)

| Detector | Precision | Recall | F1 | FPR |
|---|---|---|---|---|
| R1 KYC gap | 1.0000 | 0.0355 | 0.0685 | 0.0000 |
| R2 Transaction burst | 1.0000 | 0.4516 | 0.6222 | 0.0000 |
| R3 Rapid movement | 1.0000 | 0.1355 | 0.2386 | 0.0000 |
| R4 Shared device | 1.0000 | 0.3065 | 0.4691 | 0.0000 |
| R1–R4 combined | 1.0000 | 0.9290 | 0.9632 | 0.0000 |
| Isolation Forest | 0.9417 | 0.3129 | 0.4697 | 0.0054 |
| ML **or** rules | 0.9801 | 0.9548 | 0.9673 | 0.0054 |

The rules and the model are complementary: the rules have perfect precision on this synthetic
data because the injected episodes were designed around them, while the model adds recall for
unusual behaviour outside the rule definitions (at the cost of a few false positives). The
combined detector catches 296 of 310 labelled test transactions with 6 false positives.

## 9. Artifacts and reproducibility

`ml/artifacts/isolation_forest.joblib` contains:

```python
{
  "model": IsolationForest,
  "imputer": SimpleImputer,          # fitted on training baseline only
  "feature_columns": [...],
  "threshold": 0.65875414,
  "model_version": "iforest-1.0-191-9134e303",
  "feature_baseline": {...},         # median/p95/p99 used for explanations
  "sklearn_version": "1.9.1",
  "trained_at": "...",
  "dataset_fingerprint": "9134e303..."
}
```

`ml/artifacts/model_metadata.json` additionally stores the training timestamp, dataset
fingerprint, feature names, sample counts, parameters, random seed, threshold, evaluation
metrics and scikit-learn version.

Reproduce with:

```bash
python manage.py generate_demo_data
python manage.py train_anomaly_model
python ml/evaluate_model.py
```

`evaluate_model.py` reloads the saved artifact, rebuilds features, recomputes test metrics and
compares them with the stored metadata (`reproducibility_check.matches: true`). Training twice
with the same seed produces an identical threshold and identical metrics; this is covered by
`core/tests/test_ml_pipeline.py`.

## 10. Explainability approach

For each ML alert PayGuard stores:

* the anomaly score and the threshold,
* the four feature values of that transaction,
* the training-baseline median/p95/p99 for each feature,
* a plain-language comparison ("above the 99th percentile of the training baseline"),
* a note that the score is not a probability and the comparisons are not causal.

No SHAP, LIME or counterfactual method is implemented. The comparison shows *which values are
statistically unusual*, not *why the model produced the score*. The alert page states this
limitation next to the table.

## 11. Limitations

* Unsupervised scores are relative to the training distribution; drift requires retraining.
* Synthetic behaviour is simplified (no merchant categories, balances, seasonality or salary cycles).
* The model operates per transaction and cannot represent relationships (shared devices, fund chains).
* Strict threshold → modest recall; a lower threshold increases alerts and false positives.
* `account_risk_score` is a synthetic risk attribute; in a real bank it would need governance.
* The evaluation uses injected scenario labels which favour the four rules by construction.
* The model has not been validated on any public or real banking dataset.
