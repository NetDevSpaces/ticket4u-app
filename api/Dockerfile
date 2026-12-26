# syntax=docker/dockerfile:1
# EN: ticket4u API. Multi-stage: dependencies in a virtual environment, copied into a slim runtime.
# FR: API ticket4u. Multi-stage : dépendances dans un environnement virtuel, copié dans une image d'exécution slim.

FROM python:3.14.11-slim-trixie AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
RUN python -m venv /venv
COPY requirements.txt /tmp/requirements.txt
RUN /venv/bin/pip install --no-compile -r /tmp/requirements.txt

FROM python:3.14.11-slim-trixie AS test
COPY --from=build /venv /venv
ENV PATH=/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements-dev.txt requirements.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements-dev.txt
COPY app ./app
COPY tests ./tests
RUN python -m pytest -q tests

FROM python:3.14.11-slim-trixie AS runtime
ARG APP_VERSION=dev
# EN: BROKEN=true builds 1.2.0-broken (never ready). FR: BROKEN=true construit 1.2.0-broken (jamais prêt).
ARG BROKEN=false
ENV PATH=/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_VERSION=${APP_VERSION}
WORKDIR /app
COPY --from=build /venv /venv
COPY app ./app
RUN if [ "${BROKEN}" = "true" ]; then echo "BROKEN = True" > app/build_flags.py; fi
# EN: numeric non-root user (works with runAsNonRoot). FR: utilisateur non-root numérique (compatible runAsNonRoot).
USER 10001:10001
EXPOSE 8000
# EN: uvicorn handles SIGTERM: stops accepting, finishes in-flight requests (up to 20 s).
# FR: uvicorn gère SIGTERM : refuse les nouvelles requêtes, termine celles en cours (20 s max).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "20", "--no-access-log"]
