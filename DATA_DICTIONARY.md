# Data dictionary — PayGuard

All data is synthetic and fictional. Timestamps are ISO 8601 with a `+05:30` offset
(Asia/Kolkata) in CSV files, stored as UTC by Django and displayed in IST.

## 1. `data/synthetic/customers.csv` (200 rows)

| Column | Type | Description |
|---|---|---|
| `customer_id` | string, primary key | Customer identifier, e.g. `C001` |
| `customer_name` | string | Fictional name generated with Faker (`en_IN`) |
| `age` | integer, 21–72 | Customer age |
| `email` | string | Fictional email address (unique per customer) |
| `customer_since` | date (YYYY-MM-DD) | Relationship start date |
| `kyc_status` | enum | `VERIFIED`, `PENDING`, `EXPIRED`, `REVIEW_REQUIRED` |
| `kyc_last_verified` | date or empty | Last successful KYC verification; empty for PENDING customers |
| `customer_risk_score` | integer 0–100 | Synthetic customer risk score |

Distribution: 172 VERIFIED, 11 REVIEW_REQUIRED, 9 PENDING, 8 EXPIRED.

## 2. `data/synthetic/accounts.csv` (224 rows)

| Column | Type | Description |
|---|---|---|
| `account_id` | string, primary key | Account identifier, e.g. `A1001` |
| `customer_id` | string, foreign key → customers | Account owner |
| `account_type` | enum | `SAVINGS`, `CURRENT`, `SALARY` |
| `account_status` | enum | `ACTIVE`, `DORMANT`, `FROZEN` |
| `account_risk_score` | integer 0–100 | Synthetic account risk score (independent of labels) |
| `currency` | string | Always `INR` in the generated dataset |

Distribution: 209 ACTIVE, 10 DORMANT, 5 FROZEN. Customers hold one account, some hold two.

## 3. `data/synthetic/transactions.csv` (10,000 rows)

| Column | Type | Description |
|---|---|---|
| `transaction_id` | string, primary key | `TXN0000001` … assigned in chronological order |
| `account_id` | string, foreign key → accounts | Primary account of the customer for this transaction |
| `customer_id` | string, foreign key → customers | Customer performing/receiving the transaction |
| `transaction_timestamp` | ISO 8601 datetime with offset | Exact timestamp (second precision, timezone-aware) |
| `transaction_type` | string | `UPI`, `NEFT`, `IMPS`, `RTGS`, `CARD`, `ATM`, `SALARY` |
| `transaction_direction` | enum | `DEBIT` (outgoing) or `CREDIT` (incoming) |
| `amount` | decimal(14,2) | Amount in INR |
| `sender_account` | string | Sender account (own account for DEBIT) |
| `receiver_account` | string | Receiver account (own account for CREDIT) |
| `device_id` | string | Device used, e.g. `DEV-1a2b3c`; shared devices use `DEV-SH###` |
| `channel` | string | `MOBILE`, `NET_BANKING`, `ATM`, `POS`, `BRANCH` |
| `transaction_status` | enum | `SUCCESS`, `FAILED`, `REVERSED` |

Distribution: 6,298 DEBIT / 3,702 CREDIT; 9,563 SUCCESS / 327 FAILED / 110 REVERSED.
Only SUCCESS rows count towards rules and ML features.

Amount summary: total ₹36,211,478.70; mean ₹3,621.15; median ₹1,165.95; maximum ₹869,401.29.

## 4. `data/synthetic/scenario_labels.csv` (450 rows)

Ground truth for evaluation and demonstration. **Never used as a model feature.**

| Column | Type | Description |
|---|---|---|
| `scenario_id` | string | `SCN0001` … |
| `scenario_type` | enum | `KYC_VERIFICATION_GAP`, `TRANSACTION_BURST`, `RAPID_FUND_MOVEMENT`, `SHARED_DEVICE`, `LARGE_AMOUNT`, `ODD_HOURS_ACTIVITY`, `ROUND_AMOUNT_TRANSFER`, `DORMANT_ACCOUNT_REACTIVATION`, `HIGH_VELOCITY_BELOW_RULE`, `NEW_DEVICE_ACTIVITY` |
| `rule_hint` | string | `R1`–`R4`, or empty for the additional ML-only scenarios |
| `is_injected_risk` | boolean | Always `True` in this file |
| `customer_id` | string | Primary customer of the episode |
| `account_id` | string | Primary account of the episode |
| `device_id` | string | Device involved (shared-device episodes) |
| `transaction_ids` | string | Semicolon-separated transaction IDs belonging to the episode |
| `transaction_count` | integer | Number of transactions in the episode |
| `start_time` | ISO datetime | Episode start |
| `end_time` | ISO datetime | Episode end |
| `description` | string | Human-readable summary |

Counts: 100 KYC, 100 burst, 100 rapid movement, 100 shared device, 9 large amount,
9 odd hours, 8 round amount, 8 dormant reactivation, 8 high velocity below rule,
8 new device. Episodes contain 2,273 transactions in total.

## 5. `data/synthetic/dataset_manifest.json`

| Field | Description |
|---|---|
| `dataset_name`, `dataset_version`, `synthetic`, `licence` | Dataset identity and licensing statement |
| `seed` | Random seed (42) |
| `generation_config` | Customers, transactions, days, scenarios, start timestamp, timezone |
| `counts` | Customer/account/transaction/scenario counts |
| `kyc_status_distribution`, `account_status_distribution` | Value counts |
| `transaction_direction_distribution`, `transaction_status_distribution` | Value counts |
| `scenario_distribution` | Episode counts by scenario type |
| `amount_summary` | Total/mean/median/max amount |
| `time_range` | First and last transaction timestamps |
| `software_versions` | Faker, pandas, NumPy versions used |
| `files` | Row counts and SHA-256 per CSV |
| `dataset_fingerprint` | SHA-256 of `transactions.csv` (also stored in model metadata) |
| `notes` | Dataset usage notes |

## 6. Derived ML features (not stored as CSV columns)

| Feature | Type | Definition |
|---|---|---|
| `transaction_amount` | float | Amount of the current transaction |
| `transactions_count_rolling_1h` | integer | Successful transactions on the same account in the previous rolling 60 minutes, including the current one |
| `account_risk_score` | float | Account risk score joined from `accounts.csv` |
| `seconds_since_previous_transaction` | float or missing | Seconds since the previous successful transaction on the same account; missing for the first transaction and imputed with the training median |

## 7. Alert evidence stored in the database

`Alert.evidence` (JSON) is rule-specific:

**R1** — `customer_id`, `customer_name`, `transaction_id`, `transaction_amount`,
`kyc_status`, `transaction_timestamp`, `reason`.

**R2** — `customer_id`, `transaction_count`, `window_start`, `window_end`,
`window_seconds`, `total_amount`, `threshold`, `comparison`, `transaction_ids`.

**R3** — `account_id`, `incoming_transaction_id`, `incoming_amount`,
`incoming_timestamp`, `outgoing_transaction_ids`, `outgoing_amount`,
`percentage_moved`, `time_difference_seconds`, `thresholds`, `note`.

**R4** — `device_id`, `customer_ids`, `distinct_customer_count`, `window_start`,
`window_end`, `transaction_ids`, `note`.

**ML** — `model_version`, `anomaly_score`, `threshold`, `features`,
`feature_comparisons` (value, baseline median/p95/p99, comparison text), `transaction_ids`,
`note`.

`Alert.threshold_snapshot` stores the configured thresholds used at detection time, and
`Alert.rule_version` records the rule version.

## 8. Main database entities

| Model | Key fields |
|---|---|
| `Customer` | `customer_id` (PK), name, age, email, `customer_since`, `kyc_status`, `kyc_last_verified`, `customer_risk_score` |
| `BankAccount` | `account_id` (PK), `customer` FK, type, status, risk score, currency |
| `Transaction` | `transaction_id` (PK), `account` FK, `customer` FK, timestamp, type, direction, amount, sender/receiver, device, channel, status, `anomaly_score`, `is_anomalous` |
| `MonitoringRule` | `code` (unique), name, description, `is_enabled`, `config` JSON, version, updated by/at |
| `Alert` | source (RULE/ML), rule FK, customer FK, account FK, device, severity, status, title, explanation, evidence JSON, threshold snapshot, rule version, score, dedupe key, assignee, decision, timestamps |
| `AlertTransaction` | alert FK, transaction FK, `is_primary` (unique alert+transaction) |
| `InvestigationEvent` | alert FK, user FK, action (NOTE/ASSIGN/STATUS_CHANGE/DECISION), notes, from/to status, timestamp; append-only |
| `AuditLog` | user FK, action, entity type/id, details JSON, IP, timestamp; append-only |
| `ImportBatch` | kind, file name, uploader, total/imported/rejected/duplicate counts, errors JSON, status |
| `ModelRun` | trained at, model version, dataset fingerprint, training samples, features, params, threshold, metrics, artifact path, scikit-learn version, active flag |
| `Profile` | user FK, role (`ADMIN`/`OFFICER`/`AUDITOR`) |

## 9. Notes on consistency

* Timestamps are timezone-aware end-to-end. The API uses ISO 8601 with offsets; Django stores UTC.
* `sender_account` and `receiver_account` are the source of truth for R3's account-level matching; `account_id` is the customer's primary account for the transaction.
* Failed and reversed transactions are stored and displayed but excluded from all rules, ML features and anomaly scores.
* The synthetic labels in `scenario_labels.csv` are retained separately from the transaction table; the application does not import them, which prevents accidental label leakage into model features or rule logic.
