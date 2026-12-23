# Startup Guide

Runs everything on one computer with Docker. The version 1 EC2 instructions are in the Git
history of this file on the `main` branch.

## Start

1. Start Docker Desktop.
2. Optional: copy `.env.example` to `.env` and add the Claude key and Gmail settings.
3. From the project folder:

```powershell
docker compose up --build -d --wait
```

Open <http://localhost:8080>. The first build takes several minutes, and the first metrics
appear about 15 seconds after the start.

| Service | Address |
|---|---|
| Dashboard | <http://localhost:8080> |
| Backend API | <http://localhost:5000/api/health> |
| Prometheus | <http://localhost:9090> |

## Stop

```powershell
docker compose down
```

## Demo

Run **Full System Stress** on the Actions page, then watch CPU, Processes and Alerts. CPU
uses a one-minute average, so it takes about a minute to peak. Finish with **Stop All
Stress**. Stress also ends by itself after a few minutes.

## Frontend development

With the stack running, this serves the frontend with live reload on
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

## Troubleshooting

- **"No data" badge:** Prometheus or the test app is still starting or has stopped. Check
  `docker compose ps`.
- **"AI chat is not configured":** `ANTHROPIC_API_KEY` is missing from `.env`. Run
  `docker compose up -d` again after changing it.
- **No alert email:** emails are off unless all three `EMAIL_*` values are set. They are sent
  only for critical alerts, at most once per metric every five minutes, and only while a
  dashboard is open. Check `docker compose logs backend`.
