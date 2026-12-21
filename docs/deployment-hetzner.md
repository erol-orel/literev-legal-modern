# Deploying a standalone instance on a Hetzner VM

This runbook stands up the modern LiteRev Legal app as a **self-contained,
independent instance** ("entity #2") on a single Hetzner VM: its own PostgreSQL,
Redis, Elasticsearch and app — decoupled from the production UNIGE stack
(entity #1, see [infrastructure.md](infrastructure.md)). It also shows how to
seed the new instance with a **read-only copy** of the Geneva corpus and add the
**Tribunal fédéral** decisions, so both are searchable together.

Contains **no secrets** — fill credentials into the VM's git-ignored `.env`.

## Why one ES per instance

`literev.libs.collectors.ElasticSearchCollector` builds every connection from a
single `ES_HOST_URL` / `ES_USERNAME` / `ES_PASSWORD`. **One app instance talks
to exactly one Elasticsearch cluster.** To search Geneva **and** federal
together they must live in the **same** ES. So this instance runs its own ES
holding a copy of Geneva + the federal indices — nothing is written to the
shared production ES.

## Machine legend

- 🌐 **[BROWSER]** — Hetzner Cloud console
- 🖥️ **[LAPTOP]** — your machine
- ☁️ **[VM]** — the new Hetzner server (over SSH)
- 🏛️ **[UNIGE]** — the existing production box (one optional read-only step)

> **Shell tip:** if a password contains `!`, interactive bash tries history
> expansion ("event not found"). Read secrets into a variable instead of typing
> them on the command line — `read -rs VAR` — or single-quote the value, or
> `set +H` first.

---

## Phase 0 — Size it 🖥️ [LAPTOP]

Check the corpus size so you size disk/RAM (the `!`-safe way):

```bash
read -rs ES_RO_PW           # paste the read-only ES password, Enter
curl -u "elastic:$ES_RO_PW" \
  "http://es.literev.com:9201/_cat/indices/chambre_*?v&h=index,docs.count,store.size"
```

- **Federal-French test only:** CPX41 (8 vCPU / 16 GB / 240 GB) is plenty.
- **Copying the full Geneva corpus too:** RAM/disk ≳ 2–3× the summed `store.size`
  — e.g. CCX33 (8 dedicated vCPU / 32 GB) plus a Hetzner Volume. ES heap wants
  about half the RAM.

## Phase 1 — Create the server 🌐 [BROWSER]

Add Server → Ubuntu 24.04 → the type from Phase 0 → **attach your SSH key** →
(optional) attach a Volume for ES data → Create. Note the public IP.

## Phase 2 — Harden the OS ☁️ [VM] (`ssh root@<IP>`)

```bash
adduser deploy && usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy
apt update && apt -y upgrade && apt -y install ufw fail2ban unattended-upgrades
ufw default deny incoming && ufw default allow outgoing
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable
systemctl enable --now fail2ban
sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/; s/^#\?PasswordAuthentication.*/PasswordAuthentication no/' \
  /etc/ssh/sshd_config && systemctl restart ssh
```

Reconnect as the non-root user: 🖥️ `ssh deploy@<IP>`. Only 80/443 are public;
ES/DB/Redis stay on the internal Docker network.

## Phase 3 — Tooling, code, env ☁️ [VM]

```bash
curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER && newgrp docker
"${SHELL}" <(curl -L micro.mamba.pm/install.sh)
git clone https://github.com/erol-orel/literev-legal-modern.git && cd literev-legal-modern
micromamba env create -f conda/base.yaml && micromamba activate literev-legal
./scripts/install-dev.sh
cp .env.tpl .env
```

Edit `.env` — point it at the VM's **own** ES (built next). Generate secrets with
`openssl rand -base64 30`:

```
USE_CONTAINER=True
OPENAI_API_KEY=<your key>
DJANGO_SECRET_KEY=<openssl rand -base64 48>
POSTGRES_PASSWORD_LITEREV=<openssl rand -base64 30>
ES_HOST_URL=http://literev-elasticsearch:9200
ES_USERNAME=elastic
ES_PASSWORD=<openssl rand -base64 30>     # this VM's OWN es password
ES_SSL_CERTS=False
FRONTEND_HOST_PORT=8000
```

## Phase 4 — Data services + the VM's own ES ☁️ [VM]

```bash
makim containers.host-setup
makim containers.redis-setup
sugar compose build && sugar compose-ext restart --services literev-postgres literev-redis -- -d

# Single-node ES for this instance; whitelist the prod ES so we can pull from it.
docker run -d --name literev-elasticsearch --network literev \
  -e discovery.type=single-node -e xpack.security.enabled=true \
  -e "ELASTIC_PASSWORD=$(grep ^ES_PASSWORD .env | cut -d= -f2)" \
  -e "reindex.remote.whitelist=es.literev.com:9201" \
  -e "ES_JAVA_OPTS=-Xms4g -Xmx4g" \
  -v /opt/data/literev/esdata:/usr/share/elasticsearch/data \
  docker.elastic.co/elasticsearch/elasticsearch:8.14.3
```

## Phase 5 — Copy the Geneva corpus in (read-only pull from prod) ☁️ [VM]

`reindex-from-remote` makes the **new** ES scan the production ES; production is
only read. Use a read-only prod user if you created one.

```bash
read -rs ES_RO_PW           # prod read-only password (!-safe)
NEWES="http://elastic:$(grep ^ES_PASSWORD .env | cut -d= -f2)@literev-elasticsearch:9200"

for idx in chambre_administrative chambre_penale chambre_civile; do
  docker run --rm --network literev curlimages/curl -s \
    -X POST "$NEWES/_reindex?wait_for_completion=false" \
    -H 'Content-Type: application/json' -d "{
      \"source\":{\"remote\":{\"host\":\"http://es.literev.com:9201\",
        \"username\":\"elastic\",\"password\":\"$ES_RO_PW\"},
        \"index\":\"$idx\",\"size\":1000},
      \"dest\":{\"index\":\"$idx\"}}"
done

# Watch until doc counts match production:
docker run --rm --network literev curlimages/curl -s "$NEWES/_cat/indices/chambre_*?v"
```

Huge corpus? Add a date-range `"query"` to copy a subset for a first look.

## Phase 6 — Initialise the app ☁️ [VM]

```bash
makim django.migrate
makim django.create-superuser --email you@example.com --username admin
makim reactjs.install && makim reactjs.build && makim django.collectstatic
sugar compose-ext restart -- -d
```

## Phase 7 — Geneva RAG embeddings (choose one)

Section-based RAG for the chambers reads their Elasticsearch section indexes
(`chambre_civile_sections`, …), which come with the Elasticsearch snapshot
restored in the earlier phases. Search and clustering work without them; only
chamber RAG answers need them, and a chamber without one uses the generic RAG
pipeline. `python manage.py rag_section_status` lists them. To build one on
the VM (re-runs OpenAI embeddings: time and cost), run
`makim django.embed-sections --source <chamber>` (see
[hybrid-retrieval.md](hybrid-retrieval.md)).

## Phase 8 — Add the Tribunal fédéral (French first) ☁️ [VM]

Using the `federal` makim wrappers:

```bash
makim federal.import --source bundesgericht --language fr --limit 200
makim django.embed-sections --source bundesgericht
```

`federal.import` writes the decisions into the `bundesgericht` ES index (any
other registered court is imported the same way, e.g. `--source atf,vd_tc`,
`--canton GE` or `--all`; see
[federal-court-integration.md](federal-court-integration.md));
`django.embed-sections` cuts the decisions into their parts and embeds them with
`text-embedding-3-large` into `bundesgericht_sections`. The app then routes
federal RAG through the section pipeline automatically. Start
with `--limit 200` to check quality/cost, then drop the limit and repeat with
`--language de` / `--language it`.

## Phase 9 — Use it 🖥️ [LAPTOP]

```bash
ssh -L 8000:localhost:8000 deploy@<IP>     # then open http://localhost:8000
```

New project → select the Geneva chambers **and** "Tribunal fédéral" as sources →
search / cluster / RAG across everything. For a public URL later, use the repo's
`compose.prod.yaml` nginx + certbot with a domain.

## Phase 10 — Redeploying after a merge ☁️ [VM]

The app runs from its Docker images: the code and the frontend build are copied
into the `literev` image when it is built (see
[containers](services/containers.md)), so a redeploy rebuilds the images;
restarting a container keeps the old code. `scripts/deploy_now.sh` does it, from
the repo checkout on the VM, with the VM's own compose override (domain, memory
caps, reverse proxy; kept outside the repo):

```bash
COMPOSE_OVERRIDE=~/deploy/compose.vm.yaml DOCKER="sudo -n docker" \
  ./scripts/deploy_now.sh
```

In order, it fast-forwards to `origin/main` (`BRANCH=<name>` for another
branch), dumps every Postgres database into `DUMP_DIR` (default `~/backups`;
`--skip-dump` skips it), tags the running app and Celery images
`rollback-<previous sha>`, builds both images with `ENV=prod` (whatever `.env`
says: the image then carries no development tools), recreates the two
containers (`up -d --no-deps`), applies the migrations in the new image, waits
until `/status/` answers, and keeps the `KEEP_ROLLBACKS` (default 3) newest
rollback images. `COMPOSE_PROJECT` (default `literev-legal`) names the compose
project.

### What each merged change needs on redeploy

| Change                                                           | What the redeploy must do                   | Covered by `deploy_now.sh`? |
| ---------------------------------------------------------------- | ------------------------------------------- | --------------------------- |
| Frontend or backend code                                         | rebuild the images, recreate the containers | ✅                          |
| New dependency (Python or npm)                                   | rebuild the images                          | ✅                          |
| New/changed Django model                                         | `migrate` in the new image                  | ✅                          |
| New settings flag (e.g. `RERANK_ENABLED`, `HYBRID_EMBED_ENGINE`) | set it in `.env` or the override first      | ⚠️ set the flag first       |

Rollback: `sudo -n docker tag literev-legal-literev:rollback-<sha>
literev-legal-literev:latest` (same for `literev-legal-literev-celery`), then
`up -d --no-deps literev literev-celery` with the same compose files. Migrations
are not reversed: restore the dump when one must be undone.

### Verification checklist 🖥️ [LAPTOP]

Tunnel in (`ssh -L 8000:localhost:8000 deploy@<IP>`) and confirm:

- [ ] `/status/` answers `OK` (the script already waits on this).
- [ ] Landing page loads; **network tab** shows per-route JS chunks
      (`ask-page.*.js`, `selection-page.*.js`, …) loading on navigation — the
      code-split is live.
- [ ] Open a document with HTML content — it renders formatted (sanitizer keeps
      headings/lists/`<mark>`), and `<script>`-bearing content is stripped.
- [ ] Run a RAG question → the answer-first view shows the summary/verdict hero,
      the evidence rail, and the report panel.
- [ ] In the report panel, **Word** downloads a `.docx` that opens in Word with
      the question, summary, verdict, tables and cited decisions.
- [ ] (If reranking is enabled) `RERANK_ENABLED=true` in `.env` and the
      reranker container is reachable — a natural-language search reorders
      sensibly. See [reranking.md](reranking.md).

---

## Two separate entities

This design already yields two independent entities:

- **Entity #1** — the untouched UNIGE production stack (Geneva).
- **Entity #2** — this VM: its own ES (a copy of Geneva + federal), own DB, own
  app. Fully decoupled; experiment freely without affecting production.

To later run the **federal corpus as its own entity**, repeat this runbook on
another VM importing only `bundesgericht*` and skip the Phase 5 Geneva copy — no
architecture change needed.

## Safety notes

- Never point a test instance's `ES_HOST_URL` at `es.literev.com` for writes. The
  only interaction with production here is the **read-only** reindex pull in
  Phase 5. Confirm a fresh prod backup exists first (see
  [infrastructure.md](infrastructure.md)).
- Prefer a **read-only** ES user for the Phase 0 / Phase 5 pulls so the new box
  cannot modify the live corpus.
- Rotating the shared ES password is a coordinated change across every consumer;
  see the rotation notes in [infrastructure.md](infrastructure.md).
