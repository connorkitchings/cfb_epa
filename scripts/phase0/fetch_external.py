"""Copy external play-by-play parquet files (nflverse, cfbfastR) into R2.

Sources (one parquet per season):
  - nflverse: nflverse/nflverse-data release ``pbp``, 2015-2025 (``ep``/``epa``).
  - cfbfastR: sportsdataverse/cfbfastR-cfb-data ``cfb/pbp/parquet``, 2015-2019
    and 2021-2025 (``EP_start``/``EP_end``/``EPA``). The legacy cfbfastR-data
    repo's ``pbp/`` tree is frozen at 2021.

Each file is downloaded into memory and written with ``ProjectStore.put``;
existing keys are skipped. Any failed download stops the run (exit 1).
"""

import argparse
import sys

import requests

from cfb_epa.config import load_settings
from cfb_epa.storage import ProjectStore

NFLVERSE_URL = (
    "https://github.com/nflverse/nflverse-data/releases/download/pbp/"
    "play_by_play_{year}.parquet"
)
CFBFASTR_URL = (
    "https://raw.githubusercontent.com/sportsdataverse/cfbfastR-cfb-data/main/"
    "cfb/pbp/parquet/play_by_play_{year}.parquet"
)
NFL_YEARS = range(2015, 2026)
CFB_YEARS = (2015, 2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024, 2025)
PARQUET_MAGIC = b"PAR1"


def planned_downloads() -> list[tuple[str, str]]:
    """(url, project key) pairs, keeping the upstream file names."""
    pairs = []
    for template, prefix, years in (
        (NFLVERSE_URL, "external/nflverse/pbp", NFL_YEARS),
        (CFBFASTR_URL, "external/cfbfastr/pbp", CFB_YEARS),
    ):
        for year in years:
            url = template.format(year=year)
            pairs.append((url, f"{prefix}/{url.rsplit('/', 1)[-1]}"))
    return pairs


def http_get_bytes(url: str) -> bytes:
    response = requests.get(url, timeout=600)
    response.raise_for_status()
    return response.content


def main(argv=None, *, settings=None, store=None, http_get=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="list, fetch nothing")
    args = parser.parse_args(argv)

    if store is None:
        store = ProjectStore((settings or load_settings()).project)
    http_get = http_get or http_get_bytes

    fetched = 0
    for url, key in planned_downloads():
        if store.exists(key):
            print(f"skip (cached): {key}")
            continue
        if args.dry_run:
            print(f"would fetch: {url} -> {key}")
            continue
        try:
            data = http_get(url)
        except requests.RequestException as exc:
            print(f"error: download failed for {url}: {exc}", file=sys.stderr)
            return 1
        if not (data[:4] == PARQUET_MAGIC and data[-4:] == PARQUET_MAGIC):
            print(f"error: {url} did not return a parquet file", file=sys.stderr)
            return 1
        store.put(key, data)
        fetched += 1
        print(f"fetched: {url} -> {key} ({len(data)} bytes)")
    if not args.dry_run:
        print(f"Fetched {fetched} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
