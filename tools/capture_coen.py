"""Capture same-day official GeoSINPAD and INDECI portal responses independently."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from refresh_data import INDECI_REPORTS, LIMA, atomic_json, fetch, pack, parse_indeci_reports, fetch_geosinpad

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args=parser.parse_args()
    today=datetime.now(LIMA).date().isoformat()
    snapshot={}
    try:
        raw=fetch_geosinpad(today,direct=True)
        snapshot['geosinpad']=raw
        print(f"API: {len(raw['features'])} registros")
    except Exception as exc:
        print(f'GeoSINPAD no disponible: {exc}')
    portal={}
    for page in range(1,4):
        url=INDECI_REPORTS if page==1 else INDECI_REPORTS+'page/'+str(page)+'/'
        try:
            html=fetch(url,timeout=30,retries=1,direct=True).decode('utf-8')
            parse_indeci_reports(html,today)
            portal[str(page)]=html
        except Exception as exc:
            print(f'Portal página {page}: {exc}')
    if portal: snapshot['portal']=portal
    if not snapshot: raise SystemExit('No hay captura GeoSINPAD/INDECI válida; conservar último respaldo')
    atomic_json(args.output, {'schema':'fen-coen-sources/v1','date':today,'data':pack(snapshot)})

if __name__=='__main__':
    main()
