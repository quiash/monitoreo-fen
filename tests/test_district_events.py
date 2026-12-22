from pathlib import Path
import sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import refresh_data as m

class DistrictTests(unittest.TestCase):
 def test_public(self):
    html='<tr><td>123456</td><td>Evento</td><td>Lluvias</td><td>Lima / Lima / Lima</td><td>21/12/2026</td></tr>'
    self.assertEqual(list(m.public_events(html,'2026-12-22'))[0]['ubigeo'],'150101')
    self.assertFalse(list(m.public_events(html,'2026-12-19')))
 def test_document(self):
    doc=dict(id='abc',title='REPORTE PRELIMINAR 22/12/2026 LLUVIAS INTENSAS EN EL DISTRITO DE CHIMBOTE – ÁNCASH',pdfUrl='https://portal.indeci.gob.pe/a.pdf',publishedDate='2026-12-22',textGzip=m.pack('I. HECHOS: El 19 de diciembre de 2026 en el distrito de Chimbote'))
    self.assertEqual(m.pdf_event(doc,'2026-12-22')['date'],'2026-12-19')
    self.assertIsNone(m.pdf_event(dict(doc,sinpadCandidates=['123456','234567']),'2026-12-22'))
    table=m.pack('I. HECHOS: Fecha de la ocurrencia Hora Descripción 18/12/2026 18:15 en el distrito de Chimbote')
    self.assertEqual(m.pdf_event(dict(doc,textGzip=table),'2026-12-22')['date'],'2026-12-18')
