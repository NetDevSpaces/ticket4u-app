# ticket4u

**EN:** ticket4u is a small, fictional concert-ticket shop (Kinshasa, Goma, Toronto, Montréal). It is the training application of the NetDevSpaces courses *Docker for Engineers* and *Kubernetes for Engineers*: learners containerize it, run it, break it and operate it. The app is deliberately small, so the lessons stay about containers and Kubernetes.

**FR :** ticket4u est une petite boutique fictive de billets de concert (Kinshasa, Goma, Toronto, Montréal). C'est l'application d'entraînement des cours NetDevSpaces *Docker pour ingénieurs* et *Kubernetes pour ingénieurs* : les apprenants la conteneurisent, la font tourner, la cassent et l'exploitent. L'application est volontairement petite, pour que les leçons restent centrées sur les conteneurs et Kubernetes.

> Fictional company, fictional artists. / Entreprise fictive, artistes fictifs.

## Services

| Service | Stack | Port | Role |
|---|---|---|---|
| `web` | Vite static site on unprivileged nginx | 8080 | Event list, buy form, order status. Proxies `/api/` to the API. Footer: versions and the API container that answered |
| `api` | Python 3.14 + FastAPI | 8000 | Events, orders, health, metrics |
| `worker` | Go 1.27 | 9090 (metrics, health) | Takes orders from the queue, issues tickets |
| `db` | PostgreSQL 18 | 5432 | Events, orders, tickets |
| `cache` | Valkey 9 | 6379 | Events cache and the `orders` list (queue) |

## Run it / Lancer

```bash
docker compose up -d --build --wait
scripts/smoke.sh                 # EN: end-to-end test / FR: test de bout en bout
open http://127.0.0.1:8080       # EN: or your browser / FR: ou votre navigateur
docker compose down -v
```

## Images

Public, `linux/amd64` + `linux/arm64`, with SBOM and provenance, signed with cosign (keyless, GitHub Actions):

| Image | Tags |
|---|---|
| `ghcr.io/netdevspaces/ticket4u-web` | `1.0.1`, `1.1.1` (visible UI change) |
| `ghcr.io/netdevspaces/ticket4u-api` | `1.0.1`, `1.1.1`, `1.2.1-broken` (starts, never becomes ready) |
| `ghcr.io/netdevspaces/ticket4u-worker` | `1.0.1`, `1.1.1` |

EN: Use these tags. `1.0.0`, `1.1.0` and `1.2.0-broken` stay on GHCR, unchanged (tags are never moved), but their seed data names real venues. Do not use them.
FR : Utilisez ces tags. `1.0.0`, `1.1.0` et `1.2.0-broken` restent sur GHCR, inchangés (un tag ne bouge jamais), mais leurs données initiales citent de vraies salles. Ne les utilisez pas.

Verify a signature / Vérifier une signature:

```bash
cosign verify ghcr.io/netdevspaces/ticket4u-api:1.0.1 \
  --certificate-identity-regexp '^https://github.com/NetDevSpaces/ticket4u-app/.github/workflows/release.yml@refs/tags/' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

## Contract / Contrat

API:

| Endpoint | Meaning |
|---|---|
| `GET /healthz` | The process is alive. Never checks dependencies |
| `GET /readyz` | 200 when the database (with migrations applied) and the cache answer; 503 otherwise, with details |
| `GET /metrics` | Prometheus metrics |
| `GET /version` (also `/api/version`) | Version and hostname |
| `GET /api/events` | Events with seats left (cached 5 s in Valkey, header `X-Cache`) |
| `POST /api/orders` | `{"event_id", "quantity" (1–10), "email"}` → `202 {"id", "status": "pending"}` |
| `GET /api/orders/{id}` | Status `pending`, `completed` or `failed` (sold out), and ticket codes |
| `POST /chaos/{cpu,leak,hang}` | Only when `CHAOS_ENABLED=true`. `cpu?seconds=30`, `leak?mb=50`, `hang?seconds=300` (blocks the whole process) |

Every API response has an `X-Served-By` header with the container hostname.

Worker: `GET /healthz`, `/readyz`, `/version`, `/metrics` on port 9090. `worker -healthcheck` probes itself (for distroless images, which have no shell or curl). Each order moves from `orders` to `orders:processing` before it is handled, so a crash does not lose it. On `SIGTERM` the current order is finished first.

Configuration (environment variables only):

| Variable | Used by | Default |
|---|---|---|
| `DB_HOST` `DB_PORT` `DB_NAME` `DB_USER` | api, worker | `localhost` `5432` `ticket4u` `ticket4u` |
| `DB_PASSWORD` or `DB_PASSWORD_FILE` (file wins) | api, worker | |
| `CACHE_HOST` `CACHE_PORT` | api, worker | `localhost` `6379` |
| `LOG_LEVEL` | api, worker | `INFO` |
| `APP_VERSION` | all | set at build time |
| `CHAOS_ENABLED` | api | `false` |
| `WORK_DELAY_MS` | worker | `100` (simulated work per order) |
| `API_UPSTREAM` | web | `api:8000` |

Migrations: `python -m app.migrate` in the API image. Safe to run twice, and safe if two copies start at once.

Logs: one JSON object per line on stdout. Containers run as non-root numeric users (api 10001, worker 65532, web 101).

> **`API_UPSTREAM` in Kubernetes.** nginx resolves the API name at request time, so the web tier starts even before the API exists. But nginx's resolver does **not** use the search domains of `/etc/resolv.conf`. Give a full name such as `api.ticket4u-dev.svc.cluster.local:8000`.
>
> **`API_UPSTREAM` dans Kubernetes.** nginx résout le nom de l'API à chaque requête : le tier web démarre même avant l'API. Mais le resolver de nginx n'utilise **pas** les domaines de recherche de `/etc/resolv.conf`. Donnez un nom complet, par exemple `api.ticket4u-dev.svc.cluster.local:8000`.

## Load test / Test de charge

```bash
docker run --rm -v "$PWD/loadtest":/scripts grafana/k6:2.4.0 run \
  -e BASE_URL=http://host.docker.internal:8080 -e VUS=20 /scripts/orders.js
```

## Release / Publier une version

```bash
git tag v1.1.1 && git push origin v1.1.1          # web, api, worker
git tag v1.2.1-broken && git push origin v1.2.1-broken   # api only, never ready
```

The `release` workflow runs the tests, builds both platforms, pushes to GHCR and signs. New packages start **private**: set each one to public once (package settings, *Change visibility*).

---

<sub>ticket4u, training app by Adi Bal-Mayel · [NetDevSpaces](https://netdevspaces.com)</sub>
