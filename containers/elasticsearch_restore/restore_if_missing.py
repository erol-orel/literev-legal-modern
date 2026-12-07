import sys

from datetime import datetime
from typing import Any

import requests

ES_URL = "http://staging.literev.com:9200"
SNAPSHOT_REPO = "literev_backup"
DISCORD_WEBHOOK_URL = ""

# Names searched by the app: a concrete index, or an alias over its versions
# ``<name>-<digits>`` once rebuilt (``manage.py reindex_case_law``,
# ``import_entscheidsuche --recreate-index``).
REQUIRED_INDICES = [
    "civil_court",
    "penal_court",
    "administrative_court",
    "chambre_penale",
    "chambre_civile",
    "chambre_administrative",
]


def check_index_exists(index):
    url = f"{ES_URL}/{index}"
    response = requests.head(url)
    return response.status_code == 200


def is_version_of(index, name):
    """Whether ``index`` is a version ``<name>-<digits>`` of alias ``name``."""
    suffix = index[len(name) + 1 :]
    return index.startswith(f"{name}-") and suffix.isdigit()


def snapshot_indices(missing, snapshot):
    """The snapshot's indexes that hold the missing names, and the names
    the snapshot has nothing for.

    A name is the index itself (stored before aliases were used) or the
    versions behind the alias of that name; restoring a version also
    restores its alias.
    """
    available = snapshot.get("indices", [])
    found = {
        name: [i for i in available if i == name or is_version_of(i, name)]
        for name in missing
    }
    indices = [index for names in found.values() for index in names]
    absent = [name for name, names in found.items() if not names]
    return indices, absent


def get_latest_snapshot():
    url = f"{ES_URL}/_snapshot/{SNAPSHOT_REPO}/_all"
    response = requests.get(url)
    if response.status_code != 200:
        raise Exception(f"Failed to get snapshots: {response.text}")

    snapshots = response.json().get("snapshots", [])
    if not snapshots:
        raise Exception("No snapshots found!")

    return sorted(
        snapshots, key=lambda x: x["start_time_in_millis"], reverse=True
    )[0]


def restore_indices(indices, snapshot_name):
    url = f"{ES_URL}/_snapshot/{SNAPSHOT_REPO}/{snapshot_name}/_restore"
    payload: dict[str, Any] = {
        "indices": ",".join(indices),
        "ignore_unavailable": False,
        "include_aliases": True,
        "include_global_state": True,
    }
    response = requests.post(url, json=payload)
    if response.status_code not in [200, 202]:
        raise Exception(f"Restore failed: {response.text}")
    return response.json()


def notify_discord(message):
    if not DISCORD_WEBHOOK_URL:
        return
    payload = {"content": message}
    requests.post(DISCORD_WEBHOOK_URL, json=payload)


if __name__ == "__main__":
    try:
        print(f"[{datetime.now()}] Checking indices...")
        missing = []

        for idx in REQUIRED_INDICES:
            if not check_index_exists(idx):
                print(f"Missing index: {idx}")
                missing.append(idx)
            else:
                print(f"Index exists: {idx}")

        if not missing:
            print("All indices are present. No restore needed.")
            sys.exit(0)

        print(f"Missing indices detected: {missing}")
        notify_discord(
            f"*Elasticsearch Alert*: Missing indices detected: {', '.join(missing)}. Starting restore..."
        )

        snapshot = get_latest_snapshot()
        latest_snapshot = snapshot["snapshot"]
        print(f"Latest snapshot: {latest_snapshot}")

        indices, absent = snapshot_indices(missing, snapshot)
        if indices:
            result = restore_indices(indices, latest_snapshot)
            print(f"Restore triggered for {', '.join(indices)}: {result}")
            notify_discord(
                f"*Restore started* for indices: {', '.join(indices)} from snapshot `{latest_snapshot}`"
            )
        if absent:
            # Restoring nothing while reporting success hid this before.
            raise Exception(
                f"Snapshot {latest_snapshot} holds no index for: "
                f"{', '.join(absent)}"
            )

    except Exception as e:
        error_message = f"*Restore script error:* {e}"
        print(error_message)
        notify_discord(error_message)
        sys.exit(1)
