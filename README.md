# AIOps — AI-Assisted DevOps Monitoring

A real-time monitoring dashboard with machine-learning anomaly detection, email alerting
and an AI chat assistant. It watches a containerized workload that can be stressed on
purpose, so the whole detection pipeline can be demonstrated on one laptop.

> **v2 is in progress.** Version 1 ran on an AWS EC2 server; the screenshots, diagram and
> report below are from it. Version 2 runs in containers and is moving to Kubernetes.

![Architecture](docs/architecture.png)

## Features

- **Incidents** — related alerts become one incident, Claude explains the likely cause from
  metrics, logs, processes and Kubernetes events, and suggests a fix from a fixed list
- **Approved fixes** — nothing runs until the operator approves it; then the app is restarted
  or scaled, recovery is checked, and every step lands in an audit log
- **Alerting** — Prometheus rules and Alertmanager email, even with no dashboard open
- **Anomaly detection** — Isolation Forest trained on recorded metrics
- **AI chat** — questions about the live system, via the Claude API
- **Fault injection** — runaway CPU, memory leak, exhausted connection pool, traffic surge
- **GitOps** — CI tests, scans and publishes the images; Argo CD deploys them from Git
- **Historical charts** — time-series views per metric

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, Vite 8, Tailwind CSS, Recharts |
| Backend | Python 3.12, Flask 3, gunicorn |
| ML | scikit-learn (Isolation Forest) |
| Metrics | Prometheus, Node Exporter, container cgroup metrics |
| Infra | Kubernetes (kind), Helm, Argo CD, GitHub Actions, Docker Compose |
| Alerting | Prometheus rules, Alertmanager, Gmail SMTP |
| Dashboards | Grafana, stored as code |

## Screenshots

### Live overview

Health score, key metrics and infrastructure stats, polled from the EC2 host.

![Overview](screenshots/01-overview.png)

![Time series](screenshots/02-time-series.png)

### Detection pipeline, end to end

A stress test is triggered from the dashboard, and the system detects and reports it
without any manual intervention.

**1. Trigger a fault.** Remote actions run real workloads on the monitored host.

![Actions](screenshots/08-actions.png)

**2. The load is real.** `stress --cpu 4` workers appear in the live process table.

![Processes](screenshots/05-processes.png)

**3. Metrics respond.** CPU climbs to 100% in the time-series view.

![CPU](screenshots/03-cpu.png)

**4. The model flags it.** Isolation Forest scores the sample as anomalous and returns a
recommendation alongside the input features.

![Anomaly detection](screenshots/06-anomaly-detection.png)

**5. An alert is emailed.** Threshold breaches dispatch an HTML alert via Gmail SMTP,
with a five-minute per-metric cooldown.

![Email alert](screenshots/09-email-alert.png)

### Other views

![Disk](screenshots/04-disk.png)

![AI chat](screenshots/07-ai-chat.png)

## Architecture

The test app exports its own container CPU and memory usage, and Node Exporter exports host
metrics. Prometheus collects both. The Flask backend queries Prometheus with PromQL, serves a
REST API and scores each sample with an Isolation Forest model. nginx serves the React
frontend and forwards `/api` to the backend.

## Run it

You need Docker. From this folder:

```bash
docker compose up --build
```

Open http://localhost:8080. To run it on a local Kubernetes cluster with Grafana and alert
emails, use `deploy/kind/up.ps1` instead. AI chat and alert emails are optional: copy `.env.example` to
`.env` and fill it in first. See [docs/STARTUP.md](docs/STARTUP.md) for details, tests and
troubleshooting.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/health` | Service health check |
| `GET /api/metrics/live` | Current metric snapshot |
| `GET /api/metrics/history` | Time-series history |
| `GET /api/metrics/extended` | Extended metric set |
| `GET /api/processes` | Processes in the monitored container |
| `GET /api/app-metrics` | Request and error counts of the test app |
| `GET /api/alerts` | Active alerts |
| `GET /api/anomaly` | Anomaly score from the ML model |
| `GET /api/incidents`, `GET /api/audit` | Incidents with diagnoses, and the audit log |
| `POST /api/login`, `POST /api/logout` | Operator session |
| `POST /api/incidents/<id>/approve` or `/reject` | Decide on a suggested fix (login) |
| `POST /api/chat` | Ask the AI assistant (login) |
| `POST /api/action/<name>` | Fault injection and recovery (login) |

If Prometheus is down, metric endpoints return `503` instead of zeros.

## Anomaly model results

An Isolation Forest was trained on 70 minutes of recorded normal behaviour, tuned on a separate
recording, and scored once on two untouched recordings with 16 injected faults (CPU, memory,
errors and slow responses, some deliberately mild):

| | Anomaly model | Alert rules |
|---|---|---|
| Faults noticed | 14 of 16 | 8 of 16 |
| Precision (per 5s sample) | 82% | 100% |
| Recall (per 5s sample) | 74% | 19% |
| Normal samples wrongly flagged | 16% | 0% |

The model notices milder faults and reacts sooner, but it is too noisy to act on: with that many
false flags, some of the 14 may be luck. So it is shown as an early hint, and only the alert rules
open incidents. All recordings come from one laptop. Data, script and full report are in `ml/`;
`sh ml/train.sh` reproduces them.

## Security

- **Login:** anything that changes the system or costs money needs the operator password.
  Without a configured password, those endpoints stay blocked. Viewing needs no login.
- **Limited fixes:** Claude can only pick from a fixed list. The backend's Kubernetes account
  can only touch the test app, and an admission policy limits that to a restart or one to three
  replicas, so even a compromised backend cannot run its own image.
- **Untrusted logs:** log text is treated as data in the prompt, and secrets and email addresses
  are removed before anything is sent to Claude.
- **Cost limits:** one diagnosis per incident, 20 a day, and 50 chat messages a day. Without
  credit or a key, incidents show a clearly labelled saved example instead.
- **Containers:** non-root, read-only, no Linux capabilities. CI blocks images with fixable high
  or critical vulnerabilities.
- **Secrets:** kept in `.env`, which Git ignores, and copied straight into a Kubernetes Secret.

There is no HTTPS, so every port is published on `127.0.0.1` only. Do not expose them.

## Repository layout

```
aiops-backend/     Flask API: metrics, incidents, diagnosis, fixes, login
aiops-dashboard/   React + Vite frontend, served by nginx
aiops-testapp/     The monitored workload
deploy/            Helm chart, kind cluster, Argo CD, alert rules and their tests
ml/                Recorded metrics, training and evaluation of the anomaly model
docs/              Startup guide, architecture diagram, project report
screenshots/       Dashboard screenshots (version 1)
```
