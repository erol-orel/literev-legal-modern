# Containers

LiteRev-Legal uses [sugar](https://github.com/osl-incubator/sugar) and
[makim](https://github.com/osl-incubator/makim) to manage Docker Compose
services. `sugar` wraps `docker compose` with profile support; `makim` provides
higher-level task automation via `.makim.yaml`.

---

## Building and Starting Services

These steps bring all services up locally:

```bash
# 1. One-time host setup (creates required directories, sets permissions)
makim containers.host-setup

# 2. Build all images
sugar compose build

# 3. Apply database migrations
makim django.migrate

# 4. Start all services
sugar compose-ext restart
```

The `literev` image builds the frontend itself: a Node stage of
`containers/literev/Dockerfile` runs `npm ci` and `npm run build` on the
commit's `src/frontend`, and the image keeps that build (`src/frontend/build`
on the host is never copied, see `.dockerignore`). The container collects it
at start (`start.sh`). So rebuilding the image is what ships a new frontend;
restarting a container does not. In dev, `compose.dev.yaml` mounts `src/`
over the image's, so the host's own build (`makim reactjs.build`) is served.

The image also carries LibreOffice Writer, headless, with fonts metric-compatible
with Calibri and Cambria (Carlito, Caladea): the research memo's PDF export
(`report.pdf`) converts its Word file with `soffice`. Without it that export
answers 503 and the Word export still works. One conversion runs at a time per
container (`report_pdf.MAX_CONVERSIONS`), in the request's thread.

In production (`ENV` other than `dev`) `start.sh` collects the static files and
runs gunicorn with threaded workers (`gthread`): `GUNICORN_WORKERS` processes
(default 2) of `GUNICORN_THREADS` threads each (default 8). A request waiting
on a model, Elasticsearch or a PDF conversion holds one thread, so the other
requests are still served. A threaded worker does not end a long request
(`--timeout 120` only restarts a worker that stops answering), so each slow
call in a request carries its own timeout (`WEB_REQUEST_LLM_BUDGET_S` for model
calls, see [configuration.md](configuration.md)). The dependencies are
installed when the image is built (`install-deps.sh`, with the build argument
`ENV`: `prod` installs no development tools); a container start installs
nothing.

To start in detached mode (non-blocking):

```bash
sugar compose-ext restart -- -d
```

To restart a single service:

```bash
sugar compose-ext restart --services literev-postgres -- -d
```

Check all available makim tasks:

```bash
makim --help
```

---

## Compose Profiles

| Profile | Purpose                              |
| ------- | ------------------------------------ |
| `dev`   | Local development (includes Jupyter) |
| `prod`  | Production stack                     |

```bash
# Status of prod services
sugar --profile prod compose ps

# Status of a specific dev service
sugar --profile dev compose ps literev-jupyter
```

---

## Standalone Single-Node Elasticsearch

`containers/compose.es-single.yaml` runs one Elasticsearch node
(`literev-elasticsearch`, 4 GB heap, security off, bound to `127.0.0.1:9200`)
outside the sugar profiles. It joins the existing `literev-legal_literev`
network and keeps its data in the `literev_esdata` volume. It allows reindexing
from `es.literev.com:9201`, so indexes can be copied from the remote cluster
with `_reindex`. Start the main stack first (it creates the network), then:

```bash
docker compose -f containers/compose.es-single.yaml up -d
```

---

## Redis Credentials Setup

Run this once to generate a strong Redis password, write the ACL config, and
sync `REDIS_PASSWORD` in `.env`:

```bash
makim containers.redis-setup
```

**What this creates:**

- `containers/redis/config/redis.pass` — generated password
- `containers/redis/config/redis.conf` — ACL rules for the `app` user
- Updates `./.env` with the matching `REDIS_PASSWORD`

If your host drops inter-container traffic to port 6379 via `DOCKER-USER`, add
an allow rule limited to the project's Docker bridge:

```bash
# With cached sudo (no prompt):
sudo -v && makim containers.redis-setup --set-iptables

# Pass the password explicitly:
makim containers.redis-setup --set-iptables --sudo-password 'yourpass'

# Via env (keeps CLI args cleaner):
SUDO_PASSWORD='yourpass' makim containers.redis-setup --set-iptables
```

The iptables script uses cached sudo if available, otherwise reads
`SUDO_PASSWORD`. If neither is available it skips the rule and prints a warning.

---

## Running Without Containers

Set these in `.env` to run services locally (no Docker):

```env
USE_CONTAINER=False
POSTGRES_HOST=localhost
```

Then point Redis to your local instance and start Django directly:

```bash
makim django.runserver --local
```

---

## Celery Worker

See [celery.md](celery.md) for full configuration. Quick start:

```bash
# Development (container)
sugar compose-ext restart --services literev-celery -- -d

# Or directly
celery -A config.celery worker --loglevel=info --pool=prefork --concurrency=4
```

---

## Django Application

```bash
# Start the Django dev server (inside container)
makim django.runserver

# Start locally (outside container)
makim django.runserver --local

# Create a superuser
makim django.create-superuser \
  --username dev \
  --password dev \
  --email dev@literev.com

# Open Django shell
makim django.shell

# Apply migrations
makim django.migrate
```

---

## Running Django with Jupyter

[Django Extensions](https://github.com/django-extensions/django-extensions)
allow running the project inside a Jupyter notebook.

1. Ensure `POSTGRES_HOST=localhost` is set in `.env`
2. Load environment variables:
   ```bash
   export $(cat .env)
   ```
3. Start the notebook server:
   ```bash
   python src/backend/manage.py shell_plus --notebook
   # or:
   makim django.notebook
   ```

Store experimental notebooks at `docs/notebooks/`.
