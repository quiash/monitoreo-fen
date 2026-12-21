import copy, importlib.util, json, unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('refresh',Path(__file__).resolve().parents[1]/'tools/refresh_data.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

HTML="""<h3><a href="https://portal.indeci.gob.pe/emergencias/header/">REPORTE PRELIMINAR 12/11/2026</a></h3>
<article><h3><a href="https://portal.indeci.gob.pe/emergencias/test/">REPORTE COMPLEMENTARIO N.º 1 – 12/11/2026 LLUVIAS</a></h3><a class="btn-download" href="https://portal.indeci.gob.pe/wp-content/uploads/test.pdf">DESCARGAR</a></article>"""

class IndeciTests(unittest.TestCase):
    def test_article_scoping_and_publication_date(self):
        rows=m.parse_indeci_reports(HTML,'2026-11-12')
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['publishedDate'],'2026-11-12')
        self.assertNotIn('coords',rows[0]);self.assertNotIn('occurred',rows[0])

    def test_untrusted_pdf_and_future_publication_rejected(self):
        for html in [HTML.replace('https://portal.indeci.gob.pe/wp-content/uploads/test.pdf','https://example.org/test.pdf'),HTML.replace('12/11/2026','13/11/2026')]:
            with self.assertRaises(ValueError):m.parse_indeci_reports(html,'2026-11-12')

    def test_portal_success_does_not_advance_map_cut_or_duplicate_events(self):
        data={'meta':{'coenDate':'2026-11-09'},'events':[{'id':'existing','metrics':[1]}]}
        old=copy.deepcopy(data)
        with patch.object(m,'update_coen_api',side_effect=OSError('DNS')),patch.object(m,'fetch',side_effect=lambda url,**kw: b'%PDF-invalid' if url.endswith('.pdf') else HTML.encode()):
            result=m.update_coen(data,'2026-11-12')
        self.assertTrue(result['partial']);self.assertEqual(result['apiState'],'error')
        self.assertEqual(result['portalState'],'ok');self.assertEqual(data['events'],old['events'])
        self.assertEqual(data['meta']['coenDate'],'2026-11-09')
        self.assertEqual(len(data['coenDocuments']['reports']),1)
        self.assertIn('downloadError',data['coenDocuments']['reports'][0])

    def test_both_fail_preserves_history(self):
        data={'meta':{'coenDate':'2026-11-09'},'events':[]};old=copy.deepcopy(data)
        with patch.object(m,'fetch',side_effect=OSError('offline')):
            with self.assertRaises(ValueError):m.update_coen(data,'2026-11-12')
        self.assertEqual(data,old)

    def test_same_day_backup_restores_api(self):
        data={'meta':{'coenDate':'2026-11-09'},'events':[], 'coenSnapshots':{}}
        raw={'type':'FeatureCollection','features':[{'properties':{'id':1,'Fecha de ocurrencia':'2026-11-12T10:00:00'},'geometry':None}]}
        envelope={'schema':'fen-coen-sources/v1','date':'2026-11-12','data':m.pack({'api':raw})}
        def fetch(url,**kwargs):
            if url==m.COEN_BACKUP: return json.dumps(envelope).encode()
            raise OSError('DNS')
        with patch.dict(m.os.environ,{'GITHUB_ACTIONS':'true'}),patch.object(m,'fetch',side_effect=fetch):
            self.assertEqual(m.read_coen_backup('2026-11-13'),{})
            result=m.update_coen_api(data,'2026-11-12')
        self.assertEqual(result['apiTransport'],'backup')
        self.assertEqual(data['meta']['coenDate'],'2026-11-12')
        self.assertEqual(len(data['events']),1)

    def test_valid_portal_page_preserved_when_other_pages_fail(self):
        data={}
        def fetch(url,**kwargs):
            if url==m.INDECI_REPORTS: return HTML.encode()
            raise OSError('offline')
        with patch.object(m,'fetch',side_effect=fetch):
            result=m.update_indeci_reports(data,'2026-11-12')
        self.assertEqual(result['portalReports'],1)
        self.assertEqual(set(result['portalPageErrors']),{'2','3'})

if __name__=='__main__':unittest.main()
