"""Prometheus metrics, defined once per process. / Métriques Prometheus, définies une fois par processus."""
from prometheus_client import Counter, Histogram

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("http_request_duration_seconds", "HTTP request duration", ["method", "route"])
ORDERS = Counter("orders_created_total", "Orders accepted by the API")
