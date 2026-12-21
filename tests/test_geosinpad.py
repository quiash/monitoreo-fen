import copy, datetime as dt, json, sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import refresh_data as m

TODAY='2026-12-21'
def feature(oid=1, day=TODAY):
    ms=int(dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp()*1000)
    return {'attributes':{'OBJECTID':oid,'IDE_SINPAD':1234,'FECHA':ms,'DEPARTAMENTO':'LIMA',
            'PROVINCIA':'LIMA','DISTRITO':'CHORRILLOS','FENOMENO':'LLUVIAS INTENSAS','SAFECTA':0},
            'geometry':{'x':-77,'y':-12}}
def source(*features):
    return {'date':TODAY,'start':m.GEOSINPAD_START,'features':list(features),'objectIds':[f['attributes']['OBJECTID'] for f in features]}

class GeoSinpadTests(unittest.TestCase):
    def test_exact_inventory_and_mapping(self):
        from urllib.parse import urlparse,parse_qs
        def fetch(url,**kw):
            params=parse_qs(urlparse(url).query)
            if 'returnIdsOnly' in params: return json.dumps({'objectIds':[2,1]}).encode()
            return json.dumps({'features':[feature(1),feature(2)]}).encode()
        with patch.object(m,'fetch',side_effect=fetch):
            raw=m.fetch_geosinpad(TODAY)
        records=m.normalize_geosinpad(raw,TODAY)
        self.assertEqual(len(records),2)
        self.assertEqual(records[0]['date'],TODAY)
        self.assertEqual(records[0]['coords'],[-12,-77])
        self.assertEqual(records[0]['hazard'],'LLUVIAS INTENSAS')
        self.assertEqual(records[0]['metrics'][0]['valor_propuesto'],0)
        self.assertEqual(len({r['sinpad'] for r in records}),1)

    def test_archive_preserved_and_new_series_independent(self):
        data={'events':[{'id':'old-coen'}],'meta':{'coenDate':'2026-12-14'}}
        with patch.object(m,'fetch_geosinpad',return_value=source(feature())):
            status=m.update_geosinpad_api(data,TODAY)
        self.assertEqual(status['cut'],TODAY)
        self.assertEqual(data['events'],[{'id':'old-coen'}])
        self.assertEqual(data['meta']['coenDate'],'2026-12-14')
        self.assertEqual(data['geoSinpadEvents'][0]['id'],'sinpad-1')

    def test_backup_and_declining_cut(self):
        data={'meta':{}}
        with patch.object(m,'fetch_geosinpad',side_effect=OSError('DNS')),patch.object(m,'read_coen_backup',return_value={'geosinpad':source(feature())}):
            status=m.update_geosinpad_api(data,TODAY)
        self.assertEqual(status['apiTransport'],'backup')
        old=copy.deepcopy(data)
        with patch.object(m,'fetch_geosinpad',return_value=source(feature(day='2026-12-20'))):
            with self.assertRaises(ValueError):m.update_geosinpad_api(data,TODAY)
        self.assertEqual(data,old)

    def test_truncation_and_future_rejected(self):
        raw=source(feature());raw['objectIds'].append(2)
        with self.assertRaises(ValueError):m.normalize_geosinpad(raw,TODAY)
        with self.assertRaises(ValueError):m.normalize_geosinpad(source(feature(day='2026-12-22')),TODAY)

if __name__=='__main__':unittest.main()
