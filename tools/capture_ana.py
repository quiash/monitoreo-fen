"""Capture validated official ANA responses for the FEN backup branch."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path

from refresh_data import (
    ANA, ANA_CATALOG_QUERY, LIMA, apply_ana_catalog, atomic_json,
    fetch, hydrate, load_base, load_live, pack, update_ana_reports,
)

SOURCES = {
    'daily': ANA + 'avancediario',
    'general': ANA + 'general',
    'catalog': ANA_CATALOG_QUERY,
}


def download(url):
    return json.loads(fetch(url, timeout=90, retries=2, direct=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    today = datetime.now(LIMA).date().isoformat()
    with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
        snapshot = dict(zip(SOURCES, pool.map(download, SOURCES.values())))
    data = hydrate(load_base(), load_live())
    update_ana_reports(data, today, snapshot=snapshot)
    apply_ana_catalog(data, today, snapshot['catalog'], transport='direct')
    atomic_json(args.output, {'schema':'fen-ana-sources/v1', 'date':today, 'data':pack(snapshot)})


if __name__ == '__main__':
    main()
