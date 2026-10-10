"""
Utility per il download di file pubblici.

Le funzioni sono volutamente semplici. Scaricano solo URL diretti indicati nella
configurazione Python o nel catalogo. Ogni download produce metadati utili per
controllare dimensione, stato e checksum del file.
"""

from pathlib import Path
from datetime import datetime
import hashlib
import requests
import os
import subprocess
import tempfile


DEFAULT_HEADERS = {
    "User-Agent": "agenas-health-data-analysis/0.1"
}


def fetch_official_bytes(url, timeout=60):
    try:
        response = requests.get(url, timeout=timeout, headers=DEFAULT_HEADERS)
        response.raise_for_status()
        return response.content
    except requests.RequestException:
        if os.name != "nt":
            raise
        with tempfile.TemporaryDirectory(prefix="health_source_") as temporary:
            target = Path(temporary) / "source.bin"
            safe_url = url.replace("'", "''")
            safe_target = str(target).replace("'", "''")
            command = "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -UseBasicParsing -Uri '" + safe_url + "' -OutFile '" + safe_target + "' -TimeoutSec " + str(timeout)
            subprocess.run(["powershell", "-NoProfile", "-Command", command], check=True, capture_output=True, timeout=timeout + 15)
            return target.read_bytes()


def compute_sha256(path):
    """
    Calcola il checksum SHA256 di un file locale.
    """
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def infer_extension_from_url(url):
    """
    Deduce una estensione semplice dall'URL.
    """
    clean_url = url.split("?")[0].split("#")[0]
    suffix = Path(clean_url).suffix.lower().replace(".", "")
    if suffix:
        return suffix
    return "dat"


def download_file(url, output_path, timeout_seconds=60):
    """
    Scarica un file da un URL e lo salva nel percorso indicato.

    La funzione restituisce un dizionario con informazioni sul download.
    In caso di errore, il dizionario contiene success=False e il messaggio.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "download_url": url,
        "local_path": str(output_path),
        "downloaded_at": datetime.now().isoformat(timespec="seconds"),
        "http_status": None,
        "file_size_bytes": None,
        "sha256": None,
        "success": False,
        "error_message": "",
    }
    try:
        response = requests.get(url, headers=DEFAULT_HEADERS, timeout=timeout_seconds)
        result["http_status"] = response.status_code
        response.raise_for_status()
        output_path.write_bytes(response.content)
        result["file_size_bytes"] = output_path.stat().st_size
        result["sha256"] = compute_sha256(output_path)
        result["success"] = True
    except Exception as error:
        result["error_message"] = str(error)
    return result
