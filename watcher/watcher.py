#watcher/watcher.py


#!/usr/bin/env python3
"""Simple Nginx access.log watcher that detects Blue/Green failovers and elevated 5xx rates
and sends alerts to Slack via an incoming webhook.

Behavior:
- Tails /var/log/nginx/access.log
- Parses enhanced log lines produced by nginx.conf.template (bg_log)
- Detects pool flips (blue -> green or green -> blue)
- Computes rolling window error rate over WINDOW_SIZE requests and alerts when
  percentage of upstream 5xx responses exceeds ERROR_RATE_THRESHOLD
- Respects ALERT_COOLDOWN_SEC and MAINTENANCE_MODE to avoid alert spam

Configuration via environment variables (see .env.example):
- SLACK_WEBHOOK_URL, ERROR_RATE_THRESHOLD, WINDOW_SIZE, ALERT_COOLDOWN_SEC, MAINTENANCE_MODE
"""
import os
import re
import time
import json
from collections import deque
from datetime import datetime

import requests

LOG_PATH = os.environ.get("NGINX_ACCESS_LOG", "/var/log/nginx/access.log")
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL")
ERROR_RATE_THRESHOLD = float(os.environ.get("ERROR_RATE_THRESHOLD", "2"))
WINDOW_SIZE = int(os.environ.get("WINDOW_SIZE", "200"))
ALERT_COOLDOWN_SEC = int(os.environ.get("ALERT_COOLDOWN_SEC", "300"))
MAINTENANCE_MODE = os.environ.get("MAINTENANCE_MODE", "0") in ("1", "true", "True")
ALERT_LOG_PATH = os.environ.get("ALERT_LOG_FILE_PATH", "/var/log/nginx/alert.log")

UPSTREAM_5XX_RE = re.compile(r"\b5\d{2}\b")
POOL_RE = re.compile(r"pool:(?P<pool>\S+)\s+")
RELEASE_RE = re.compile(r"release:(?P<release>\S+)\s+")
UPSTREAM_STATUS_RE = re.compile(r"upstream_status:(?P<ustatus>\S+)\s+")
UPSTREAM_ADDR_RE = re.compile(r"upstream_addr:(?P<uaddr>\S+)\s+")
STATUS_RE = re.compile(r'"\w+ [^\"]+"\s+(?P<status>\d{3})')


def now_iso():
    return datetime.utcnow().isoformat() + "Z"


def post_slack(message: str, attachments=None):
    if MAINTENANCE_MODE:
        print(f"[watcher] Maintenance mode enabled — suppressing alert: {message}")
        return
    if not SLACK_WEBHOOK_URL:
        print(f"[watcher] SLACK_WEBHOOK_URL not set. Would post: {message}")
        # Always persist alerts locally for visibility even if Slack is not set
        try:
            with open(ALERT_LOG_PATH, "a", encoding="utf-8") as af:
                af.write(f"{now_iso()} - DRY-RUN ALERT - {message}\n")
        except Exception:
            pass
        return
    payload = {"text": message}
    if attachments:
        payload["attachments"] = attachments
    try:
        resp = requests.post(SLACK_WEBHOOK_URL, json=payload, timeout=10)
        resp.raise_for_status()
        print(f"[watcher] Posted alert to Slack: {message}")
        # Persist successful alert to the alert log for operator visibility
        try:
            with open(ALERT_LOG_PATH, "a", encoding="utf-8") as af:
                af.write(f"{now_iso()} - ALERT - {message}\n")
                if attachments:
                    af.write(json.dumps(attachments) + "\n")
        except Exception as e:
            print(f"[watcher] Failed to write alert log: {e}")
    except Exception as e:
        print(f"[watcher] Failed to post to Slack: {e}")
        # Persist failed attempt locally
        try:
            with open(ALERT_LOG_PATH, "a", encoding="utf-8") as af:
                af.write(f"{now_iso()} - ALERT-FAILED - {message} - {e}\n")
        except Exception:
            pass


def tail(f):
    f.seek(0, 2)
    while True:
        line = f.readline()
        if not line:
            time.sleep(0.1)
            continue
        yield line


def parse_line(line: str):
    pool_m = POOL_RE.search(line + " ")
    rel_m = RELEASE_RE.search(line + " ")
    ustat_m = UPSTREAM_STATUS_RE.search(line + " ")
    uaddr_m = UPSTREAM_ADDR_RE.search(line + " ")
    status_m = STATUS_RE.search(line)

    pool = pool_m.group("pool") if pool_m else None
    release = rel_m.group("release") if rel_m else None
    upstream_status = ustat_m.group("ustatus") if ustat_m else None
    upstream_addr = uaddr_m.group("uaddr") if uaddr_m else None
    status = int(status_m.group("status")) if status_m else None

    return {
        "pool": pool,
        "release": release,
        "upstream_status": upstream_status,
        "upstream_addr": upstream_addr,
        "status": status,
        "raw": line.strip(),
    }


def is_upstream_5xx(upstream_status: str) -> bool:
    if not upstream_status:
        return False
    return bool(UPSTREAM_5XX_RE.search(upstream_status))


def main():
    print("[watcher] Starting alert watcher")
    last_seen_pool = None
    last_alert_time = {"failover": 0, "error_rate": 0}
    window = deque(maxlen=WINDOW_SIZE)

    # Wait until the log file exists (the watcher should be resilient if nginx
    # creates the log file after the watcher container starts). Rather than
    # exiting, poll for the file and then tail it.
    while not os.path.exists(LOG_PATH):
        print(f"[watcher] Waiting for log file to appear: {LOG_PATH}")
        time.sleep(1)

    try:
        with open(LOG_PATH, "r", encoding="utf-8", errors="ignore") as f:
            # Seek to end so we only process new lines
            for line in tail(f):
                entry = parse_line(line)
                pool = entry["pool"]
                upstream_status = entry["upstream_status"]

                # Failover detection
                if pool and last_seen_pool and pool != last_seen_pool:
                    # send failover alert if not in cooldown
                    now_ts = time.time()
                    if now_ts - last_alert_time["failover"] > ALERT_COOLDOWN_SEC:
                        msg = f"Failover detected: {last_seen_pool} -> {pool} at {now_iso()}"
                        details = [{"title": "Sample Log", "text": entry["raw"]}]
                        post_slack(msg, attachments=details)
                        last_alert_time["failover"] = now_ts
                    else:
                        print("[watcher] Failover detected but suppressed by cooldown")
                    last_seen_pool = pool
                elif pool and not last_seen_pool:
                    last_seen_pool = pool

                # Rolling error-rate window based on upstream_status
                is_err = is_upstream_5xx(upstream_status)
                window.append(1 if is_err else 0)

                if len(window) >= 10:  # start checking after a few samples
                    error_rate = (sum(window) / len(window)) * 100.0
                    if error_rate >= ERROR_RATE_THRESHOLD:
                        now_ts = time.time()
                        if now_ts - last_alert_time["error_rate"] > ALERT_COOLDOWN_SEC:
                            msg = (
                                f"High upstream 5xx rate detected: {error_rate:.2f}% "
                                f"over last {len(window)} requests (threshold {ERROR_RATE_THRESHOLD}%) at {now_iso()}"
                            )
                            post_slack(msg, attachments=[{"title": "Most recent log", "text": entry["raw"]}])
                            last_alert_time["error_rate"] = now_ts
                        else:
                            print("[watcher] Error-rate alert suppressed by cooldown")

    except Exception as e:
        # Catch-all to avoid container exit on unexpected errors; log and exit so
        # Docker can restart the container if configured to do so.
        print(f"[watcher] Unexpected error: {e}")
    except KeyboardInterrupt:
        print("[watcher] Stopping due to keyboard interrupt")


if __name__ == "__main__":
    main()
