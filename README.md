# AIOps: AI-assisted incident response on Kubernetes

Something breaks. AIOps detects it, Claude explains the likely cause and suggests a fix, a
person approves it, and the app recovers.

![An incident waiting for approval, with the diagnosis, evidence and suggested fix](screenshots/incident-approval.png)

## Results

On 23 December 2026 it ran on AWS EKS, deployed from this repository by Argo CD. I injected four
faults on purpose. Claude Haiku 5.5 diagnosed each one correctly, the fix was approved, and the app recovered:

| Fault | Approved fix | Alert to recovery |
|---|---|---|
| Traffic surge | Add one replica | 3 min 46 s |
| Runaway CPU | Restart | 2 min 11 s |
| Memory leak | Restart | 2 min 6 s |
| Exhausted connection pool | Restart | 4 min 1 s |

Each time includes a 90-second check that the alerts stay quiet. Approvals were given through the
operator login, mostly by the demo script within seconds, so a person reading first would take
longer. This is one demo run on a small test app, not production data.

Getting there took some fixing. In earlier attempts Claude twice suggested restarting an app that was
only overloaded, because the metrics counted finished requests and not arriving ones. After I added
arrivals, 12 repeat diagnoses of a surge gave 11 scale-ups, one "no action" and no restarts.

The AWS environment was deleted after the demo. You can run everything on a laptop: see
[Run it](#run-it).

## How it works

```mermaid
flowchart LR
    subgraph ship["Delivery"]
        git["GitHub"] --> ci["GitHub Actions<br/>test, scan, build"]
        ci --> reg["Container registry"]
        git --> argo["Argo CD"]
    end
    subgraph k8s["Kubernetes: kind or AWS EKS"]
        app["Test app"] --> prom["Prometheus"]
        prom --> graf["Grafana"]
        prom --> am["Alertmanager"]
        prom --> be["Flask backend<br/>incidents, audit log"]
        be --> ui["React dashboard"]
    end
    argo -->|deploys| k8s
    reg -->|images| k8s
    am -->|critical alerts| mail["Email"]
    be <-->|evidence, diagnosis| claude["Claude API"]
    ui <-->|approve or reject| person["Operator"]
    be -->|approved fix only| app
```

1. **Detect:** Prometheus rules fire on CPU, memory, errors, slow responses or an app that is down.
   Related alerts become one incident.
2. **Diagnose:** the backend sends Claude recent metrics, logs, processes and Kubernetes events. Claude
   returns a likely cause, its evidence and one fix from a fixed list.
3. **Approve:** nothing runs until a logged-in operator approves it.
4. **Fix and check:** the app is restarted or scaled. The incident closes only after the alerts have
   been quiet for 90 seconds, and every step is written to an audit log.

![The same incident after the fix](screenshots/incident-recovered.png)

![Grafana during the AWS demo](screenshots/grafana.jpg)

The two incident images are the real dashboard showing data saved from the AWS run. The Grafana image was
captured live.

## Also included

- **GitOps:** a push is tested, scanned, published and deployed without manual steps. Rolling back
  is a `git revert`.
- **Alert emails**, even when no dashboard is open
- **AI chat** about the live system
- **Anomaly detection** with an Isolation Forest, shown as an early hint
- **Fault injection:** runaway CPU, memory leak, exhausted connection pool and traffic surge

## Stack

| Layer | Technology |
|---|---|
| Platform | Kubernetes (kind, AWS EKS), Helm, Terraform |
| Delivery | GitHub Actions, GitHub Container Registry, Trivy, Argo CD |
| Monitoring | Prometheus, Alertmanager, Grafana, Node Exporter |
| Backend | Python 3.12, Flask 3, gunicorn |
| Frontend | React 19, Vite 8, Tailwind CSS, Recharts |
| AI and ML | Claude Haiku 5.5, scikit-learn |

## Run it

You need Docker. From this folder:

```bash
docker compose up --build
```

Open http://localhost:8080. Docker Compose shows incidents and diagnoses, but approved fixes need
Kubernetes. For the full version with fixes, Grafana and alert emails, use `deploy/kind/up.ps1` instead.
Diagnosis, AI chat and alert emails need your own keys: copy `.env.example` to `.env` and fill it in
first. See [docs/STARTUP.md](docs/STARTUP.md) for details, tests and troubleshooting.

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
deploy/            Helm chart, kind cluster, AWS setup, Argo CD, alert rules and their tests
ml/                Recorded metrics, training and evaluation of the anomaly model
docs/              Startup guide, version 1 report and diagram
screenshots/       Version 2 images, and version 1 in v1/
```

## Version 1

Version 1 (July 2026) ran on a single EC2 server. It could show metrics and send alert emails, but it
could not explain a problem or fix it. See its [code](https://github.com/Piyush-4007/AI-OPS/tree/ca76b9d),
[report](docs/AIOps_Project_Report.pdf), [diagram](docs/architecture-v1.png) and
[screenshots](screenshots/v1).
