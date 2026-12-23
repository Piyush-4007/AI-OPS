# AIOps — AI-Assisted DevOps Monitoring

A real-time monitoring dashboard with machine-learning anomaly detection, email alerting
and an AI chat assistant. It watches a containerized workload that can be stressed on
purpose, so the whole detection pipeline can be demonstrated on one laptop.

> **v2 is in progress.** Version 1 ran on an AWS EC2 server; the screenshots, diagram and
> report below are from it. Version 2 runs in containers and is moving to Kubernetes.

![Architecture](docs/architecture.png)

## Features

- **Live metrics** — CPU, memory, disk, network and load, read from Prometheus
- **ML anomaly detection** — Isolation Forest trained on 10K normal + 200 anomalous samples
- **Alerting** — Prometheus rules and Alertmanager email, even with no dashboard open
- **AI chat assistant** — natural-language queries about system state, via the Claude API (key stays on the server, daily limit)
- **Stress-test controls** — actions that induce CPU load, memory spikes, errors and
  slow responses, so the detection pipeline can be demonstrated end to end
- **Historical charts** — time-series views per metric

## Stack

| Layer | Technology |
|---|---|
| Frontend | React 19, Vite 8, Tailwind CSS, Recharts |
| Backend | Python 3.12, Flask 3, gunicorn |
| ML | scikit-learn (Isolation Forest), pandas, numpy, joblib |
| Metrics | Prometheus, Node Exporter, container cgroup metrics |
| Infra | Kubernetes (kind), Helm, Docker Compose |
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
| `POST /api/chat` | Ask the AI assistant |
| `POST /api/action/<name>` | Stress-test and recovery actions |

If Prometheus is down, metric endpoints return `503` instead of zeros.

## Security note

The action endpoints have **no login yet**, so every port is published on `127.0.0.1` only. Do not expose them to a network.

The Claude API key is read only by the backend and never reaches the browser or an image.
All containers run as non-root users without Linux capabilities. Secrets live in `.env`,
which Git ignores.

## Repository layout

```
aiops-backend/     Flask API, ML model, training and evaluation scripts
aiops-dashboard/   React + Vite frontend, served by nginx
aiops-testapp/     The monitored workload
deploy/            Helm chart, kind cluster, alert rules and their tests
docs/              Startup guide, architecture diagram, project report
screenshots/       Dashboard screenshots (version 1)
```
