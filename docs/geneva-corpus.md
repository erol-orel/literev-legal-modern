# Geneva corpus: where it comes from and how to recover it

The three Geneva Cour de justice sources (`chambre_civile`,
`chambre_administrative`, `chambre_penale`) are the only case law whose history
this app cannot download: everything else comes from entscheidsuche.ch, Fedlex
or HUDOC, and entscheidsuche.ch publishes these chambers without the court's
own records (HTML, outcome, parties). There are two ways to get them back:

1. **From the court's export** (`decis_internet.json`): rebuild with
   `manage.py import_geneva_export`. This is the repeatable path; see
   [Rebuilding the Geneva chambers](services/elasticsearch.md#rebuilding-the-geneva-chambers).
2. **From the previous production Elasticsearch VM**, through the Hetzner server
   image taken on 2026-12-07 (below). Use this when no export is at hand.

The decisions taken after the export are added from entscheidsuche.ch, weekly:
see
[Keeping the chambers current](#keeping-the-chambers-current-from-entscheidsuchech).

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

## Keeping the chambers current from entscheidsuche.ch

The export stops in October 2025. entscheidsuche.ch publishes the same court,
chamber by chamber (`GE_CJ_001` … `GE_CJ_015`), three to five weeks after the
decisions are taken. `manage.py update_geneva_chambers` adds what the chambers
do not hold yet:

- **Mapping.** Nine entscheidsuche chambers feed the three sources under the
  export's collection: `GE_CJ_001` acjc, `002` sommaires, `003` caph, `004`
  cabl, `006` das, `007` dcso → `chambre_civile`; `009` parp, `011` pcpr →
  `chambre_penale`; `013` ata → `chambre_administrative`. The evidence (series,
  counts, matched decisions) is in
  [federal-court-integration.md](federal-court-integration.md). The ATAS
  (`GE_CJ_014`) and ACST (`GE_CJ_015`) stay the sources `ge_cj_014` and
  `ge_cj_015`, kept current like every other registered court by
  `update_entscheidsuche`
  ([federal-court-integration.md](federal-court-integration.md#keeping-the-sources-current-managepy-update_entscheidsuche)).
- **Only what is missing.** A decision is skipped when its chamber holds a
  record with its decision number (read from the header line of its case
  number: `ACJC/1352/2025`, `DCSO/868/26`; a number the text cites, such as the
  « Vu l'arrêt AARP/98/2022 » of an ordinance, is not taken), else with its
  case number on its date in the same court's series (the collection's: the
  case number follows a case to the next instance), or the entscheidsuche
  record from an earlier run. Two upstream records of one decision are added
  once. A record an earlier run wrote with a cut text or another decision
  number is written again (with the original's full text when it can be
  downloaded), but a record held whole is never written again with a cut
  text: when only the cut text can be had, it keeps its text and number
  (« kept with their indexed full text ») until a run gets the original. A
  record held cut is tried again each time it is listed: the chambers keep no
  count of tries nor records to read again (`update_entscheidsuche` does).
- **The chamber's shape.** `decision_type` is the decision number (empty when
  the header has none), `procedure_type` the case number, `collector_name` the
  collection, `descriptors` the abstract's keywords
  (`SUSPENSION DE LA PROCÉDURE;PRINCIPE DE LA CÉLÉRITÉ`), `standards` its
  provisions then the articles the text cites, `decision_date` the day. The
  export's HTML (`document`), outcome (`result`), parties and appeals are left
  empty, not guessed; the record also carries `citation`, `court`, `canton`,
  `language`, `url` (the published PDF) and `title` like the other sources. Its
  `record_key` is entscheidsuche's id (`GE_CJ_011_P-19546-2024_2025-10-07`),
  which cannot meet the export's numeric `cle_fiche`.
- **Incremental and resumable.** Each chamber is read by scrape date
  (entscheidsuche's `scrapedate`), from `--since`, by default the newest
  `scraped_at` of the records earlier runs wrote minus `--overlap-days` (14), so
  a decision published months after it was taken, undated or with the
  placeholder date is read the week it is scraped. Before the first run the
  default is the chamber's newest decision minus the overlap (a decision is
  scraped after it is taken). Oldest scraped first: an interrupted run resumes
  when run again, and a run with nothing new writes nothing. The scrape-date
  query, the start date, the write block and the bulk writing are shared with
  `update_entscheidsuche`
  ([`entscheidsuche_update.py`](../src/backend/literev/libs/entscheidsuche_update.py));
  the chambers keep their own command because the presence check and the
  chamber's shape are theirs. Unlike the other sources, a chamber keeps no
  `_meta` mark: its start comes from the records the updates wrote.
- **Section RAG.** The chambers' section indexes (Chroma collections copied with
  the data, `<source>_sections` migrated from them) hold the export's decisions
  only. A project question over one chamber answers an added decision from its
  own text, cut into the four sections (`lr_legal.question_section_chunks`, the
  chunks sharing most words with the question). No section build is scheduled:
  `embed_sections_to_es --reader es --skip-existing` over a chamber would cut
  the export's decisions again too and add chunks beside the migrated ones
  wherever the two cuttings differ.
- **Writing.** Through the chamber's alias, which must point at one index (the
  command refuses otherwise, and refuses an index that maps `record_key` as a
  number). The documents are written to the alias with `require_alias`, so a
  chamber whose alias a rebuild removed during the run refuses them instead of
  becoming a new dynamic index. The write block that `es-legal-setup` puts on
  the chambers is lifted for the writing and put back afterwards, also on
  failure. The presence check must answer from every shard: a partial answer
  fails the chamber rather than take present decisions for new ones. A rebuild from a new
  export (`import_geneva_export`) replaces these records with the court's own:
  run `update_geneva_chambers --since <a date before the new export's end>`
  once after it, so the decisions the new export lacks are read again (the
  default window starts from the records the updates wrote, which the rebuild
  dropped).

```bash
# What a run would add, per chamber, and which collection holds the decisions
# already present (checks the mapping on the production indexes)
python manage.py update_geneva_chambers --dry-run
# First run after the export: start before its end (a scrape date: every
# record scraped since is read); the presence check skips what the export holds
python manage.py update_geneva_chambers --since 2025-01-01
# Then weekly (or: makim django.update-geneva)
python manage.py update_geneva_chambers
```

Weekly, on the VM of [deployment-hetzner.md](deployment-hetzner.md) (deploy
user's crontab, Monday morning):

```cron
# m h dom mon dow
37 3 * * 1 flock -n /tmp/literev-geneva-update.lock /home/deploy/deploy/dc.sh exec -T literev python manage.py update_geneva_chambers >> /home/deploy/logs/geneva-update.log 2>&1
```

The other Geneva sources (`ge_cj_014`, `ge_cj_015`, `ge_tapi`, `ge_capj`, …)
are updated with every other court by the Wednesday `update_entscheidsuche
--all` line of
[federal-court-integration.md](federal-court-integration.md#keeping-the-sources-current-managepy-update_entscheidsuche).
**Migration:** a crontab still holding the former Monday line
(`makim federal.import --canton GE --from-date "$(date -d "-90 days" +\%F)" && makim django.update-geneva`,
which downloaded every Geneva decision of the last 90 days each week) is
replaced by the two lines; nothing else changes, and `update_geneva_chambers`
reads and writes as before. Remove the former line before the courts' baseline
run (`update_entscheidsuche --all --since 2023-01-01`, once), so no import moves
the Geneva sources' scrape dates after it. Neither line builds section embeddings or Chroma
collections (see the Section RAG item above).

The search page's source list (`/api/project/search/sources/`, each source's
newest decision date) reads the new dates within an hour (its cache).

## Open questions for the owner

- Who produces `decis_internet.json` (Pouvoir judiciaire or UNIGE), how often,
  and under which terms? With a regular export, schedule `import_geneva_export`
  like the other importers. Until then the decisions after the last export come
  from entscheidsuche.ch (above), without the export's HTML, outcome and
  parties.
