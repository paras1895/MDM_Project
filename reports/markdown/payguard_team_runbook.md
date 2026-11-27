# PayGuard — Team Runbook and Demo Script

This is the working document for our team. It explains what the system does, how to start it, what every page and button is for, and exactly what to click when the professor asks for a demo. It is written as plain instructions, not as a submission document.

---

## 0. The 30-second explanation (memorise this)

"PayGuard is a banking compliance prototype. It watches synthetic customer transactions, applies four written monitoring rules and an Isolation Forest anomaly model, and raises alerts that show the exact evidence: which customer, which transactions, which threshold was crossed, and what the KYC status was. A compliance officer can then assign the case, record notes, change its status and close it with a decision. Every action goes into an audit trail."

If they want the motivation, add: "It is inspired by the Paytm Payments Bank action in January 2024, where the RBI pointed to persistent non-compliance and supervisory concerns. PayGuard is not about that company's data. It is a small working model of the monitoring and evidence layer a payments bank needs."

**Never say** "the system detects fraud" or "the AI predicts fraud". Say "it raises an alert for review". The model does not produce a probability, and the README says so.

---

## 1. What is already set up on this machine

Do not rebuild anything unless something is actually broken. The current state:

| Item | Current value |
|---|---|
| Project folder | `C:\Users\paras\Desktop\MDM Project\payguard` |
| Python environment | `payguard\.venv` (already installed) |
| Database | `payguard\db.sqlite3` (already migrated and populated) |
| Customers | 200 |
| Bank accounts | 224 |
| Transactions | 10,000 (9,563 SUCCESS, 327 FAILED, 110 REVERSED) |
| Synthetic scenario episodes | 450 (2,273 transactions inside episodes; 7,727 normal) |
| Monitoring alerts | 1,307 total: 100 each from R1, R2, R3, R4 and 907 from the model |
| Alert severity split | 169 HIGH, 1,138 MEDIUM |
| Alert status | All 1,307 are currently NEW (nothing investigated yet) |
| Investigations recorded | 0 |
| Audit entries | 15 (data generation, imports, model training, monitoring runs, password reset) |
| Trained model | `iforest-1.0-191-9134e303`, threshold `0.65875414`, 5,099 baseline training rows |
| Test metrics | Precision 0.9417, recall 0.3129, F1 0.4697, FPR 0.0054 |
| Automated tests | 76, all passing |

The dashboard numbers will move only when we investigate alerts. The alert count will not grow if "Run monitoring" is pressed again, because alerts have deterministic dedupe keys and model alerts are unique per transaction.

---

## 2. Ten-minute pre-demo checklist

Do this before the professor sits down, not during the demo.

1. Open PowerShell.
2. Go to the project: `cd "C:\Users\paras\Desktop\MDM Project\payguard"`
3. Check the virtual environment exists: `.\\.venv\\Scripts\\python.exe --version` — it should print a Python 3.x version.
4. Check the database is populated: `.\\.venv\\Scripts\\python.exe manage.py shell -c "from core.models import *; print(Transaction.objects.count(), Alert.objects.count())"` — expected `10000 1307`.
5. Check the server is already running: open <http://127.0.0.1:8000/login/> in the browser. If the page loads, skip to step 7.
6. If it does not load, start it in a PowerShell window and leave that window open: `.\\.venv\\Scripts\\python.exe manage.py runserver 127.0.0.1:8000`. Leave this window visible; if it crashes, you will see why.
7. Check internet access. Bootstrap, Bootstrap Icons and Chart.js come from a CDN. Without internet the layout and charts look broken even though the app is fine. If the room has no internet, use a phone hotspot before the demo.
8. Check the login works: username `admin`, password `PayGuard@2026`. If it fails, run `.\\.venv\\Scripts\\python.exe manage.py reset_demo_password` and try again.
9. Prepare two browser tabs: one normal window for the admin demo, one incognito window for the officer/auditor role switch. Log in as `admin` in the normal window and as `officer` in incognito before you start, so no time is lost typing passwords.
10. Keep this runbook open on your phone or a second screen. Do not read from the laptop the professor is looking at.

If the demo is assessed on a fresh machine, read section 10 (rebuild from scratch). On a fresh machine the dataset, model and alerts do not exist until those commands are run.

---

## 3. Starting and stopping the application

**Start (normal way):**

```
cd "C:\Users\paras\Desktop\MDM Project\payguard"
.\\.venv\\Scripts\\python.exe manage.py runserver 127.0.0.1:8000
```

What success looks like: the terminal prints `Starting development server at http://127.0.0.1:8000/`, then `Quit the server with CTRL-BREAK`. The browser page loads. The terminal is also where every request is logged; if a button does nothing, look there first.

**Stop:** click the terminal and press `Ctrl+C`.

**If port 8000 is already in use:** either it is already running (just use it), or another process holds the port. Check with `netstat -ano | findstr :8000`, find the PID at the end of the line, and either stop that process or run on another port: `manage.py runserver 127.0.0.1:8001`. If you change the port, use the new URL everywhere.

**Do not** run `manage.py runserver` with `--noreload` unless you have a reason; the reloader is convenient. On Windows the terminal may show a timezone warning (`Daylight saving time...`). It is harmless for this demo.

---

## 4. Login and the three roles

Open <http://127.0.0.1:8000/>; it redirects to `/login/`.

| Username | Password | Role | What they can do |
|---|---|---|---|
| `admin` | `PayGuard@2026` | Administrator | Everything: customers, rules, imports, training, monitoring, investigations, audit |
| `officer` | `PayGuard@2026` | Compliance officer | View everything, investigate and close alerts; cannot change rules, import or train |
| `auditor` | `PayGuard@2026` | Auditor | Read-only: alerts, investigations, reports, audit history; cannot take actions |

The role is shown in the top-right user chip. The sidebar changes with the role: only admins see **Data import**; officers do not see **Audit history**; auditors see it but every investigation form is replaced by a read-only note.

Buttons are hidden by role, but the server also enforces the role. If the professor asks "what if I type the URL directly?", the honest answer is: the view decorators reject it, and there is a test for that.

---

## 5. Screen-by-screen guide

Use this section to learn the system. Section 6 is the actual click script.

### 5.1 Login page

- Two fields: **Username** and **Password**, plus the **Sign in** button.
- The demo credentials are printed on the page as a hint card.
- A wrong password redisplays the form with "Please enter a correct username and password."
- There is no self-registration. Users are created by `generate_demo_data` or the Django admin. This is deliberate: a compliance system should not let anyone create an account.

### 5.2 Dashboard (`/`)

This is the first page after login. It answers "what is the current compliance workload?"

**Top-right:** **Run monitoring** (green, admin only). It re-runs R1–R4 and model scoring over stored transactions. Safe to press repeatedly: existing alerts are not duplicated. A green message appears at the top of the page. If nothing new is found, the alert total stays the same. This is a good live demo of idempotency.

**First row of cards:**

- **Customers** — 200. "KYC profiles under monitoring."
- **Bank accounts** — 224. Some customers have more than one account.
- **Transactions** — 10,000, with the note "907 flagged by the model" (transactions the model marked anomalous, not alerts).
- **Total alerts** — 1,307, with "907 from Isolation Forest". This is the accent card.

**Second row:**

- **Pending investigations** — 1,307 (everything not closed).
- **Closed investigations** — 0 until we close one in the demo.
- **High priority alerts** — 169 open high-severity alerts.
- **Escalated** — 0.

**Charts:**

1. **Alerts and transaction activity** — a dual-axis line chart for the last 14 days. Left axis = alerts, right axis = transactions. Both come from stored records, not from hard-coded numbers.
2. **Alerts by monitoring rule** — bar chart with R1, R2, R3, R4 and ML. We have 100 per rule and 907 ML.
3. **Investigation status** — doughnut chart. Right now it is entirely NEW, which is expected before any investigation.
4. **Recent activity** — the last audit events with user and timestamp, plus an **Audit history** button.
5. **Recent alerts** — a table of the newest alerts: title, source badge (R1/R2/R3/R4 or ML), customer, severity, status, assignee, created time. **View all alerts** opens the alerts page.

### 5.3 Customers (`/customers`)

Purpose: the KYC and risk view. This is where rule R1 becomes understandable.

- **Filters:** free-text search (ID, name, email), **KYC status** dropdown, **Risk band** dropdown (Low 0–39, Medium 40–69, High 70–100), **Filter** and **Reset**.
- **Add customer** (green, admin only) opens a form with customer ID, name, age, email, customer since, KYC status, KYC last verified date and risk score. On save it writes an audit entry. Use this only if asked; it changes the dataset.
- The table shows customer ID, name, KYC status badge, risk score, accounts, created date and a link to the profile. Pagination is at the bottom.
- **Customer detail** (`/customers/C001/`): profile card (KYC status, verification date, risk score, email, customer since), a KYC warning banner when the status is not VERIFIED, the customer's accounts, their alerts, and their most recent transactions. The **View transactions** button opens the transaction page pre-filtered to that customer.

What to point out: R1 does not need a model. It fires when a customer transacts while their KYC is PENDING, EXPIRED or REVIEW_REQUIRED. Filter KYC = REVIEW_REQUIRED to see 11 customers in that state.

### 5.4 Transactions (`/transactions`)

Purpose: the raw evidence layer.

- **Filters:** search (transaction/customer/device), customer ID, account ID, direction (DEBIT/CREDIT), status (SUCCESS/FAILED/REVERSED), **Anomaly** (All transactions / ML flagged only), min amount, max amount, from date, to date, **Filter** and **Reset**.
- The header shows how many rows match and their total value.
- Columns: transaction ID, customer, account, exact timestamp (date and time to the second), direction, type, amount in ₹, device ID, status, and an **ML** badge when the model flagged it.
- Pagination at the bottom; 25 rows per page.

What to point out: only SUCCESS transactions are monitored. FAILED and REVERSED rows exist in the data on purpose, so the rules can be shown to ignore them. The ML badge is per transaction; an alert is a separate record linked to one or more transactions.

### 5.5 Alerts (`/alerts`)

Purpose: the work queue.

- **Run monitoring** in the top bar (admin only), same action as on the dashboard.
- **Filters:** search (title, customer, device), alert type (R1, R2, R3, R4, ML), severity (HIGH/MEDIUM/LOW), status (NEW, UNDER_REVIEW, ESCALATED, CLOSED), customer ID, assignment (All / Assigned to me / Unassigned), date range, **Filter**, **Reset**.
- The table shows the alert title, type badge and rule name, customer link, severity badge, status badge, assignee (or "Unassigned") and creation time.
- Clicking a title opens the investigation page.

What to point out: the queue is deliberately filterable by rule and severity. An officer's first action in the morning is "Assigned to me" plus status NEW.

### 5.6 Alert investigation (`/alerts/<id>/`) — the most important page

This page is the whole argument of the project. Walk through it slowly.

**Header:** alert title, creation time, rule and rule version (or "Isolation Forest"), assignee, severity badge, status badge and source badge.

**Left column, top to bottom:**

1. **Why this alert was raised** — a plain-English explanation generated at detection time. Below it, a key–value list: detection source, triggered rule, rule version, customer link, account ID, device ID, recorded decision.
2. **Configured thresholds** — a table of the exact thresholds that were active when the alert fired. Example for R3: minimum incoming amount ₹20,000, movement percent 80, window 30 minutes. This is why an alert can be re-read months later and still make sense.
3. **Supporting transactions** — every transaction linked as evidence, with timestamp to the second, account, direction, type, amount, device and status. The **Primary** badge marks the transaction that triggered the alert.
4. **Evidence details** — the raw stored evidence dictionary (counts, sums, device customer count, score, threshold, etc.).
5. **Machine-learning feature comparison** — only on ML alerts: the four feature values, the training baseline median/p95/p99, and a sentence such as "above the 99th percentile of the training baseline". It also states that this is not causal.
6. **Transaction context** — the customer's other transactions within one hour either side of the primary transaction.
7. **Customers linked to device** — for device-related alerts: distinct customers on that device and how many transactions each made. The subtitle says a shared device is context, not proof.

**Right column:**

1. **Customer card** — KYC status, verification date, risk score and **Open customer profile**.
2. **Investigation form** — only for officers and admins, and only while the alert is not closed:
   - **Action**: Add investigation note / Assign case / Update status / record decision.
   - **Note / findings** (textarea).
   - **Assign to** (officers and admins).
   - **New status** (Under review, Escalated, Closed) with the allowed transitions printed underneath.
   - **Decision** (required to close).
   - **Record action** button.
   - Rules enforced by the form and the view: a note is required for "add note"; a status is required for "update status"; a decision is required to close; an officer can assign only to themselves, an admin to anyone; a closed alert cannot be reopened (you can still add a note).
   - Status flow: NEW → UNDER_REVIEW or ESCALATED; UNDER_REVIEW → ESCALATED or CLOSED; ESCALATED → UNDER_REVIEW or CLOSED; CLOSED is final.
3. **Case timeline** — every note, assignment and status change with user, timestamp and the status transition. This is append-only.
4. **Related alerts** — other alerts for the same customer, with status and date.

**Top bar:** **All alerts** returns to the queue.

### 5.7 Monitoring rules (`/monitoring-rules`)

Purpose: show that the thresholds are configuration, not magic numbers.

- Four cards, R1 to R4. Each shows code, name, version, last update, enabled/disabled badge and description.
- **Admins** get an editable form per rule:
  - R1: which KYC statuses trigger (multi-select), plus enabled switch and reason for change.
  - R2: "more than N outgoing transactions" and the rolling window in minutes.
  - R3: minimum incoming amount, percentage moved out, window in minutes.
  - R4: minimum distinct customers per device and window in hours.
  - **Save configuration** persists the change and writes an audit entry with the reason.
- **Officers and auditors** see the configuration as a read-only table and a note that only admins can change it.
- The bottom card explains the evaluation semantics: only SUCCESS, rolling windows from exact timestamps, R2 `> 10` by default (switchable to `>=` in stored config), R3 cumulative 80% in 30 minutes, R4 distinct customers, and dedupe keys.

What to point out: R2's written spec says "more than 10" while one slide says "at least 10". We implemented `> 10` and made the comparison configurable. There are tests for exactly 10 versus 11. This is the kind of detail a professor likes because it shows we did not hide an ambiguity.

### 5.8 Machine learning (`/ml`)

Purpose: prove the model is real, reproducible and honestly evaluated.

**Top bar (admin only):**

- **Train / retrain model** — runs the training pipeline, writes a new artifact and a ModelRun row.
- **Score transactions** — applies the current model to stored transactions.

**Cards:** model status (Ready/Not trained), model version `iforest-1.0-191-9134e303`, training samples 5,099 baseline normal rows, anomaly threshold 0.65875414 (99th percentile of validation normal scores).

**Evaluation metrics table:** validation and test precision, recall, F1, false-positive rate, average precision, and the confusion matrix (TN/FP/FN/TP). Test row: 0.9417 / 0.3129 / 0.4697 / 0.0054 / 0.7359, matrix 1115/6/213/97.

**Features and training baseline:** the four features, their meaning, and baseline median/p95/p99.

**Recent machine-learning alerts:** title, score, severity, status, created time.

**Right column:** model runs (version, timestamp, samples, threshold, Active badge), methodology notes, and a collapsible **Model metadata JSON** with a **Show stored metadata** summary.

What to point out: recall is low on purpose because the threshold targets a 1% false-positive rate on normal validation data. We report that instead of tuning on the test set. The model is not a fraud probability. And R1/R4 are not in the feature set, which is exactly why rules still matter.

### 5.9 Reports (`/reports`)

- **Alerts CSV**, **Summary CSV**, **Flagged transactions CSV** — three export buttons. They stream CSV generated from the live database.
- Cards: transactions monitored, total alerts, pending investigations, investigation events.
- Tables: alerts by rule, alerts by severity, case status, investigation outcomes, model performance (validation vs test), and alerts per day for the last 30 days.

What to point out: this is the management view. It is not a static mock-up; change an alert status and the counts change.

### 5.10 Audit history (`/audit-logs`)

- Read-only, filterable table of audit events: time, user, action, entity type and ID, details, IP address.
- Visible to admins and auditors; officers do not see the link.
- Entries cannot be edited or deleted: the model raises an error if you try. The Django admin registers them as read-only too.

What to point out: this is the difference between a dashboard and a compliance system. Every rule change, import, training run, investigation action and login-relevant action leaves a trail.

### 5.11 Data import (`/imports`, admin only)

- **Dataset type** dropdown (Customers / Accounts / Transactions), **CSV file** chooser (max 10 MB), **Validate and import**.
- **CSV templates** links download ready-made headers.
- After an import: rows, imported, rejected, duplicates, and a row-by-row error table.
- **Recent imports** table with status.
- Imports are transactional and idempotent: existing IDs are skipped. Upload order is customers → accounts → transactions.

What to point out: validation is not decoration. Wrong headers, bad dates, unknown accounts, duplicate IDs and invalid amounts are rejected with row numbers.

### 5.12 Django admin (`/admin/`, optional)

Only the admin account can open it. Audit logs and investigation events are read-only there. Use it only if the professor asks "where is the raw data?"; it is not part of the main demo.

---

## 6. The professor demo, step by step (about 20 minutes)

Rehearse this twice. The timings are a guide, not a rule.

### Minute 0–1: frame the problem

Keep the login page on screen.

Say: "The project is called PayGuard. It is a compliance and transaction monitoring prototype for a payments bank. The question we started with was: when a monitoring system raises an alert, can an officer actually see why, and can the bank prove later who did what? So the project is not just detection. It is detection plus evidence plus a decision trail."

Mention the inspiration: "The RBI's January 2024 action against Paytm Payments Bank cited persistent non-compliance and material supervisory concerns. We are not using their data. We built a small synthetic bank to model the monitoring layer such a bank needs."

### Minute 1–2: log in as admin

Type `admin` / `PayGuard@2026`. Point at the top-right role chip: "Administrator."

### Minute 2–5: dashboard

1. Point at the four top cards: 200 customers, 224 accounts, 10,000 transactions, 1,307 alerts.
2. Point at "907 from Isolation Forest" on the alert card: "Most alerts come from the model, not the rules. That is intentional; the model casts a wider net."
3. Point at the second row: 1,307 pending, 0 closed, 169 high priority.
4. Point at the two line series: "Alerts and transaction volume for the last 14 days, read from the database."
5. Point at the rule bar chart: "R1 to R4 have 100 each because the synthetic dataset injects 100 episodes per rule. ML has 907."
6. Say: "The status doughnut is all NEW because nobody has investigated yet. We will change that."
7. Press **Run monitoring** (green button). Wait for the page to reload. Say: "This re-runs all four rules and the model. The count should not change, because every alert has a deterministic dedupe key. Re-running is safe." Confirm the alert count is still 1,307.

If the count changes, do not panic. Explain: "It means a new transaction met a rule since the last run; the demo database is fixed, so this would only happen if we imported data." (It should not change.)

### Minute 5–7: customers and KYC

1. Click **Customers** in the sidebar.
2. Set **KYC status** = `Review required`, click **Filter**. Expect 11 customers.
3. Open the first row. Point at the warning banner, KYC status, verification date and risk score.
4. Say: "This is rule R1. A customer in review-required state can still transact in our data. The rule does not need a model; it needs the KYC record. That is why the ML page says R1 is not representable in the four numerical features."
5. Click **View transactions** to show the customer's rows, then go back (browser back), then **Customers** to reset.

Do not spend more than two minutes here.

### Minute 7–9: transactions

1. Click **Transactions**.
2. Set **Anomaly** = `ML flagged only`, click **Filter**. Expect 907 rows.
3. Point at the ML badge and the exact timestamps.
4. Say: "Only successful transactions are scored. Failed and reversed rows are in the table but excluded from monitoring. The badge is the model's per-transaction flag; the alert is a separate case record."
5. Click **Reset** to clear the filter.

### Minute 9–14: a rule alert, end to end

1. Click **Alerts**.
2. Set **Alert type** = `R4 — Shared device` (or the shared-device label shown), click **Filter**. Expect 100.
3. Open one alert. Read the title and the explanation aloud.
4. Scroll through, in this order:
   - **Why this alert was raised** — "It names the device and the number of distinct customers in the 24-hour window."
   - **Configured thresholds** — "Minimum 4 distinct customers, 24-hour rolling window, captured at detection time."
   - **Supporting transactions** — "These are the actual rows the rule used. Note the seconds in the timestamps and the Primary badge."
   - **Customers linked to device** — "Four or more customers on one device. This is context, not proof. A family phone or a merchant terminal looks the same."
5. In the **Investigation** card on the right:
   - Action = `Assign case`, Assign to = `officer`, click **Record action**. Point at the timeline: assignment recorded.
   - Action = `Add investigation note`, note = "Checked device against customer addresses; four customers share a merchant terminal. Requesting terminal agreement.", click **Record action**.
   - Action = `Update status / record decision`, New status = `Under review`, click **Record action**.
6. Say: "The status is now UNDER_REVIEW. The timeline shows who did what and when. The audit log records it separately."
7. Do not close this alert yet; we will close it as the officer.

If the form rejects an action, read the red message. The most likely cause is choosing "Update status" without a status, or "Assign" while logged in as an officer and picking another user.

### Minute 14–16: role switch and closing the case

1. Switch to the incognito window logged in as `officer`.
2. Go to **Alerts**, set **Assignment** = `Assigned to me`, click **Filter**. The case we assigned is there.
3. Open it. Point out that the officer cannot see **Data import** or **Audit history** in the sidebar, and cannot change rules.
4. Action = `Update status / record decision`, New status = `Closed`, Decision = "Shared-device pattern explained by a merchant terminal; no further action. Terminal agreement obtained.", click **Record action**.
5. Say: "Closing requires a decision. The alert is now closed and cannot be reopened; an officer can still add a note. This is deliberate: a compliance decision should not silently disappear."
6. Switch back to the admin window, refresh. The dashboard now shows 1,306 pending and 1 closed. Point at the changed numbers. "The dashboard is live."

### Minute 16–18: a machine-learning alert

1. As admin, go to **Alerts**, set **Alert type** = `ML`, **Severity** = `High`, click **Filter**.
2. Open one alert.
3. Point at the anomaly score in **Evidence details** and the threshold.
4. Scroll to **Machine-learning feature comparison**. Read one row: e.g. transaction amount, value, baseline median, p95, p99, and "above the 99th percentile".
5. Say: "This is why the alert is explainable. The officer sees which feature values are unusual compared with the training baseline. It is descriptive, not causal. We do not claim SHAP or causal attribution."
6. Mention the honest limitation: "The score is not a fraud probability. At a 1% false-positive target, the model's recall on the test period is 0.31. Rules catch the known patterns; the model catches unusual behaviour outside the rules. The combined detector reaches recall 0.9548 with 6 false positives on 1,431 test rows."

### Minute 18–20: reports, audit, model page

1. **Reports**: point at the counts, then click **Alerts CSV**. The file downloads. Open it briefly or just show the download. Say: "Generated from the live database."
2. **Audit history** (admin or auditor): show the newest entries — rule runs, the assignment, the note, the status change, the decision. Say: "Append-only. There is no edit or delete."
3. **Machine learning**: point at model version, threshold, the validation/test table and the model runs panel. "The model is saved with scikit-learn and metadata; `ml/evaluate_model.py` reloads it and reproduces the same test metrics."
4. Close with the limitation sentence: "It is a prototype on synthetic data. It shows the design, not a production fraud engine."

### Minute 20: stop talking

Ask: "Do you want me to show the rules configuration, the CSV import, or the test suite?" Have those ready as optional extras. Do not keep clicking without a reason.

---

## 7. The five-minute version

1. Login as admin (20 s).
2. Dashboard: 200 / 224 / 10,000 / 1,307, and "907 ML". Press **Run monitoring**; count unchanged (60 s).
3. Alerts → filter R3 → open one (60 s). Show explanation, thresholds, supporting transactions, evidence.
4. Investigate: assign to officer, add note, set **Under review** (60 s). Show timeline.
5. Reports → **Alerts CSV** download (20 s). Audit history → newest entries (40 s).
6. Close: "Synthetic data, explainable alerts, auditable decisions. Test metrics: precision 0.94, recall 0.31 at 1% FPR; rules plus model: 0.98 / 0.95." (20 s).

Skip customers, ML page and import unless asked.

---

## 8. Likely professor questions, with safe answers

**"Is this real data?"**
No. It is a synthetic dataset generated with Faker and a seeded Python generator: 200 customers, 224 accounts, 10,000 transactions, 450 injected episodes, seed 42. We deliberately did not use PaySim or the IBM datasets because they lack second-level timestamps, KYC status and device IDs. `DATASET_DECISION.md` documents that comparison, including licences.

**"Why Isolation Forest?"**
We have no trustworthy fraud label at scoring time. Isolation Forest is unsupervised and works on numerical features. It isolates unusual points with random splits; fewer splits means more unusual. It is not a classifier and the score is not a probability.

**"Why is recall only 0.31?"**
Because the threshold is the 99th percentile of normal validation scores, which targets a 1% false-positive rate. We did not tune on the test set. A lower threshold raises recall and false positives. The rule engine covers the known patterns, so the combined detector reaches 0.9548 recall.

**"Why not use a supervised model?"**
We would need reliable labels, and the labels we have are synthetic and scenario-based. Training on them would leak the scenarios and inflate the results. The model is fitted only on baseline normal training rows, and labels are used only for evaluation.

**"What is the difference between a rule alert and an ML alert?"**
A rule alert is deterministic: a named rule, a version, thresholds and evidence rows. An ML alert is statistical: anomaly score, threshold, four feature values compared with the training baseline. Both go through the same investigation workflow.

**"What happens if monitoring runs twice?"**
Nothing duplicates. Rule alerts have deterministic dedupe keys (`R1:<customer>:<txn>`, `R2:<customer>:<window>`, etc.); ML alerts are unique per transaction. We showed this live.

**"Can an officer change the rules?"**
No. Rule editing, imports and training are admin-only, enforced in the view, not only by hiding buttons.

**"Can audit records be edited?"**
No. `AuditLog` and `InvestigationEvent` override save/delete to raise an error, and the Django admin is read-only for them.

**"What about false positives from shared devices?"**
R4 is intentionally a review trigger. A family phone or merchant terminal can produce the pattern. The alert page says so and shows the customers on the device so the officer can judge.

**"Why 10 and not 11 for R2?"**
The written specification says "more than 10"; one slide says "at least 10". We implemented `> 10` and made the comparison configurable. Tests cover 10 (no alert) and 11 (alert).

**"How do you know the model is reproducible?"**
The model, imputer, feature list, threshold, baseline and version are saved in one Joblib artifact; training is seeded with 42; `ml/evaluate_model.py` reloads the artifact, recomputes test metrics and compares them with stored metadata. It matches.

**"What are the biggest weaknesses?"**
Synthetic data; rules designed around the same episodes used to evaluate them; the model is per-transaction and cannot see relationships; no SHAP; no real bank validation; SQLite; CDN dependency for styling.

**"What would you do next?"**
Graph features for mule networks, sequence models for velocity, SHAP for model attribution, a proper case-management SLA, PostgreSQL, and validation on a public AML dataset with a schema adapter.

---

## 9. If something breaks during the demo

**Login fails.**
Run `.\\.venv\\Scripts\\python.exe manage.py reset_demo_password`. It sets all three accounts to `PayGuard@2026` and writes an audit entry. Then log in again.

**Page loads but looks unstyled, charts missing.**
No internet. The CSS and Chart.js are CDN links. Connect a hotspot and refresh. The application logic is unaffected.

**"DisallowedHost" or a 400 error.**
Open `.env` and check `DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost`. Restart the server after changing it.

**Port already in use.**
Use the running instance, or start on 8001 and use `http://127.0.0.1:8001/`.

**Alert counts look wrong or the demo state is messy.**
Do not run `--reset` in front of the professor. Rebuild before the session: `generate_demo_data --reset`, then `train_anomaly_model`, then `run_monitoring`. It takes a couple of minutes. `--reset` keeps audit history.

**Server crashed.**
Read the terminal. The most common causes are a mistyped command or a missing `.env`. Restart with the command in section 3.

**A form says "Cannot move an alert from closed to under review."**
That is the workflow working. Closed is final. Add a note instead.

**A button is missing.**
Check the role. Officers do not see rule editing, import or audit; auditors do not see investigation actions.

---

## 10. Rebuild from scratch (only if needed)

Run from `payguard`, in this order. Each step must finish before the next.

```
.\\.venv\\Scripts\\python.exe manage.py migrate
.\\.venv\\Scripts\\python.exe manage.py generate_demo_data --reset
.\\.venv\\Scripts\\python.exe manage.py train_anomaly_model
.\\.venv\\Scripts\\python.exe manage.py run_monitoring
.\\.venv\\Scripts\\python.exe manage.py test core.tests
```

Expected end state: 10,000 transactions, 1,307 alerts (400 rule + 907 ML), 76 tests passing. `generate_demo_data --reset` also recreates the demo users; if the password is not `PayGuard@2026`, run `reset_demo_password`.

If you only need to re-apply the password: `reset_demo_password`.
If you only need to re-score: `run_monitoring` (idempotent).
If you change the model or features: `train_anomaly_model`, then `run_monitoring`.

---

## 11. Numbers to remember

| Number | Meaning |
|---|---|
| 200 / 224 / 10,000 | customers / accounts / transactions |
| 9,563 | successful transactions (the ones monitored) |
| 450 / 2,273 | scenario episodes / transactions inside them |
| 1,307 | total alerts: 400 rule + 907 ML |
| 100 each | R1, R2, R3, R4 alerts |
| 169 HIGH, 1,138 MEDIUM | severity split |
| 5,099 | baseline normal rows used to fit the model |
| 0.65875414 | anomaly threshold (99th percentile of validation normal scores) |
| 0.9417 / 0.3129 / 0.4697 | test precision / recall / F1 for the model |
| 1.0000 / 0.9290 / 0.9632 | same test period, rules combined |
| 0.9801 / 0.9548 / 0.9673 | model OR rules combined |
| 76 | automated tests |

---

## 12. Rehearsal checklist

- [ ] Server starts and login page loads.
- [ ] Admin, officer and auditor logins all work.
- [ ] Dashboard shows 1,307 alerts; **Run monitoring** does not change it.
- [ ] R4 filter shows 100 alerts; one alert opens with supporting transactions.
- [ ] Assign → note → under review works as admin.
- [ ] Officer sees the assigned case and can close it with a decision.
- [ ] Dashboard pending count drops by one after closing.
- [ ] ML filter shows alerts; feature comparison table is visible.
- [ ] Reports CSV downloads and opens.
- [ ] Audit history shows the assignment, note, status change and decision.
- [ ] The 30-second explanation and the recall limitation can be said without reading.
- [ ] Two people can run the demo: one drives, one talks. Decide who answers which questions.
