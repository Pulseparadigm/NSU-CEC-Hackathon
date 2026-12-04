"""Load test for the prioritization API (the operator screen's backend).

Headless, from the project root (server already running on :8000):
  locust -f loadtest/locustfile.py --host http://127.0.0.1:8000 --headless -u 50 -r 10 -t 60s \
         --csv docs/loadtest/local --only-summary
Or inside compose:  docker compose --profile loadtest run --rm loadtest

Mix mirrors an operator screen: mostly the ranked queue, then DMA drill-downs, case list, health.
"""
import os
import random

from locust import HttpUser, between, task

DMAS = ["DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007", "DMA-UTT-011", "DMA-JTR-002", "DMA-BRD-005",
        "DMA-MOT-012", "DMA-MDP-019"]


class Operator(HttpUser):
    # Think time between actions. Default 0.5-1.5 s is a hammering profile. A real operator screen polls /queue
    # every 15 s, so for "N open dashboards" use e.g. LT_WAIT_MIN=10 LT_WAIT_MAX=20 (see docs/LOAD_TEST.md).
    wait_time = between(float(os.environ.get("LT_WAIT_MIN", "0.5")), float(os.environ.get("LT_WAIT_MAX", "1.5")))

    @task(8)
    def queue(self):
        with self.client.get("/queue", name="GET /queue", catch_response=True) as r:
            if r.status_code != 200:
                r.failure(f"status {r.status_code}")
            elif len(r.json().get("items", [])) != 8:
                r.failure("queue does not list all 8 DMAs")

    @task(3)
    def dma_detail(self):
        self.client.get(f"/dma/{random.choice(DMAS)}", name="GET /dma/{id}")

    @task(1)
    def cases(self):
        self.client.get("/cases", name="GET /cases")

    @task(1)
    def health(self):
        self.client.get("/health", name="GET /health")
