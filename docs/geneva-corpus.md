# Geneva corpus: where it comes from and how to recover it

The three Geneva Cour de justice sources (`chambre_civile`,
`chambre_administrative`, `chambre_penale`) are the only case law this app
cannot download: everything else comes from entscheidsuche.ch, Fedlex or HUDOC.
There are two ways to get them back:

1. **From the court's export** (`decis_internet.json`): rebuild with
   `manage.py import_geneva_export`. This is the repeatable path; see
   [Rebuilding the Geneva chambers](services/elasticsearch.md#rebuilding-the-geneva-chambers).
2. **From the previous production Elasticsearch VM**, through the Hetzner server
   image taken on 2026-12-07 (below). Use this when no export is at hand.

## What the server image is

A Hetzner **server snapshot** (Hetzner console → Servers → Snapshots) of the VM
that ran the previous app's Elasticsearch: a CX41 in Helsinki (160 GB disk),
image size 66.78 GB. It is a full disk image: operating system, Docker volumes
with the Elasticsearch data directories, the previous app's `.env` files and
possibly the raw export under `/opt/data/json_raw/` (the previous app's default
path). It is **not** an Elasticsearch snapshot. Elasticsearch cannot restore
from it directly: boot it as a temporary server, then copy the indexes out.

The image contains credentials (Elasticsearch, Postgres, Django and API keys in
`.env`). Treat it as secret. Do not share it or turn it into a public image.
Rotate those credentials if any of them is still in use: the Elasticsearch
password was also posted in a public issue of the previous repository.

## Recover the chambers from the image

All steps run on machines you control. Nothing here needs the production app to
stop.

1. **Create a temporary server from the image.** In the Hetzner console:
   Snapshots → the image → _Create new server_. Choose a type with at least the
   original disk (CX41 or larger) in the same project. Put it in a private
   network with the new VM, or attach a firewall that allows SSH from your
   address only. Never open port 9200 to the internet.
2. **Check what it holds.** SSH in, then:

   ```bash
   docker ps -a                     # the old es-legal-* containers
   ls -la /opt/data/json_raw/       # the raw export, if it was kept
   # start the old cluster if it did not start on boot (its compose project)
   curl -s -u elastic "http://localhost:9200/_cat/indices/chambre_*?v&s=index"
   ```

   Compare the counts with the table in
   [elasticsearch.md](services/elasticsearch.md#rebuilding-the-geneva-chambers)
   (about 24.6k / 52.9k / 9.9k).

3. **If the raw export is there**, copy it to the new VM (`scp`). Then use the
   repeatable path:

   ```bash
   python manage.py import_geneva_export /data/decis_internet.json --dry-run
   python manage.py import_geneva_export /data/decis_internet.json \
       --migrate-concrete-index   # only if the chambers are concrete indexes
   ```

4. **Otherwise copy the indexes**, with one of:

   - _Reindex from remote_, read-only on the temporary server: follow Phase 5 of
     the [Hetzner runbook](deployment-hetzner.md). Use the temporary server's
     **private** address as `remote.host`, and add it to
     `reindex.remote.whitelist` on the new cluster.
   - _Elasticsearch snapshot_: on the temporary server, register a filesystem
     repository (`path.repo` must list its directory), take
     `PUT _snapshot/<repo>/geneva-2026-12?wait_for_completion=true` with
     `{"indices": "chambre_*", "include_global_state": false}`, then `rsync` the
     repository directory into the new VM's snapshots volume.
     `containers/elasticsearch_restore/restore_if_missing.py` restores the
     missing chambers on the next start.

   Then give the copies the case-law analyzer and aliases:
   `python manage.py reindex_case_law --source chambre_penale,chambre_civile,chambre_administrative --migrate-concrete-index`.

5. **Finish**: rerun `es-legal-setup` (write block on the chambers), take a new
   snapshot of the new cluster, and check a known decision in the app. For
   example search `ACJC/347/2025` in a project on `chambre_civile`.
6. **Delete the temporary server.** Keep the image as a cold backup until a new
   Elasticsearch snapshot of the chambers exists in a second location, then
   decide whether to keep paying to store it.

## Open questions for the owner

- Who produces `decis_internet.json` (Pouvoir judiciaire or UNIGE), how often,
  and under which terms? With a regular export, schedule `import_geneva_export`
  like the other importers. Until then the corpus is frozen at the date of the
  last export.
- Do the entscheidsuche Geneva Cour de justice chambers 001–013 duplicate these
  sources? The per-collection counts above are the baseline for that check
  ([federal-court-integration.md](federal-court-integration.md)).
