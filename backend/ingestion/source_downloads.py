"""Download and cache source files used by the ingestion job."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import httpx

D2_SOURCE_URL = os.environ.get(
    "D2_SOURCE_URL",
    "https://data.worldpop.org/GIS/Population/Global_2000_2020/2020/DEU/"
    "deu_ppp_2020.tif",
)
D4_SOURCE_URL = os.environ.get(
    "D4_SOURCE_URL",
    "https://zenodo.org/records/25225609/files/"
    "COVID-19-Faelle_7-Tage-Inzidenz_Landkreise.csv",
)
D5_SOURCE_URL = os.environ.get(
    "D5_SOURCE_URL",
    "https://deutschlandatlas.bund.de/fileadmin/Downloaddateien/"
    "Open_Data/Deutschlandatlas_Daten.xlsx",
)
VG250_SOURCE_URL = os.environ.get(
    "VG250_SOURCE_URL",
    "https://daten.gdz.bkg.bund.de/produkte/vg/vg250_ebenen_1231/"
    "2022/vg250_12-31.utm32s.shape.ebenen.zip",
)
REFRESH_SOURCE_DATA = os.environ.get("INGEST_REFRESH_SOURCE_DATA", "").lower() in {
    "1",
    "true",
    "yes",
}


def ensure_downloaded(url: str, destination: Path, label: str) -> None:
    if destination.is_file() and destination.stat().st_size and not REFRESH_SOURCE_DATA:
        print(f"Using cached {label}: {destination}", flush=True)
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.",
        suffix=".part",
        dir=destination.parent,
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        print(f"Downloading {label} from {url}", flush=True)
        with httpx.stream(
            "GET",
            url,
            follow_redirects=True,
            timeout=httpx.Timeout(120, connect=30),
        ) as response:
            response.raise_for_status()
            with temporary_path.open("wb") as output:
                for chunk in response.iter_bytes():
                    output.write(chunk)

        if temporary_path.stat().st_size == 0:
            raise RuntimeError(f"Downloaded {label} is empty.")
        os.replace(temporary_path, destination)
        print(
            f"Downloaded {label}: {destination} ({destination.stat().st_size} bytes)",
            flush=True,
        )
    finally:
        temporary_path.unlink(missing_ok=True)
