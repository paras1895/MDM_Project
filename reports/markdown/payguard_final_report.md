# PayGuard: An Explainable Banking Compliance and Transaction Monitoring System

**Final Report**

Submitted in partial fulfilment of the requirements for the degree of **[Degree / Programme]**

**[University Name]**
**[Department / School]**
**[Course Code and Course Name]**

**Submitted by:**

| Name | Roll number |
|---|---|
| [Team member 1] | [Roll number] |
| [Team member 2] | [Roll number] |
| [Team member 3] | [Roll number] |

**Supervisor:** [Supervisor name]
**Academic year:** [2025–26]
**Submission date:** [Date]

---

## Abstract

Payment banks and other regulated financial institutions are required to monitor customer transactions, identify suspicious behaviour and keep records that can be produced during an audit. In practice, monitoring systems often produce alerts that state a risk score or a rule name but give an investigator very little to work with. The result is a queue of cases that takes time to understand, decisions that are hard to defend later, and a weak audit trail.

This project, PayGuard, is a working prototype of a monitoring layer that puts evidence first. It was built with Django and a relational database, and it monitors a synthetic dataset of 200 customers, 224 bank accounts and 10,000 transactions over 30 simulated days. Four configurable rules cover KYC status gaps, transaction bursts, rapid pass-through of funds and shared devices. An Isolation Forest model adds anomaly detection over four numerical features: transaction amount, the number of transactions on the same account in the previous hour, account risk score and the gap since the previous transaction. The model is trained on normal transactions from the earliest 70% of the timeline; the threshold is set at the 99th percentile of normal validation scores, which targets a 1% false-positive rate.

On the held-out test period, the model reached precision 0.9417, recall 0.3129, F1 0.4697 and a false-positive rate of 0.0054. The four rules combined reached precision 1.0000 and recall 0.9290 on the same rows. Because the two approaches fail in different places, the union of rule and model alerts reached precision 0.9801, recall 0.9548 and F1 0.9673. These figures come from the project's own evaluation output, not from a published benchmark.

The contribution of the project is not a new detection algorithm. It is an integrated design in which every alert carries its rule version, thresholds, supporting transaction rows and, for model alerts, a comparison of each feature with the training baseline. A role-controlled investigation workflow records notes, assignments, status changes and decisions, and the audit log is append-only. The report also documents the limits of the result: the data is synthetic, the rules and the injected scenarios were designed together, and the model cannot see relationships such as shared devices or fund chains.

**Keywords:** banking compliance, anti-money laundering, transaction monitoring, Isolation Forest, explainable alerts, audit trail, KYC, Django

---

## 2. Introduction, Problem Statement, Objectives and Scope

### 2.1 Background

India's payments banks sit in an unusual position. They accept deposits and facilitate payments but cannot lend, and they operate at a scale where manual review of transactions is impossible. That combination makes automated monitoring both necessary and difficult. A payments bank has to know its customer, watch how the account behaves, and be able to explain later why a particular transaction was allowed, blocked or escalated.

The regulatory context is not abstract. In January 2024 the Reserve Bank of India used its powers under Section 35A of the Banking Regulation Act, 1949 to stop Paytm Payments Bank from accepting further deposits and credit transactions after 29 February 2024, later extended to 15 March 2024 [1][2]. The RBI's press release referred to "persistent non-compliances and continued material supervisory concerns" found in a system audit and a follow-up compliance validation. The direction followed an earlier order in March 2022 that stopped the bank from onboarding new customers [17]. Customers could still withdraw their balances, but the bank's core business was effectively frozen.

It is easy to read that episode as a story about one company. For a student of banking technology, the more useful reading is about systems. A supervisor's case is built from records: which customers were verified, when, by what process; which transactions moved through the system; what the monitoring software flagged; and what the institution did with those flags. If those records are incomplete, inconsistent or scattered across departments, the institution cannot demonstrate compliance even when individual employees are acting in good faith. The problem is therefore partly analytical and partly infrastructural.

PayGuard takes that reading as its starting point. It does not attempt to model a whole bank. It builds the smallest coherent system that connects customer KYC records, transaction data, detection logic, an investigator's decision and an audit trail, and it makes each connection visible in the interface.

### 2.2 Problem statement

Three problems motivated the project.

**Alerts without evidence.** Many monitoring dashboards reduce a case to a score, a colour and a customer ID. An officer then has to reconstruct the story from separate screens. This is slow, and it makes the eventual decision hard to justify. A useful alert should answer four questions immediately: what happened, which records prove it, which threshold was crossed, and what the customer's KYC position was at the time.

**Detection blind spots in both directions.** Threshold rules are transparent but rigid. They catch the pattern they were written for and miss nearby behaviour. Unsupervised models catch unusual combinations but produce scores that are difficult to interpret and can be unstable across populations. A realistic system needs both, and it needs to be honest about which one produced a given alert.

**Weak accountability.** A compliance decision is not only an operational act; it is a record. If a status can be changed without a trace, or an alert deleted, the institution cannot reconstruct what happened. The system therefore has to treat investigation events and audit entries as append-only records, not as ordinary editable rows.

The project's working problem statement is: *can a small, understandable system monitor transaction behaviour with explicit rules and an unsupervised model, present each alert with enough evidence for a compliance officer to act, and preserve a trustworthy record of the decision?*

### 2.3 Objectives

The project set out to:

1. Generate a reproducible synthetic banking dataset with customer KYC states, accounts, devices, exact transaction timestamps and known scenario labels that are kept separate from the features.
2. Implement four monitoring rules with rolling time windows and configurable thresholds, covering KYC gaps, transaction bursts, rapid movement of funds and shared devices.
3. Train and persist an Isolation Forest model on transaction-level numerical features, using a chronological split and a threshold chosen only on normal validation data.
4. Present every alert with its explanation, rule version, thresholds, supporting transactions and, where relevant, a feature-by-feature comparison against the training baseline.
5. Provide an investigation workflow with assignment, notes, status transitions and a recorded decision, restricted by role.
6. Record all material actions in an append-only audit log and make the history readable by the roles that need it.
7. Provide a dashboard, filterable operational pages, CSV exports and a documented setup so that the system can be run and assessed by someone other than its authors.

### 2.4 Scope

**In scope:** a single Django application with server-rendered pages; SQLite as the default database with environment-based configuration for PostgreSQL; four rules and one Isolation Forest model; a synthetic dataset of 10,000 transactions; three roles (administrator, compliance officer, auditor); CSV import with validation; reports and CSV export; automated tests; documentation.

**Out of scope:** real customer data, real payment rails, core banking integration, case management across departments, regulatory filing to FIU-IND, model risk governance, multi-factor authentication, encryption at rest, horizontal scaling, and any claim that the prototype is production-ready. The system also does not decide whether a transaction is fraudulent. It raises a case for a human to review.

### 2.5 Research questions

The evaluation is organised around four questions:

- **RQ1.** Do explicit rules and an unsupervised model detect different kinds of suspicious behaviour on the same data?
- **RQ2.** What does each approach cost in false positives at a defensible operating threshold?
- **RQ3.** Can an alert be explained using only stored evidence, without rerunning the detector?
- **RQ4.** Does the workflow preserve enough history to reconstruct who did what, and when?

### 2.6 Significance and disclaimer

For a student project, the value is in the integration: data generation, detection, explanation, human decision and audit in one runnable system. For a practitioner, the prototype illustrates a design pattern rather than a product. All customers, accounts, transactions, devices and names are fictional. The thresholds are project configuration values, not RBI-prescribed limits. The system must not be used to make decisions about real people.

---

## 3. Literature Review

### 3.1 The compliance obligation

India's anti-money laundering regime rests on the Prevention of Money Laundering Act, 2002 and the rules made under it [4]. Reporting entities are required to maintain records of transactions and to report suspicious transactions to the Financial Intelligence Unit. The Financial Action Task Force's Recommendation 20 sets the international expectation: if an institution suspects that funds are the proceeds of crime, it should report its suspicion promptly to the financial intelligence unit [5]. Recommendation 20 is supported by the wider FATF standards on customer due diligence and record keeping.

Customer due diligence is specified in India by the RBI's Master Direction on Know Your Customer, originally issued in 2016 and updated since [3]. The direction requires identification, verification, risk categorisation and periodic updation of customer records. The practical consequence for a monitoring system is that KYC status is not a static attribute. A customer can move from verified to review-required, and a transaction can occur while the record is out of date. That is a compliance event in its own right, independent of the amount or the pattern of the transaction.

The Paytm Payments Bank case shows what happens when supervisory findings accumulate [1][2][17]. The RBI's action was not a single-transaction enforcement; it followed an audit and a compliance validation. That is the sense in which record quality matters. A monitoring system that cannot reproduce its own alert history is poorly placed to survive that kind of examination.

### 3.2 Rule-based transaction monitoring

Rule-based monitoring is the default in banking because it is auditable. A rule has a name, a version, a threshold and a defined data window. An examiner can read it, and an engineer can test it. Typology-based systems encode known patterns: structuring below reporting thresholds, rapid movement of funds, unusually high velocity, multiple accounts sharing an identifier.

The weakness is equally well known. Fixed thresholds produce both false positives and false negatives, and they age badly as customer behaviour changes. A threshold that is appropriate for a salary account is absurd for a merchant. Rules also interact: a burst of small transactions may stay below an amount threshold while still being unusual. And a rule can only catch what someone thought to write down.

PayGuard treats rules as the transparent baseline rather than as a complete solution. Each rule is implemented as pure Python with no Django dependency, so it can be unit-tested at its boundaries and reused by the offline evaluation script. That design choice matters for the argument of this report: the rules are not buried inside view code.

### 3.3 Anomaly detection and machine learning in AML

Chandola, Banerjee and Kumar classify anomaly detection into statistical, proximity-based, classification-based and clustering-based approaches, and note that the choice depends on the availability of labels and on the notion of "normal" in the domain [8]. Financial crime detection usually lacks reliable labels at scoring time. Confirmed cases are a small, biased sample of the behaviour that was investigated, and the investigation itself was driven by the previous detector.

Isolation Forest, proposed by Liu, Ting and Zhou, avoids modelling a normal distribution explicitly [6][7]. It builds an ensemble of random binary trees. At each node, a random feature and a random split value are chosen, and the data is partitioned until points are isolated. Points that are isolated after fewer splits are, on average, more unusual. The average path length across the ensemble becomes an anomaly score. The method is attractive for transaction monitoring because it is unsupervised, scales reasonably, and does not assume a particular shape for the data.

The limitation is interpretability. A path through a random tree is not a causal story. The score is relative to the training distribution, so drift changes its meaning. And because the model looks at each row independently, it cannot represent relationships that matter in AML: several accounts controlled by one person, a device shared by a network of mules, or a chain of transfers that ends in a cash-out.

Academic work on AML often addresses those relationships with graph methods, and public datasets have been built for that purpose. The gap between graph research and a small compliance interface is one reason a per-transaction model is used here, with the relational patterns handled by rules.

### 3.4 Explainability and the human decision

The explainable AI literature offers two dominant local methods. LIME fits a simple surrogate model around a prediction [10]. SHAP assigns each feature a contribution based on Shapley values from cooperative game theory [9]. Both are useful, and both have limits: LIME's explanation depends on the sampling neighbourhood, and SHAP explains the model's output rather than the world.

PayGuard does not implement either. Instead it stores, at detection time, the four feature values, the anomaly score, the threshold and a training baseline (median, 95th and 99th percentiles). The alert page compares each value with that baseline and says, for example, that the amount is above the 99th percentile of normal training transactions. This is a descriptive explanation, not an attribution. The interface says so explicitly. The choice is deliberate: a small team can implement and defend a baseline comparison, whereas a SHAP pipeline adds a dependency and a second thing that can drift out of sync with the deployed model.

The human-in-the-loop literature in compliance makes a related point. An alert is not a decision. It is an invitation to investigate. The system therefore needs to record the investigator's reasoning, not only the detector's output. That is why the investigation events and the audit log are modelled as append-only records rather than as fields on the alert.

### 3.5 Public AML datasets

Three public resources were examined before building the dataset. The comparison is documented in the project's `DATASET_DECISION.md`; the summary matters here.

**PaySim** is a mobile-money simulator whose public dataset contains about 6.36 million transactions over 30 simulated days [11]. Its time axis is an hourly `step` counter, not a wall-clock timestamp. It has no KYC status, no device identifier and no account table. Sub-hour rolling windows cannot be reconstructed from it.

**IBM AMLSim** is a multi-agent simulator that generates transactions and known laundering topologies [13]. It is strong for graph experiments, but it requires running a Java simulator, and its outputs also lack KYC and device fields.

**IBM AML-Data** is a large synthetic dataset with minute-level timestamps and laundering labels [12]. The repository's software is Apache-2.0, but the data itself is released under CDLA-Sharing-1.0, a distinction that matters for redistribution. The smallest variant is still several million rows, and there is no KYC or device information.

None of the three supports the combination this project needs: second-level timestamps, a KYC status with a verification date, and a device identifier that can be shared across customers. Using one of them would have meant dropping two of the four rules or inventing columns that the dataset does not contain, which would misrepresent the source. The project therefore generated its own dataset and treated the public datasets as options for future work.

### 3.6 Research gap and positioning

The literature is rich on detection algorithms and on regulatory principles, and thinner on the small connective tissue between them: how an alert is presented, what evidence travels with it, how a decision is recorded, and how the whole chain is tested. That gap is not glamorous, but it is where a compliance system either works or becomes a queue of unread notifications.

PayGuard positions itself there. It does not claim a better detector. It claims a coherent, inspectable pipeline in which the detector's output is only one part of the record. The evaluation therefore reports detection metrics alongside a description of what the interface preserves.

## 4. Methodology or Analytical Framework

### 4.1 Overall approach

The project follows a design-science pattern rather than a purely empirical one. We built an artefact (the monitoring system), defined what a useful artefact would have to do, and then evaluated it against those requirements. The development cycle was closer to CRISP-DM than to a waterfall: data generation, feature work, rule implementation and interface design fed each other. Several requirements only became clear after we saw the first alerts, which is normal for a system whose output is a human decision.

The framework has four layers:

1. **Data layer** — synthetic customers, accounts and transactions, loaded into a relational schema.
2. **Detection layer** — four deterministic rules and one unsupervised model, both producing alert records with evidence.
3. **Decision layer** — role-controlled investigation, notes, assignment, status transitions and a recorded decision.
4. **Oversight layer** — dashboard, reports, CSV exports and an append-only audit log.

Separating detection from decision was the most important design choice. It allowed the rules and the model to be tested without a browser, and it kept the workflow identical for both kinds of alert.

### 4.2 System architecture

Figure 1 shows the runtime structure. Django serves server-rendered pages; there is no separate frontend build. The rule engine is pure Python with no Django imports, so it can be exercised by the offline evaluation script. The monitoring service loads successful transactions, runs the enabled rules, persists alerts idempotently and then invokes model scoring. Audit logging is called from the views and services but never blocks the main action.

```
        CSV files (data/synthetic)              Admin CSV upload
                    |                                  |
                    v                                  v
          generate_demo_data                  import_service
                    |                          (validate, reject,
                    |                           deduplicate)
                    +-------------+--------------------+
                                  |
                                  v
                         SQLite / PostgreSQL
                                  |
          +-----------------------+------------------------+
          |                       |                        |
    rule_engine              ml_service               audit_service
    (R1..R4, pure)       (Isolation Forest,          (append-only)
          |                artifact + threshold)            |
          +-----------+-----------+                        |
                      |                                    |
                      v                                    v
              Alert + AlertTransaction                  AuditLog
                      |
                      v
         InvestigationEvent (note / assign / status / decision)
                      |
                      v
        Dashboard · Reports · CSV exports · Audit history
```

**Figure 1.** System architecture. Detection and decision are separate services; every material action is written to the audit log.

### 4.3 Data model

The schema is small but deliberately normalised. `Customer` owns `BankAccount` records and `Transaction` records. `Alert` may point to a rule, a customer, an account and a device, and is linked to one or more transactions through `AlertTransaction`. `InvestigationEvent` and `AuditLog` are append-only. `MonitoringRule` stores the configuration and version, and `ModelRun` stores the training metadata and metrics.

| Model | Key fields | Purpose |
|---|---|---|
| `Customer` | customer_id, name, age, email, KYC status, kyc_last_verified, risk score | Identity and KYC position |
| `BankAccount` | account_id, customer, type, status, risk score | Account context |
| `Transaction` | transaction_id, account, customer, timestamp, direction, type, amount, device_id, status, is_anomalous | Evidence rows |
| `MonitoringRule` | code, name, config (JSON), version, is_enabled | Rule versioning |
| `Alert` | source, rule, severity, status, explanation, evidence (JSON), threshold_snapshot, anomaly_score, dedupe_key | Case record |
| `AlertTransaction` | alert, transaction | Many-to-many evidence link |
| `InvestigationEvent` | alert, user, action, notes, from_status, to_status | Case timeline |
| `AuditLog` | user, action, entity, details, IP, timestamp | System trail |
| `ImportBatch` | kind, file, counts, errors | Import history |
| `ModelRun` | model_version, threshold, features, metrics, artifact path | Reproducibility |
| `Profile` | user, role | Access control |

Two design details are worth calling out. First, alert evidence is stored as JSON at detection time rather than recomputed from current data. A rule change six months later must not rewrite the explanation of an old alert. Second, `InvestigationEvent` and `AuditLog` override `save()` and `delete()` to raise an error when an existing row is modified. The database is not protected by a trigger, so a determined administrator with direct SQL access could still change a record; within the application, however, the trail cannot be edited through any view or admin page.

### 4.4 Rule engine

All four rules operate on successful transactions only. Time windows are rolling windows measured from exact timestamps, not calendar days. Each rule returns a match containing the evidence and a deterministic dedupe key.

| Rule | Condition | Default configuration | Dedupe key |
|---|---|---|---|
| R1 KYC verification gap | Customer transacts while KYC is PENDING, EXPIRED or REVIEW_REQUIRED | statuses list | `R1:<customer>:<txn>` |
| R2 Unusually high frequency | More than 10 successful outgoing transactions by one customer in a rolling 5-minute window | count > 10, 300 s | `R2:<customer>:<window_start>` |
| R3 Rapid movement of funds | Incoming credit ≥ ₹20,000 and at least 80% moved out of the same account within 30 minutes | ₹20,000 / 80% / 30 min | `R3:<account>:<incoming_txn>` |
| R4 Shared device | At least 4 distinct customers use one device in a rolling 24-hour window | 4 customers / 24 h | `R4:<device>:<window_start>` |

Boundary behaviour was specified and tested rather than left to chance. R2 uses `count > 10`, so ten transactions do not trigger and eleven do; the 300-second boundary is inclusive. R3 triggers at exactly ₹20,000 and at exactly 80%, and a 31-minute gap does not match. R4 counts four distinct customers at exactly 24 hours, while four customers spread over 27 hours do not match. The written specification said "more than 10" while one presentation slide used "at least 10"; the implementation follows the written specification and exposes the comparison in the stored configuration, with tests for both.

R3 needs a short explanation because it is the rule most likely to be misread. For each qualifying incoming credit, the account's outgoing debits in the following 30 minutes are sorted chronologically and accumulated until the 80% threshold is reached. That smallest prefix becomes the evidence. The alert therefore means "these debits together moved at least 80% of that credit within the window". It does not prove that the same notes or bytes moved; the data has no fund-level linkage.

### 4.5 Machine-learning pipeline

Only successful transactions are scored (9,563 of 10,000). Four features are computed once in `ml/feature_engineering.py` and reused at inference:

1. `transaction_amount` — the current amount in INR.
2. `transactions_count_rolling_1h` — successful transactions on the same account in the inclusive 60 minutes ending at the current timestamp.
3. `account_risk_score` — the synthetic 0–100 account risk attribute.
4. `seconds_since_previous_transaction` — account-level gap; missing for the first transaction of an account.

Identifiers, device ID, KYC status, rule outcomes and the ground-truth scenario labels are excluded. The first-transaction gap is imputed with the median learned on the training baseline only, and the fitted imputer is saved with the model.

The split is chronological: 70% of transactions by timestamp for training, the next 15% for validation and the final 15% for test. Scenario episodes are kept intact by assigning every transaction in an episode to the partition of the episode's start time. This avoids a situation where half of a burst sits in training and half in test.

The model is `IsolationForest(n_estimators=200, contamination="auto", random_state=42)`, fitted on the 5,099 baseline normal training rows. The score is defined as `-score_samples()`, so higher means more unusual. The threshold is the 99th percentile of the anomaly scores of normal validation rows, which targets a 1% false-positive rate. The test partition is not used to choose the threshold or to tune parameters. This is a deliberately conservative choice, and it explains the modest recall reported later.

```
All transactions (10,000)
        |
        | keep SUCCESS only
        v
Successful transactions (9,563) -----> features (4 numerical)
        |
        | sort by timestamp; keep scenario episodes intact
        v
70% train (6,696)      15% validation (1,436)      15% test (1,431)
        |                       |                        |
        | drop injected         | normal rows only       | never touched
        | scenarios             | used for threshold     | until evaluation
        v                       v                        v
baseline normal (5,099)   99th percentile           precision, recall,
        |                 = 0.65875414              F1, FPR, AP
        v
Isolation Forest (200 trees, seed 42)
```

**Figure 2.** Training, threshold selection and evaluation. The test partition is held out until the final evaluation.

### 4.6 Explainability design

Every alert stores its explanation at detection time. Rule alerts store the rule code and version, the thresholds that were active, the evidence dictionary and the supporting transaction IDs. Model alerts store the anomaly score, the threshold, the four feature values and the training baseline (median, p95, p99). The alert page renders all of this next to the customer's KYC status and the transaction context.

The feature comparison is descriptive. It answers "how unusual is this value relative to normal training data?", not "why did the model produce this score?". The interface says so in the section itself, and the model methodology document repeats it. We considered adding SHAP, but a partial implementation would have added a dependency and a second explanation that could disagree with the stored evidence. For this prototype, a baseline comparison that is always available and always consistent was the better trade-off.

### 4.7 Investigation workflow and access control

The workflow is a small state machine:

```
            assign / note
                 |
                 v
   NEW ----> UNDER_REVIEW ----> CLOSED
    |             ^   |             ^
    |             |   v             |
    +--------> ESCALATED -----------+
                 (reopen to review)
```

**Figure 3.** Alert status transitions. CLOSED is final; a closed case accepts notes but not status changes.

Three roles are enforced server-side with decorators: administrator, compliance officer and auditor. Administrators manage rules, imports, training and monitoring, and can assign cases to anyone. Officers investigate and close cases, but can assign only to themselves. Auditors read alerts, reports and audit history, and cannot submit investigation actions. The templates hide unavailable controls, but the view checks are the actual boundary, and the test suite includes a request for every role against the restricted routes.

### 4.8 Audit design

Audit events are written for data generation, imports, rule changes, monitoring runs, model training, alert assignment, notes, status changes and decisions. The log stores the user, action, entity, a JSON details field, the IP address and a timestamp. It is readable by administrators and auditors. Nothing in the application updates or deletes an entry. This is a modest implementation of a control that real banks treat far more seriously, but it is enough to demonstrate the principle.

### 4.9 Evaluation method

The evaluation has four parts.

1. **Rule correctness** — unit tests at the boundaries described in Section 4.4, plus negative cases for failed and reversed transactions.
2. **Model performance** — precision, recall, F1, false-positive rate and average precision on the validation and test partitions, with a confusion matrix. Positive means "transaction belongs to an injected scenario".
3. **Complementarity** — the same test rows scored by the rules, by the model, and by the union of both. This directly addresses RQ1 and RQ2.
4. **Reproducibility** — the saved artifact is reloaded, features are rebuilt and test metrics are recomputed and compared with the stored metadata. A mismatch fails the check.

The test suite covers the rules, the ML pipeline, imports, authentication and role access, investigation transitions, reports, audit immutability and every page. It is run with `python manage.py test core.tests`; the current suite has 76 tests.

### 4.10 Implementation issues we had to fix

Three defects found during development are worth recording because they shaped the final design.

**Timestamp precision.** An early version of the one-hour rolling count assumed nanosecond timestamps. pandas 3 stores microsecond precision, so the window was silently wrong. The fix was to compute the window with a unit-safe NumPy timedelta and to add a test that compares the feature with a brute-force count on a small frame. This is the kind of bug that would have inflated or deflated a burst alert without any error message.

**A rule that ignored its own configuration.** R2 originally hard-coded `>` even though the comparison was stored in the rule config. The form and the engine disagreed. The engine now reads the comparison from config, and tests cover both `>` and `>=`.

**NaN in JSON evidence.** The first model alerts stored `NaN` for the missing previous-transaction gap. SQLite's JSON validation rejected the row, and the alert insert failed. The evidence builder now converts non-finite values to `null` and the explanation says the value was imputed. We kept the raw feature value in the feature comparison, where a missing value is meaningful.

### 4.11 Tools and versions

Python 3.13, Django 5.2.19, pandas 3.1.1, NumPy 2.5.5, scikit-learn 1.9.1, joblib 1.6.0 and Faker 40.63.0. The interface uses Django templates, Bootstrap 5.3.3, Bootstrap Icons, vanilla JavaScript and Chart.js 4.4.1. SQLite is the default database; PostgreSQL is configurable through environment variables but was not exercised in this build. No Node.js, React, Redis, Docker or external queue is used.

## 5. Case Description, Evidence Base or Dataset

### 5.1 The case that motivated the project

Paytm Payments Bank is a useful case because the public record describes a supervisory sequence rather than a single incident. In March 2022 the RBI stopped the bank from onboarding new customers [17]. In January 2024, after a comprehensive system audit and a compliance validation report, the RBI restricted deposits and credit transactions, citing persistent non-compliance and material supervisory concerns [1]. A follow-up direction on 16 February 2024 extended the deadline to 15 March, and its FAQ clarified that customers could still withdraw or use their balances [2].

We do not have access to the bank's internal systems, and this report makes no claim about what they contained. The case is used for one purpose: to justify the requirements of the prototype. A supervisor's finding is reconstructed from records. Therefore a monitoring system should preserve the customer's KYC position, the transactions that triggered an alert, the rule or model version, and the institution's response. PayGuard is a small working model of that record-keeping chain.

### 5.2 Why the dataset is synthetic

Section 3.5 summarised the public alternatives. Two requirements decided the matter. First, rules R1 and R4 need KYC status and device identifiers, and none of the public datasets has both (in fact, none has either in the form needed). Second, R2 and R3 need exact second-level timestamps; PaySim has hourly steps and the IBM datasets are minute-level. Adding columns that a source does not contain, or relabelling an hourly step as a timestamp, would have misrepresented the evidence.

The project therefore generated its own dataset. This is a limitation, not a virtue: synthetic behaviour is simpler than real banking, and the results cannot be generalised to a real institution. The compensating advantage is control. We know the ground truth, we can reproduce every row from a seed, and we can keep the labels out of the feature matrix.

### 5.3 Generation process

The generator is `core/services/dataset_generator.py`, run through `python manage.py generate_demo_data`. With seed 42 it produces:

- 200 customers with Faker-generated names and emails, ages, join dates, KYC statuses, verification dates and risk scores.
- 224 accounts, some customers holding more than one, with account type, status and a risk score.
- 10,000 transactions over 30 simulated days, from 1 September 2026 to 1 October 2026 in IST, with second-level timestamps, INR amounts, direction, type, channel, device and status.
- 450 scenario episodes, injected before the normal filler rows, so the episode count and total row count are both exact.

The generator writes five artefacts: `customers.csv`, `accounts.csv`, `transactions.csv`, `scenario_labels.csv` and `dataset_manifest.json`. The manifest records counts, distributions, the seed, file hashes and a dataset fingerprint (SHA-256 of the transaction file, `9134e303…`). The fingerprint is stored with the trained model so that a model can be traced to the exact data that produced it.

```
seed 42
  |
  +--> 200 customers --> 224 accounts --> device pool
  |
  +--> 450 scenario episodes (100 KYC, 100 burst, 100 rapid, 100 device, 50 extra)
  |         |
  |         v
  |    injected transactions (2,273)
  |
  +--> normal transactions (7,727) fill to exactly 10,000
            |
            v
     transactions.csv  +  scenario_labels.csv (evaluation only)
            |
            v
     SHA-256 fingerprint 9134e303…  -->  model metadata
```

**Figure 4.** Dataset generation and label separation. Scenario labels are written to a separate file and never imported into the application database.

### 5.4 Scenario catalogue

The injected episodes are the closest thing this project has to ground truth. Their distribution is shown below. The first four families correspond to the four rules; the remaining families are unusual behaviours that the model might catch.

| Scenario family | Episodes | What it injects |
|---|---|---|
| KYC verification gap | 100 | Transactions by customers whose KYC is pending, expired or under review |
| Transaction burst | 100 | More than ten outgoing payments in a five-minute window |
| Rapid fund movement | 100 | A large credit followed by outgoing debits covering at least 80% within 30 minutes |
| Shared device | 100 | Four or more customers transacting on one device inside 24 hours |
| Large amount | 9 | Amounts well above the customer's normal range |
| Odd hours | 9 | Activity at unusual times |
| Round amount transfer | 8 | Suspiciously round transfers |
| Dormant account reactivation | 8 | Sudden activity on a long-dormant account |
| High velocity below rule | 8 | Bursts that stay below the R2 threshold |
| New device activity | 8 | A device not seen before for that customer |

A note on interpretation: because 100 episodes per rule were injected, the rule engine's perfect precision on these rows is partly a property of the generator. The report treats this as a design check, not as evidence that the rules would be perfect on real data.

### 5.5 Schema and data dictionary

The three main files have the following columns. Full constraints and value ranges are in `DATA_DICTIONARY.md`.

| File | Columns |
|---|---|
| `customers.csv` | customer_id, customer_name, age, email, customer_since, kyc_status, kyc_last_verified, customer_risk_score |
| `accounts.csv` | account_id, customer_id, account_type, account_status, account_risk_score, opened_date |
| `transactions.csv` | transaction_id, account_id, customer_id, transaction_timestamp, transaction_direction, transaction_type, amount, device_id, channel, transaction_status, description |
| `scenario_labels.csv` | scenario_id, scenario_type, customer_id, account_id, start_time, end_time, transaction_ids, is_injected_risk |

Timestamps are ISO 8601 with the IST offset, for example `2026-09-05T10:15:00+05:30`. Amounts are positive decimals in INR. `device_id` is null for a small number of branch-originated transactions, which is realistic and is handled by the rules.

### 5.6 Dataset statistics

| Measure | Value |
|---|---|
| Customers | 200 |
| Accounts | 224 |
| Transactions | 10,000 |
| Successful / failed / reversed | 9,563 / 327 / 110 |
| Debit / credit | 6,298 / 3,702 |
| Scenario episodes | 450 |
| Transactions inside scenarios | 2,273 |
| Normal transactions | 7,727 |
| Total value | ₹36,211,478.70 |
| Mean / median transaction | ₹3,621.15 / ₹1,165.95 |
| Largest transaction | ₹869,401.29 |
| Distinct devices | 1,198 |
| KYC distribution | 172 verified, 11 review required, 9 pending, 8 expired |
| Account status | 209 active, 10 dormant, 5 frozen |

### 5.7 Data quality controls

The generator enforces referential integrity before writing: every transaction account exists, every account customer exists, and every scenario's transaction IDs exist. It also enforces the intended row count by generating episodes first and filling the remainder with normal transactions. The import service repeats the relationship checks for uploaded files and rejects rows with unknown accounts or duplicate IDs.

Labels are kept out of the application database entirely. They are used by `ml/train_model.py` only to separate baseline normal rows from scenario rows for the split, and by `ml/evaluate_model.py` to score the final result. The feature builder never reads the label file. This separation is tested: one test asserts that the feature columns contain only the four permitted names.

### 5.8 Evidence base for this report

The numbers in Section 6 come from four sources: `reports/model_evaluation.json` (model metrics and the rule comparison), the application database (alert and transaction counts), the synthetic manifest (dataset statistics) and the test runner. The model artifact records the dataset fingerprint, feature list, threshold and scikit-learn version, so the evaluation can be repeated. The database state at the time of writing contains 1,307 alerts, 907 of which are model alerts, and 169 high-severity alerts. All alerts are in NEW status because the demo investigations described in the team runbook are not part of the evaluation data.

### 5.9 Ethical and legal considerations

The dataset is entirely fictional. Names and emails are generated by Faker, account numbers are synthetic, and no real customer, device or transaction is represented. There is no personal data to protect, and no licence restricts redistribution of the generated files. The public datasets discussed in Section 3.5 are not redistributed; their licences are recorded so that future work does not accidentally treat the IBM AML-Data repository licence as the data licence.

The system is presented as an academic prototype. It must not be used to make decisions about real customers, and its thresholds are not regulatory limits. The report says this in the scope, in the interface footer and in the project README.

### 5.10 Limits of the evidence base

Three limits follow from the design. The behaviour is simulated, so the model's precision and recall describe this dataset and not a bank. The injected scenarios were written by the same team that wrote the rules, which makes the rule results optimistic. And the dataset has no merchant categories, balances, salary cycles or seasonality, so a model trained on it would not transfer without retraining on real data.

## 6. Analysis, Findings and Interdisciplinary Discussion

### 6.1 What the system produced

The full monitoring run over the 10,000-transaction dataset produced 1,307 alerts. Of these, 400 are rule alerts, exactly 100 from each of R1 to R4, and 907 are model alerts. The severity split is 169 HIGH and 1,138 MEDIUM. At the time of writing all alerts are in NEW status because the investigation workflow was exercised separately and the demo database was left untouched.

The even 100-per-rule figure is not a coincidence. The generator injects 100 episodes per rule family, so each rule finds roughly one alert per episode. That makes the full-run counts easy to explain but unsuitable for judging precision: the data was built to contain those patterns. The honest comparison is on the held-out test partition, where the labels are known but were not used by either detector.

### 6.2 Rule performance on the test partition

The test partition contains 1,431 successful transactions, of which 310 belong to injected scenarios. Table 6.1 shows what each rule did on those rows. Precision is perfect for every rule, which is expected: the episodes were generated to satisfy the rule definitions, and the rules do not fire on normal rows in this dataset.

**Table 6.1.** Rule results on the held-out test partition.

| Detector | Alerts | Transactions flagged | Precision | Recall | F1 | FPR |
|---|---|---|---|---|---|---|
| R1 KYC gap | 11 | 11 | 1.0000 | 0.0355 | 0.0685 | 0.0000 |
| R2 Transaction burst | 11 | 140 | 1.0000 | 0.4516 | 0.6222 | 0.0000 |
| R3 Rapid movement | 15 | 42 | 1.0000 | 0.1355 | 0.2386 | 0.0000 |
| R4 Shared device | 20 | 95 | 1.0000 | 0.3065 | 0.4691 | 0.0000 |
| R1–R4 combined | 57 | 288 | 1.0000 | 0.9290 | 0.9632 | 0.0000 |

The recall differences are more informative than the precision figures. R2 flags 140 transactions because a burst episode contains many payments; one alert covers the whole burst, so transaction-level recall is high. R3 flags 42 transactions from 15 alerts, and its recall is lowest because a rapid-movement episode is a sequence: the model and the rule see only part of it, and the positive label is attached to every transaction in the episode. R1 flags exactly one transaction per KYC episode, which is why 11 alerts produce 11 positives.

This is a useful finding in itself. A rule's transaction-level recall depends on how many rows the episode contains, not only on whether the rule caught the case. Reporting alert-level and transaction-level results separately would be clearer, and future work should do that explicitly.

### 6.3 Model performance

Table 6.2 repeats the model metrics from the evaluation file. The validation column is the period used to choose the threshold; the test column is untouched until the final evaluation.

**Table 6.2.** Isolation Forest performance. Positive class = transaction belongs to an injected scenario.

| Metric | Validation | Test |
|---|---|---|
| Precision | 0.9262 | 0.9417 |
| Recall | 0.3770 | 0.3129 |
| F1 | 0.5359 | 0.4697 |
| False-positive rate | 0.0103 | 0.0054 |
| Average precision (PR-AUC) | 0.7644 | 0.7359 |
| True positives | 138 | 97 |
| False positives | 11 | 6 |
| False negatives | 228 | 213 |
| True negatives | 1,059 | 1,115 |
| Flagged | 149 | 103 |

The test confusion matrix is TN 1,115, FP 6, FN 213, TP 97. The model is precise: when it flags a transaction, it is right about 94% of the time. It is not sensitive: it misses about two-thirds of the scenario transactions. That is the direct consequence of choosing the 99th percentile of normal validation scores as the threshold. The operating point was chosen before looking at the test set, and we kept it.

Average precision of 0.7359 is a fairer summary than F1 here because the positive class is only 21.7% of the test rows and the threshold is extreme. A precision-recall curve shows that the model can trade precision for recall; the deployed threshold simply sits at the conservative end.

The six false positives are worth examining. They are ordinary transactions whose combination of amount, rolling count, risk score and gap looked unusual relative to the training baseline. Without a review, they would consume officer time. With the alert page, an officer can see which feature was unusual and dismiss the case quickly. That is the practical value of the feature comparison: it shortens the cost of a false positive.

### 6.4 Rules and model are complementary

Table 6.3 puts both detectors on the same test rows. The union marks a transaction as suspicious if either the rules or the model flags it.

**Table 6.3.** Detector comparison on the test partition.

| Detector | Precision | Recall | F1 | FPR |
|---|---|---|---|---|
| Rules R1–R4 | 1.0000 | 0.9290 | 0.9632 | 0.0000 |
| Isolation Forest | 0.9417 | 0.3129 | 0.4697 | 0.0054 |
| Model OR rules | 0.9801 | 0.9548 | 0.9673 | 0.0054 |

The union catches 296 of 310 positive test transactions with 6 false positives and 14 false negatives. Of the 103 transactions flagged by the model, 89 were also flagged by at least one rule; 14 were model-only. Those 14 are the model's distinctive contribution, and they are exactly the cases the rules were not written for.

This answers RQ1 and RQ2 together. The rules and the model do detect different things, and combining them improves recall by 2.6 percentage points over the rules alone at the cost of six false positives on 1,431 rows. Whether that trade is worth it depends on the cost of an investigation and the cost of a missed case, which is a management decision, not a modelling one.

### 6.5 Detection by scenario family

The aggregate metrics hide where each detector works. Table 6.4 breaks the test set down by scenario family at episode level.

**Table 6.4.** Model detection by scenario family (test partition, episode level).

| Scenario family | Episodes | Episodes with ≥1 flagged transaction | Rate |
|---|---|---|---|
| Transaction burst | 11 | 11 | 1.000 |
| Rapid fund movement | 15 | 10 | 0.667 |
| KYC verification gap | 11 | 5 | 0.455 |
| Shared device | 20 | 0 | 0.000 |
| Dormant account reactivation | 3 | 3 | 1.000 |
| Odd hours | 1 | 1 | 1.000 |
| Round amount | 1 | 1 | 1.000 |
| High velocity below rule | 2 | 1 | 0.500 |

The pattern is exactly what the feature set predicts. Bursts are visible through the rolling count, so all 11 test episodes are caught. Rapid movement is partly visible through amount and gap, but the model sees one transaction at a time, so 10 of 15 episodes are caught. KYC gaps are invisible because KYC status is deliberately excluded from the features; the five episodes that were caught were caught for other reasons, not because the model understood KYC. Shared devices are completely invisible because device ID is excluded. This is not a model failure; it is a boundary of the design, and it is why R1 and R4 exist.

The additional non-rule scenarios are also instructive. All three dormant-reactivation episodes, the single odd-hours episode and the single round-amount episode were caught. The sub-threshold velocity episodes were caught in one of two cases. These are the behaviours that motivated adding an unsupervised component in the first place.

### 6.6 What the alert actually shows

A metric table does not demonstrate explainability, so consider a typical R3 alert. The alert page first states the rule and the reason: an incoming credit of at least ₹20,000 was followed by outgoing debits that together covered at least 80% of it inside 30 minutes. The threshold table repeats the configured values and the rule version. The supporting-transactions table lists the credit and the prefix of debits used by the rule, with timestamps to the second, amounts, direction and device. The evidence dictionary shows the incoming amount, the accumulated outgoing amount, the computed percentage and the count of debits. The customer panel shows KYC status and risk score at the time of review.

An officer reading that page can reconstruct the rule's reasoning without opening another screen. If the debits are rent and school fees, the case can be closed with a note. If they are transfers to newly created accounts, it can be escalated. The system does not make that judgement, and the wording avoids implying that it has.

For a model alert, the same page adds a feature table. Suppose the amount is above the 99th percentile and the rolling count is 12 against a baseline median of 1. The comparison column says so, and a note under the table states that these comparisons are descriptive, not causal. The officer still has to look at the customer's history. That is the correct division of labour: the model narrows the queue, the human decides.

### 6.7 Reproducibility and testing

`ml/evaluate_model.py` reloads the saved artifact, rebuilds the features from the same CSVs, recomputes the test metrics and compares them with `model_metadata.json`. The current run reports a match. Training twice with seed 42 produces the same threshold and the same metrics, which is covered by a test. The model version string `iforest-1.0-191-9134e303` encodes the feature-set version, the training sample count and the first eight characters of the dataset fingerprint.

The application test suite has 76 tests. They cover rule boundaries (10 versus 11 transactions, exactly 300 seconds, exactly ₹20,000, 79% versus 80%, 30 versus 31 minutes, three versus four customers, the 24-hour boundary), failed and reversed transactions, dedupe keys, feature construction, label separation, imputation, artifact round-trip, import validation, authentication and role access, the investigation state machine, report exports, audit immutability and every page. The suite is not a formality; it caught two of the three defects described in Section 4.10.

### 6.8 Interdisciplinary discussion

The project sits at the intersection of four fields, and each one changes how the technical result should be read.

**Compliance and law.** A regulator does not see the model's F1 score. It sees records: was the customer verified, was the transaction monitored, was the alert reviewed, who decided and on what basis. That is why the evidence snapshot, rule version and append-only trail matter more than a marginal gain in recall. The design also reflects the proportionality principle in the KYC Master Direction [3]: a shared device is a reason to look, not a finding. The interface says this explicitly, which is a legal safeguard as much as a design choice.

**Operations.** A queue of 1,307 alerts for 200 customers would be unmanageable in a real bank, and the number is inflated by the generator (450 episodes in 30 days). The prototype shows the mechanics of triage, not a realistic workload. In production, alert volume is a staffing variable: every additional rule or lower threshold adds cases, and the cost of reviewing a false positive is real. The reports page exists partly to make that workload visible to a manager.

**Human factors.** An explanation can create automation bias. If the page says "above the 99th percentile", an officer may treat it as evidence of wrongdoing. The interface reduces that risk by using neutral language, by showing the baseline rather than a verdict, and by requiring a written decision to close a case. The state machine also prevents silent reopening, which forces a new note if circumstances change. These are small controls, but they shape behaviour.

**Ethics and privacy.** Device identifiers are sensitive. In this dataset they are synthetic, but in a real system device graphs can reveal household relationships and location patterns. A shared-device alert must not become a proxy for penalising families or small merchants. The same concern applies to the account risk score, which is a synthetic attribute here but would need governance in production: who sets it, what data feeds it, and how a customer can challenge it. The report does not resolve those questions; it flags them.

**Information systems.** Two engineering decisions carry most of the operational value. Idempotent alert creation means a scheduled monitoring job can be retried safely, which is essential in any real deployment. Separating detection from decision means the rule engine and the model can be replaced without rewriting the investigation workflow. Both are examples of what Sculley et al. call the hidden technical debt of machine-learning systems: the model is a small part of the system, and the surrounding data and workflow code is where reliability is won or lost [14].

### 6.9 Answers to the research questions

**RQ1 — do rules and the model detect different behaviour?** Yes, but the difference is structured. The rules cover the relational and categorical patterns (KYC status, shared devices, fund movement) that the model's four numerical features cannot represent. The model adds recall on unusual combinations within a single transaction. On the test set, 14 of 103 model flags were not covered by any rule.

**RQ2 — what does each cost in false positives?** At the chosen operating point, the rules produced no false positives on the test rows and the model produced six. The union therefore inherits the model's false-positive rate (0.0054) while gaining recall. The comparison is specific to this synthetic dataset; the rule figure would not survive real data unchanged.

**RQ3 — can an alert be explained from stored evidence?** Yes for both alert types. Rule alerts store thresholds, rule version and evidence transactions. Model alerts store the score, threshold, feature values and baseline. The explanation is descriptive, not causal, and the interface says so. A reviewer can reconstruct the trigger without rerunning the detector, which also makes old alerts stable when rules change.

**RQ4 — does the workflow preserve history?** Within the application, yes. Investigation events record every note, assignment and status transition with user and timestamp, and audit entries record the same actions at the system level. Both models reject updates and deletes. The caveat is that this is application-level immutability, not cryptographic or database-level immutability.

## 7. Recommendations or Proposed Framework

### 7.1 A six-part framework for explainable monitoring

The prototype suggests a framework that a small bank or a student team could adopt without rebuilding everything. It has six parts, and each one addresses a weakness observed during the project.

```
  1. Records           2. Detection          3. Evidence
  KYC + device   --->   rules + model   --->  snapshot at
  + transactions        (versioned)           detection time
        |                     |                      |
        v                     v                      v
  6. Oversight          5. Decision           4. Explanation
  dashboard,       <---  assign, note,     <---  thresholds,
  audit, reports        status, decision       baseline, rows
```

**Figure 5.** The proposed framework. Detection is one step; evidence and decision are first-class parts of the record.

1. **Keep the records that a supervisor would ask for.** KYC status and verification date, account ownership, device identifiers and exact timestamps. A model cannot compensate for a missing KYC field.
2. **Run explicit rules and an anomaly model in parallel, and label the source.** Rules cover known typologies; the model covers unusual combinations. Neither should be presented as a substitute for the other.
3. **Freeze evidence at detection time.** Store the rule version, thresholds, supporting transaction IDs and the model baseline used. Recomputing an explanation later makes old alerts unstable.
4. **Explain in the officer's language.** State what crossed which threshold, show the rows, and compare model features with a baseline. Avoid words such as "fraud" and "probability" unless they are true.
5. **Treat the decision as data.** Require a note for actions and a decision to close. Record assignment and status changes with user and timestamp. Make closed cases final.
6. **Make the workload and the trail visible.** A dashboard for volume and ageing, reports for outcomes, and an append-only audit log for accountability.

### 7.2 Operating recommendations

**Tune thresholds with a cost matrix, not with F1 alone.** The 1% false-positive target is defensible, but it is not the only option. A bank should estimate the cost of reviewing a false positive and the cost of a missed case, then choose an operating point. The project exposes the threshold in configuration so this can be done without code changes.

**Separate alert-level and transaction-level metrics.** Section 6.2 showed that transaction-level recall depends on episode size. A rule can catch every case and still show low transaction recall. Reports should state which unit is being counted.

**Review alert volume per rule.** If one rule produces most of the queue and few confirmed cases, its threshold is probably wrong. The reports page already breaks alerts down by rule; the next step is to add a disposition rate per rule.

**Add a service-level target.** The prototype has no ageing metric. A production version should track time from alert creation to first review and to closure, and should escalate cases that breach the target.

**Govern the risk score and device data.** `account_risk_score` is synthetic here. In production, its inputs, ownership and review cycle need documentation. Device identifiers should be used for investigation, not for automated adverse action.

### 7.3 If this were taken further

A realistic next phase would add four things in order: a graph layer for shared device and fund chains, SHAP values for model alerts, a PostgreSQL deployment with role-based database access, and validation on a public AML dataset with a schema adapter. The order matters. The graph layer addresses the largest detection gap; SHAP improves attribution but not detection; the database and dataset work make the results credible outside the classroom.

## 8. Conclusion, Limitations and Future Scope

### 8.1 Conclusion

PayGuard set out to test a narrow idea: that a compliance alert is more useful when it carries its evidence and its decision history than when it carries a score alone. The prototype implements that idea end to end. Four rules and an Isolation Forest model monitor 10,000 synthetic transactions. Every alert links to supporting rows, thresholds and a rule or model version. An officer can assign, annotate, escalate and close a case, and the system keeps an append-only record of those actions.

The evaluation is modest and specific. On the test partition, the model reached precision 0.9417 and recall 0.3129 at a threshold chosen for a 1% false-positive rate. The rules reached precision 1.0000 and recall 0.9290 on the same rows, a result that is partly a property of the synthetic scenarios. The union reached precision 0.9801, recall 0.9548 and F1 0.9673. The more interesting finding is qualitative: the rules and the model fail in different places, and the interface makes both kinds of failure visible.

The project also produced a usable teaching artefact. It runs on a laptop, it can be rebuilt from a seed, it has 76 automated tests, and every number in this report can be traced to a file in the repository.

### 8.2 Limitations

1. **Synthetic data.** The behaviour is simplified and the results do not transfer to a real bank. There are no balances, merchant categories, salary cycles or seasonality.
2. **Circular evaluation.** The scenario episodes and the rules were designed by the same team. Rule precision of 1.0 is a design check, not a field result.
3. **Modest model recall.** The conservative threshold misses about two-thirds of scenario transactions. A lower threshold would raise recall and alert volume; the trade-off was not optimised.
4. **No relational modelling.** The model cannot see shared devices or fund chains. R3 and R4 compensate with rules, but neither proves fund provenance.
5. **Descriptive explanations only.** The feature comparison says what is unusual, not why the model scored it that way. No SHAP or counterfactual method is implemented.
6. **Application-level immutability.** Audit rows cannot be changed through the app, but a database administrator could still alter them. There is no cryptographic chaining or write-once storage.
7. **Prototype security.** Django authentication, CSRF protection and role checks are in place, but there is no MFA, rate limiting, encryption at rest or SIEM integration.
8. **Operational scale.** SQLite and a single process are adequate for a demo, not for concurrent production use. PostgreSQL support is configuration-only and was not exercised.
9. **No user study.** We did not test whether a real compliance officer finds the alert page faster or clearer. The claims about explainability are design arguments, not measured outcomes.
10. **External dependency.** The interface loads Bootstrap and Chart.js from a CDN, so it needs internet access for styling and charts.

### 8.3 Future scope

- Add graph features (device communities, fund-flow paths) and evaluate them on the same labels.
- Replace the baseline comparison with SHAP values and compare officer decisions with and without attribution.
- Extend the rule engine with typology templates that can be composed, rather than four fixed functions.
- Add active learning: use the officer's decisions as labels for a supervised re-ranker, while keeping the unsupervised model as a safety net.
- Run a small usability study with students or practitioners and measure time-to-decision and explanation comprehension.
- Validate the pipeline on IBM AML-Data or PaySim through a schema adapter, reporting the differences rather than pooling the results.
- Replace SQLite with PostgreSQL, add background jobs for monitoring, and add authentication hardening before any shared deployment.

## 9. Team Contribution Statement

> Replace the names, roll numbers and percentages with the actual team details before submission. The descriptions below reflect the work as it was divided during this build; adjust them if your division was different.

| Member | Main responsibilities | Contribution |
|---|---|---|
| [Team member 1] | Project design, Django models and views, rule engine, role permissions, integration | 30% |
| [Team member 2] | Synthetic dataset generator, data dictionary, CSV import and validation | 25% |
| [Team member 3] | ML pipeline (features, training, evaluation, artifact), reproducibility checks | 25% |
| [Team member 4] | Templates and styling, dashboard/reports, testing, documentation and demo script | 20% |

All members reviewed the final report and the running system. The group met [weekly / twice a week] to review progress, resolve design disagreements and rehearse the demonstration. Decisions about the rule thresholds, the model threshold and the scope of the interface were taken together.

## 10. References and Appendices

### 10.1 References

[1] Reserve Bank of India, "Action against Paytm Payments Bank Ltd under Section 35A of the Banking Regulation Act, 1949," press release, 31 January 2024. https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=57224

[2] Reserve Bank of India, "Business restrictions imposed on Paytm Payments Bank Limited — FAQs," 16 February 2024. https://www.rbi.org.in/commonman/english/Scripts/FAQs.aspx?Id=3573

[3] Reserve Bank of India, "Master Direction — Know Your Customer (KYC) Direction, 2016," DBR.AML.BC.No.81/14.01.001/2015-16, 25 February 2016 (as updated). https://www.rbi.org.in

[4] Government of India, "Prevention of Money Laundering Act, 2002," Act No. 15 of 2003. https://www.indiacode.nic.in

[5] Financial Action Task Force, "International Standards on Combating Money Laundering and the Financing of Terrorism and Proliferation — The FATF Recommendations," 2012 (as updated). https://www.fatf-gafi.org

[6] F. T. Liu, K. M. Ting and Z.-H. Zhou, "Isolation Forest," in *Proceedings of the Eighth IEEE International Conference on Data Mining (ICDM)*, 2008, pp. 413–422. doi:10.1109/ICDM.2008.17

[7] F. T. Liu, K. M. Ting and Z.-H. Zhou, "Isolation-Based Anomaly Detection," *ACM Transactions on Knowledge Discovery from Data*, vol. 6, no. 1, pp. 1–39, 2012.

[8] V. Chandola, A. Banerjee and V. Kumar, "Anomaly Detection: A Survey," *ACM Computing Surveys*, vol. 41, no. 3, pp. 1–58, 2009.

[9] S. M. Lundberg and S.-I. Lee, "A Unified Approach to Interpreting Model Predictions," in *Advances in Neural Information Processing Systems 30 (NeurIPS)*, 2017, pp. 4765–4774.

[10] M. T. Ribeiro, S. Singh and C. Guestrin, "Why Should I Trust You? Explaining the Predictions of Any Classifier," in *Proceedings of the 22nd ACM SIGKDD International Conference on Knowledge Discovery and Data Mining*, 2016, pp. 1135–1144.

[11] E. A. Lopez-Rojas, A. Elmir and S. Axelsson, "PaySim: A financial mobile money simulator for fraud detection," in *Proceedings of the 28th European Modeling and Simulation Symposium (EMSS)*, 2016.

[12] E. Altman, J. Blanuša, L. von Niederhäusern, B. Egressy, A. Anghel and K. Atasu, "Realistic Synthetic Financial Transactions for Anti-Money Laundering Models," in *Advances in Neural Information Processing Systems: Datasets and Benchmarks Track*, 2023.

[13] IBM Research, "AMLSim: A simulator for anti-money laundering," GitHub repository. https://github.com/IBM/AMLSim

[14] D. Sculley, G. Holt, D. Golovin, E. Davydov, T. Phillips, D. Ebner, V. Chaudhary, M. Young, J.-F. Crespo and D. Dennison, "Hidden Technical Debt in Machine Learning Systems," in *Advances in Neural Information Processing Systems 28 (NeurIPS)*, 2015, pp. 2503–2511.

[15] Django Software Foundation, "Django 5.2 documentation." https://docs.djangoproject.com/en/5.2/

[16] scikit-learn developers, "scikit-learn 1.9 documentation — IsolationForest." https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html

[17] Reserve Bank of India, "RBI imposes business restrictions on Paytm Payments Bank Ltd," press release, 11 March 2022. https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=53405

### 10.2 Appendix A — Setup and run commands

```bash
cd payguard
python -m venv .venv                 # Windows: .\\.venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env                 # set DJANGO_SECRET_KEY and PAYGUARD_DEMO_PASSWORD
python manage.py migrate
python manage.py generate_demo_data  # seed 42, 200 customers, 10,000 transactions
python manage.py train_anomaly_model
python manage.py run_monitoring
python manage.py test core.tests     # 76 tests
python manage.py runserver 127.0.0.1:8000
```

The implementation follows the documented behaviour of Django [15] and scikit-learn [16]. Demo accounts: `admin`, `officer`, `auditor`. If the password is changed in `.env`, run `python manage.py reset_demo_password`.

### 10.3 Appendix B — Model metadata (summary)

| Field | Value |
|---|---|
| Model version | `iforest-1.0-191-9134e303` |
| Algorithm | `sklearn.ensemble.IsolationForest` |
| Estimators / random seed | 200 / 42 |
| Features | transaction_amount, transactions_count_rolling_1h, account_risk_score, seconds_since_previous_transaction |
| Dataset fingerprint | `9134e303d875a7641e9721d131005f981f0eb5df2089fcbdc941b30760136150` |
| Training rows / baseline rows | 6,696 / 5,099 |
| Validation / test rows | 1,436 / 1,431 |
| Threshold | 0.65875414 (99th percentile of validation normal scores) |
| Test TN / FP / FN / TP | 1,115 / 6 / 213 / 97 |
| Artifact | `ml/artifacts/isolation_forest.joblib` |
| Metadata | `ml/artifacts/model_metadata.json` |

### 10.4 Appendix C — Rule boundary checklist

| Rule | Case | Expected |
|---|---|---|
| R2 | 10 outgoing in 5 minutes | No alert |
| R2 | 11 outgoing in 5 minutes | Alert |
| R2 | Transaction exactly 300 seconds before the last one | Included in the window |
| R3 | Incoming ₹19,999 | No alert |
| R3 | Incoming ₹20,000 | Alert |
| R3 | 79% moved out in 30 minutes | No alert |
| R3 | Exactly 80% moved out within 30 minutes | Alert |
| R3 | 80% moved out in 31 minutes | No alert |
| R4 | 3 distinct customers on one device in 24 hours | No alert |
| R4 | 4 distinct customers on one device in 24 hours | Alert |
| R4 | 4 customers spread over 27 hours | No alert |
| All | FAILED or REVERSED transaction | Never contributes |

### 10.5 Appendix D — Screenshot checklist

Insert screenshots at the following points before submission. They are not included here because the report should show the system as submitted.

1. Dashboard with KPI cards and the three charts (after Section 6.1).
2. An R3 alert investigation page, showing thresholds and supporting transactions (after Section 6.6).
3. The ML feature-comparison table on a model alert (after Section 6.6).
4. Monitoring rules page with the four configuration cards (after Section 4.4).
5. Audit history showing an assignment, a note and a closure (after Section 6.7).
6. Model page with the validation/test metric table (after Section 6.3).

### 10.6 Appendix E — Repository evidence map

| Claim in the report | File |
|---|---|
| Dataset counts and distributions | `data/synthetic/dataset_manifest.json` |
| Model metrics, threshold, confusion matrix | `reports/model_evaluation.json`, `ml/artifacts/model_metadata.json` |
| Rule definitions and boundaries | `core/services/rule_engine.py`, `core/tests/test_rule_engine.py` |
| Feature engineering | `ml/feature_engineering.py`, `core/tests/test_ml_pipeline.py` |
| Dataset decision and licences | `DATASET_DECISION.md` |
| Model methodology and limitations | `MODEL_METHODOLOGY.md` |
| Data dictionary | `DATA_DICTIONARY.md` |
| Setup and demo instructions | `README.md`, team runbook |
