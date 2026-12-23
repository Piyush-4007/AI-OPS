# Startup Guide

Runs everything on one computer. The version 1 EC2 instructions are in this file on the
`main` branch.

First start Docker Desktop. To get AI chat and alert emails, copy `.env.example` to `.env`
and fill it in.

## Kubernetes (full version)

Needs Docker, [kind](https://kind.sigs.k8s.io), kubectl and [Helm](https://helm.sh).

```powershell
powershell -ExecutionPolicy Bypass -File deploy/kind/up.ps1
```

This creates a local cluster, builds the images and installs the Helm chart. Run it again
after any change. The first run writes a random login password to `.env` as `ADMIN_PASSWORD`.

To let Argo CD deploy the pushed `v2` branch instead, add `-FromGit`. After a push, CI tests and
publishes the images and records their tags in `deploy/chart/values-release.yaml`; Argo CD picks
that up within about a minute. To roll back, revert that release commit and push.

| Service | Address |
|---|---|
| Dashboard | <http://localhost:8080> |
| Grafana (read-only) | <http://localhost:3000> |
| Prometheus | `kubectl -n aiops port-forward svc/prometheus 9090`, then <http://localhost:9090> |
| Alertmanager | `kubectl -n aiops port-forward svc/alertmanager 9093`, then <http://localhost:9093> |

Delete it with:

```powershell
kind delete cluster --name aiops
```

## Docker Compose (small version)

No Grafana and no alert emails. It uses the same port 8080, so do not run both at once.

```powershell
docker compose up --build -d --wait
```

```powershell
docker compose down
```

## Demo

1. Log in at the top of the dashboard with `ADMIN_PASSWORD` from `.env`.
2. On the Actions page, run one fault:

| Fault | Expected fix |
|---|---|
| Trigger CPU Spike | Restart |
| Trigger Memory Spike | Restart |
| Trigger App Errors | Restart |
| Trigger Traffic Surge | Add one replica |

3. Open Incidents. The alert takes 30 to 70 seconds, and the diagnosis about 20 more.
4. Read the cause and approve the fix. Recovery takes 40 seconds to 2.5 minutes, because error
   rates are averaged over two minutes.
5. Finish with **Stop All Stress** and **Reset Replicas**.

Fixes need Kubernetes. With Docker Compose, incidents and diagnoses work but nothing can be
approved. To demo without using Claude credit, set `diagnosis.mode` to `replay` in
`deploy/chart/values.yaml`.

## Frontend development

With Docker Compose running, this serves the frontend with live reload on
<http://localhost:5173>:

```powershell
cd aiops-dashboard
npm install
npm run dev
```

An old `VITE_API_URL` in `aiops-dashboard/.env` overrides the local backend. Remove it.

## Tests

```powershell
docker run --rm -u 0 -v "${PWD}/aiops-backend:/src:ro" -w /src aiops-backend:dev sh -c "pip install -q pytest && python -m pytest -q -p no:cacheprovider"
```

Use `aiops-testapp` in both places for the test app.

Alert rules:

```powershell
docker run --rm -v "${PWD}/deploy:/d:ro" -w /d/tests --entrypoint promtool prom/prometheus:v3.5.0 test rules rules_test.yaml
```

## Troubleshooting

- **"No data" badge:** Prometheus or the test app is still starting or has stopped. Check
  `kubectl -n aiops get pods` or `docker compose ps`.
- **"AI chat is not configured":** `ANTHROPIC_API_KEY` is missing from `.env`. Add it, start
  again, and in Kubernetes also run `kubectl -n aiops rollout restart deploy/backend`.
- **No alert email:** only critical alerts are emailed, whether or not a dashboard is open.
  All three `EMAIL_*` values must be set. After changing them, run
  `kubectl -n aiops rollout restart deploy/alertmanager`, then check
  `kubectl -n aiops logs deploy/alertmanager --all-containers`.
