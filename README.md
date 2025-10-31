# Blue/Green Stage 2 — Logging & Alerting

This repository contains a small blue/green staging environment with Nginx as a proxy and a Python sidecar that watches Nginx logs and posts alerts to Slack on failover or elevated upstream 5xx rates.

Quick start

1. Copy .env.example to .env and fill `SLACK_WEBHOOK_URL` if you want real Slack alerts.

```bash
cp .env.example .env
# Edit .env and set SLACK_WEBHOOK_URL if desired
docker compose up -d
```

Generate a failover (example chaos endpoints provided by the app services):

1. Put one app into error mode (or stop the primary)
   - `curl -X POST http://localhost:8081/chaos/start?mode=error` (or 8082)
2. Stop the primary to force failover:
   - `docker compose stop app_blue`
3. The watcher should detect a failover and either post to Slack or write a dry-run alert to `nginx/logs/alert.log`.

Verify high error-rate alert

1. Put an upstream into error mode and flood requests via nginx:
   - `for i in $(seq 1 200); do curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8080/; done`
2. The watcher computes an error rate over a sliding window (default 200 requests) and posts an alert if it exceeds the threshold.

Where to look

- Nginx generated configuration: `nginx/nginx.conf.template`
- Nginx logs (shared volume): `./nginx/logs/access.log` and `./nginx/logs/error.log`
- Watcher: `watcher/watcher.py` and `watcher/requirements.txt`
- Alert log: `./nginx/logs/alert.log` (contains watcher alert events and failures when Slack is not configured)

Notes about Windows hosts

When running Docker on Windows, host bind mounts may not reflect writes from containers immediately. If `./nginx/logs/access.log` on the host appears empty, check logs from inside the container instead:

```bash
docker compose exec nginx sh -c "tail -f /var/log/nginx/access.log"
```

Runbook and operator guidance: see `runbook.md`.
--

# 🟦🟩 Blue-Green Deployment with Nginx Automatic Failover

This project showcases a **Blue-Green deployment model** using **Nginx load balancing and health-aware failover** to achieve zero downtime during service disruptions or version switches.

---

## 🌐 Project Summary

* Two identical Node.js application instances — **Blue (primary)** and **Green (standby)** — run as separate containers.
* **Nginx** acts as a smart traffic router, directing all incoming requests to the Blue instance by default.
* If Blue becomes unresponsive or returns errors (timeouts or 5xx codes), Nginx **instantly reroutes** the request to the Green service without users noticing any interruption.
* All client headers and responses are preserved during the switch, ensuring a consistent experience.
* Failover occurs **seamlessly within a single request cycle**.

---

## 🐳 How to Run

### 1️⃣ Start the Stack

Run all containers using Docker Compose:

```bash
docker compose up -d
```

### 2️⃣ Verify Containers

Check that all services are active:

```bash
docker ps
```

### 3️⃣ Test the Active Service

By default, Nginx sends traffic to **Blue**:

```bash
curl -i http://localhost:8080/version
```

### 4️⃣ Simulate a Failure (Trigger Failover)

Cause Blue to throw errors:

```bash
curl -X POST http://localhost:8081/chaos/start?mode=error
```

### 5️⃣ Observe Auto-Failover

Send a request again through Nginx — it will automatically route to Green:

```bash
curl -i http://localhost:8080/version
```

### 6️⃣ Recover the Blue Service

Restore Blue to a healthy state:

```bash
curl -X POST http://localhost:8081/chaos/stop
```

---

## 🧑‍💻 Project Info

* **Author:** Chike Okoro
* **Goal:** Demonstrate **resilient Blue-Green deployments** with **Nginx-based automatic failover** for high availability and zero downtime updates.
* **Tech Stack:** Node.js, Nginx, Docker, Docker Compose

---

## 🔔 Stage 2 — Operational Visibility & Alerts

This repository includes a lightweight Python "watcher" sidecar that tails Nginx access logs and posts alerts to Slack when:

- Failovers are observed (Blue → Green or Green → Blue)
- Elevated upstream 5xx error rates are detected over a sliding window

How it works:

- Nginx writes enhanced access logs to `./nginx/logs/access.log` (shared volume).
- The `alert_watcher` container tails that file, analyzes log lines, and posts to the Slack webhook configured by `SLACK_WEBHOOK_URL` in your `.env`.

Quick start (Stage 2):

1. Copy `.env.example` to `.env` and set `BLUE_IMAGE` and `GREEN_IMAGE` and `SLACK_WEBHOOK_URL`.

2. Start the stack (includes the watcher):

```bash
docker compose up -d
```

3. Verify Nginx and watcher are running:

```bash
docker compose ps
docker compose logs -f alert_watcher
```

4. Trigger the chaos drill as described earlier (e.g., POST to `/chaos/start` on the active container) and watch the watcher logs or Slack for alerts.

Viewing logs:

```bash
tail -f ./nginx/logs/access.log
```

Notes:

- Configure `ERROR_RATE_THRESHOLD`, `WINDOW_SIZE`, and `ALERT_COOLDOWN_SEC` in `.env`.
- Use `MAINTENANCE_MODE=1` to temporarily suppress alerts during planned operations.

