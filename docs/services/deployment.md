# Deployment & Operations

---

## Production Deployment

Use the Makim task to bring up the full production stack, including Jupyter (required for the Nginx `/jupyter/` upstream):

```bash
makim deploy-production.all-containers
```

**What this does:**

1. Starts **Jupyter** (using the `dev` profile) so the upstream `literev-jupyter` resolves
2. Builds & restarts the **essential prod containers** (using the `prod` profile)

**Verify:**

```bash
# Prod services
sugar --profile prod compose ps

# Jupyter (dev profile)
sugar --profile dev compose ps literev-jupyter
```

**Notes:**

- Jupyter must run with a base URL of `/jupyter/` to work behind Nginx.

---

## Database Backup & Restore

### Create a dump

Generates a gzipped dump (via `pg_dumpall`) inside the Postgres container and writes it to the provided path:

```bash
makim containers.postgres-dump-database \
  --path /opt/data/literev/backup
```

**Output:**

```
/opt/data/literev/backup/<dump-name>.sql.gz
```

### Restore a dump

Provide the same path and file name used during backup. Use `--drop-all true` to drop roles and databases before restoring (destructive — use with care):

```bash
makim containers.postgres-restore-database \
  --path /opt/data/literev/backup \
  --dump-name "literev-legal-<dd-mm-yy_HH-MM>.sql.gz" \
  --drop-all true
```

---

## SSL Certificates

SSL is managed by Certbot. Set these in `.env`:

```env
CERTBOT_DOMAIN=myapp.domain.com
CERTBOT_EMAIL=myapp@gmail.com
CERTBOT_CONF=./containers/nginx/data/certbot/conf
CERTBOT_WWW=./containers/nginx/data/certbot/www
```

Then run the Certbot container from the Nginx compose profile to issue or renew certificates.

---

## Production Hardening Checklist

- `DEBUG=False` in production
- `DJANGO_SECRET_KEY` must be a long random string (never the dev default)
- `ALLOWED_HOSTS` set to the actual domain
- HSTS (one year, `DJANGO_SECURE_HSTS_SECONDS`), a Content-Security-Policy
  (same-origin scripts, no framing; `config/security.py`) and secure cookies,
  enabled via `prod.py` (see [configuration.md](configuration.md))
- Redis ACL rules limiting access to broker data (`makim containers.redis-setup`)
- Sentry DSN set for error tracking (`SENTRY_DSN`); it gets errors only and no
  client data (`config/sentry.py`); traces sampled at
  `SENTRY_TRACES_SAMPLE_RATE` (default 0.1), profiling off unless
  `SENTRY_PROFILES_SAMPLE_RATE` is set
- Sessions expire after `SESSION_COOKIE_AGE` (default 8 hours) and when the
  browser closes; lawyers enable two-factor authentication on the account page
  `/accounts/` once their e-mail address is confirmed (staff using the Django
  admin should all have it)
- Research retention: set `RESEARCH_RETENTION_DAYS` (and, if two years does not
  fit, `RESEARCH_ACCESS_LOG_RETENTION_DAYS`) and run `manage.py purge_research`
  daily from cron, e.g.
  `17 3 * * * cd /srv/literev && makim django.purge-research`
- Do not set `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` (they send prompts
  to LangSmith), and keep the Elasticsearch slow-query log off or protected:
  research queries are built from client facts
- Certbot-managed SSL certificates
- `bandit` security scanning in pre-commit hooks
