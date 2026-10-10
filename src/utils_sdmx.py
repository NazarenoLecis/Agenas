"""Small helpers for official JSON-stat APIs and reproducible downloads."""

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

import requests

from utils_io import write_json_object


def jsonstat_rows(payload):
    dimensions = payload.get("id", [])
    sizes = payload.get("size", [])
    if len(dimensions) != len(sizes):
        raise ValueError("Invalid JSON-stat dimensions")
    codes = []
    for name in dimensions:
        index = payload["dimension"][name]["category"]["index"]
        codes.append(index if isinstance(index, list) else sorted(index, key=index.get))
    values = payload.get("value", {})
    entries = enumerate(values) if isinstance(values, list) else values.items()
    statuses = payload.get("status", {})
    result = []
    for position, value in entries:
        if value is None or not isinstance(value, (float, int)) or not math.isfinite(value):
            continue
        remainder = int(position)
        row = {"value": value}
        for name, size, items in reversed(list(zip(dimensions, sizes, codes))):
            row[name] = items[remainder % size]
            remainder //= size
        if remainder:
            raise ValueError("JSON-stat observation outside dimensions")
        row["status"] = statuses[int(position)] if isinstance(statuses, list) else statuses.get(str(position), "")
        result.append(row)
    return result


def fetch_official_json(url, params, folder):
    request = requests.Request("GET", url, params=params).prepare()
    key = hashlib.sha256(request.url.encode()).hexdigest()[:20]
    path = Path(folder) / (key + ".json")
    response = requests.get(request.url, timeout=90, headers={"User-Agent": "Agenas-public-data/1.0"})
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and payload.get("error"):
        raise ValueError(str(payload["error"]))
    write_json_object(payload, path)
    metadata = {
        "url": response.url,
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sha256": hashlib.sha256(response.content).hexdigest(),
        "bytes": len(response.content),
        "source_updated_at": payload.get("updated") if isinstance(payload, dict) else payload[0].get("lastupdated"),
    }
    write_json_object(metadata, path.with_suffix(".meta.json"))
    return payload, metadata


def safe_ratio(numerator, denominator, scale=1):
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator * scale


def growth_index(rows, value_field="value", base_year=2000):
    bases = {row["geo"]: row[value_field] for row in rows if row["year"] == base_year}
    return [dict(row, value=safe_ratio(row[value_field], bases.get(row["geo"]), 100)) for row in rows]
