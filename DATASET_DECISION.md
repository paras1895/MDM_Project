# Dataset decision — PayGuard

This document records the dataset investigation behind PayGuard and why the primary
dataset is a purpose-built synthetic dataset. It separates what was verified from public
documentation from what was assumed, and it does not invent columns for datasets that lack
them.

## 1. Evaluation criteria

For each candidate we checked:

1. Accessibility and original source.
2. Available columns (timestamps, account/customer identifiers, amounts, directions).
3. Whether it contains ground-truth labels.
4. Whether it contains device identifiers or KYC information.
5. Size and licence, distinguishing the repository's software licence from the dataset licence.
6. Suitability for the four PayGuard rules and the Isolation Forest features.

## 2. Candidates

### 2.1 IBM AMLSim

* **Source:** <https://github.com/IBM/AMLSim> — a multi-agent simulator that generates
  synthetic banking transactions plus known money-laundering patterns.
* **Access:** open repository; the user generates data by running the simulator.
* **Output files (documented in the repository):** `accounts.csv`,
  `transactions.csv`, `cash_tx.csv`, `alert_accounts.csv`, `alert_transactions.csv`,
  `sar_accounts.csv`, `individuals-bulkload.csv`, `organizations-bulkload.csv`,
  `accountMapping.csv`, `resolvedentities.csv`, `tx_log.csv`, `tx_count.csv`,
  `diameter.csv`.
* **Sample account schema:** `ACCOUNT_ID, PRIMARY_CUSTOMER_ID, init_balance, start, end,
  country, business, suspicious, isFraud, modelID`.
* **Timestamps:** simulation steps/days (`start`/`end`), not wall-clock second-level
  timestamps. Running the simulator can produce finer logs, but not a ready-made
  timestamped CSV.
* **Identifiers:** account and customer identifiers, bank IDs, business types.
* **Labels:** `alert_transactions.csv` / `sar_accounts.csv` provide laundering labels.
* **KYC / device:** no KYC status field and no device identifiers.
* **Size:** parameter-driven; the repository itself contains only sample outputs.
* **Licence:** the repository is Apache-2.0. Generated outputs are produced by the user
  under the simulator's terms; there is no separate published dataset licence to rely on.
* **Verdict:** strong for graph/mule experiments, but requires running a Java simulator and
  lacks KYC and device fields required by R1 and R4.

### 2.2 IBM AML-Data

* **Source:** <https://github.com/IBM/AML-Data>; the maintained distribution is on Kaggle as
  *IBM Transactions for Anti Money Laundering (AML)*, plus an original Box download.
* **Access:** public, but large. The Kaggle collection contains HI/LI small, medium and
  large variants (the large files are tens of GB).
* **Transaction columns (Kaggle documentation):** `Timestamp` (Year/Month/Day Hour/Minute),
  `From Bank`, `Account`, `To Bank`, `Account`, `Amount Received`, `Receiving Currency`,
  `Amount Paid`, `Payment Currency`, `Payment Format`, `Is Laundering`.
* **Account columns:** `Bank Name`, `Bank ID`, `Account Number`, `Entity ID`, `Entity Name`.
* **Timestamps:** minute-level. Good granularity but not second-level.
* **Identifiers:** bank and account identifiers; entity identifiers in the account file.
* **Labels:** `Is Laundering` per transaction, plus pattern files for laundering patterns.
* **KYC / device:** none. There is no KYC status, no device ID, no customer date of birth,
  and no verification history.
* **Size:** HI-Small ≈ 5M transactions; other variants are much larger.
* **Licence:** the GitHub repository is Apache-2.0, but its README explicitly states that
  **the actual data is released under CDLA-Sharing-1.0**, not Apache-2.0. The Kaggle page
  lists the same CDLA-Sharing-1.0 licence. This distinction matters when redistributing data.
* **Verdict:** excellent labelled AML data for supplementary experiments, but too large for a
  college demo and missing KYC/device fields and second-level timestamps.

### 2.3 PaySim

* **Sources:** <https://www.msc-les.org/proceedings/emss/emss2016/emss2016_249.html> (paper)
  and <https://www.kaggle.com/datasets/ealaxi/paysim1> (dataset). Simulator code:
  <https://github.com/EdgarLopezPhD/PaySim>.
* **Access:** public on Kaggle (registration required); the simulator is open source.
* **Columns:** `step`, `type`, `amount`, `nameOrig`, `oldbalanceOrg`, `newbalanceOrig`,
  `nameDest`, `oldbalanceDest`, `newbalanceDest`, `isFraud`, `isFlaggedFraud`.
* **Timestamps:** `step` is an hourly counter — 744 steps for 30 days. There is no
  wall-clock timestamp, so sub-hour rolling windows cannot be reconstructed.
* **Identifiers:** customer/merchant identifiers (`nameOrig`, `nameDest`), but no account or
  bank identifiers, and no customer profile table.
* **Labels:** `isFraud` and `isFlaggedFraud`.
* **KYC / device:** none.
* **Size:** ~6.36 million rows, 30 simulated days, mobile-money transactions in an unnamed
  African market and local currency.
* **Licence:** the Kaggle dataset page's own terms apply; the simulator source repository is
  GPL-3.0. The two licences are separate, and the Kaggle page should be re-checked before any
  redistribution or reuse.
* **Verdict:** widely used and easy to obtain, but the hourly step counter, mobile-money-only
  schema and absence of KYC/device fields make it unsuitable as the primary PayGuard dataset.

## 3. Comparison for PayGuard requirements

| Requirement | AMLSim | IBM AML-Data | PaySim | PayGuard synthetic |
|---|---|---|---|---|
| Accessible without heavy download | ⚠ (must run simulator) | ⚠ (GB-scale) | ✅ | ✅ |
| Second-level timestamps | ❌ | ❌ (minute) | ❌ (hourly step) | ✅ |
| Account and customer identifiers | ✅ | ✅ | ⚠ (party IDs only) | ✅ |
| Amounts and directions | ✅ | ✅ | ✅ | ✅ |
| Ground-truth labels | ✅ | ✅ | ✅ | ✅ (separate file) |
| KYC status and verification date | ❌ | ❌ | ❌ | ✅ |
| Device identifiers | ❌ | ❌ | ❌ | ✅ |
| Realistic Indian banking context (INR) | ❌ (USD) | ⚠ (multi-currency) | ❌ (local currency) | ✅ (fictional INR) |
| Dataset licence clarity | ⚠ (generated) | ✅ CDLA-Sharing-1.0 (not Apache-2.0) | ⚠ (Kaggle terms) | ✅ project-generated |
| Size suitable for a demo | ⚠ | ❌ | ⚠ | ✅ (10,000 rows) |

## 4. Decision

**The primary PayGuard dataset is the dedicated synthetic dataset generated by
`core/services/dataset_generator.py`.**

Reasons:

1. Rules R1 and R4 need fields that none of the public candidates provide: KYC status with a
   verification date, and device IDs.
2. R2 and R3 need exact second-level timestamps and rolling windows; PaySim only has hourly
   steps, and the IBM datasets are minute-level.
3. The project requires a reproducible, small dataset (200 customers, 10,000 transactions,
   30 days) that can be regenerated from a seed and inspected row by row.
4. The synthetic generator can inject 450 labelled scenario episodes with known ground truth
   while keeping the labels in a separate file, so the ML pipeline can be evaluated honestly
   without label leakage.
5. Using a fictional dataset avoids any licensing or privacy concerns for an academic
   submission.

The dataset is entirely fictional (Faker-generated names and emails, synthetic accounts and
devices). It is **not** presented as real bank data, and no public dataset columns have been
copied or fabricated into it.

## 5. Public datasets as supplementary experiments

The public datasets remain valid for optional follow-up work:

* **IBM AML-Data (HI-Small)** — supervised AML classification experiments and pattern
  analysis, respecting CDLA-Sharing-1.0.
* **PaySim** — fraud-detection benchmarking at hourly granularity, respecting the Kaggle
  dataset terms.
* **AMLSim** — generate custom laundering topologies for graph experiments.

None of these are used by the PayGuard application, its trained model or its reported
metrics. Mixing them into the primary results without a matching schema would be misleading.

## 6. Verification notes

* Dataset facts above come from the repositories and dataset pages: IBM/AMLSim README and
  sample `accounts.csv`; IBM/AML-Data README and Kaggle dataset documentation; PaySim Kaggle
  dataset documentation and the PaySim simulator repository.
* The IBM AML-Data licence distinction (Apache-2.0 repository vs CDLA-Sharing-1.0 data) is
  stated in the repository README.
* No public dataset files were downloaded or sampled for this build, so no statistics about
  them are claimed here.
* The generated PayGuard dataset statistics are verified in `data/synthetic/dataset_manifest.json`
  and summarised in `README.md`.
