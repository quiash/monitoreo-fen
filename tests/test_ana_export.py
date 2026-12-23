import datetime as dt
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import export_ana


class AnaExportTests(unittest.TestCase):
    def test_report_supersedes_older_catalog_without_losing_ficha_fields(self):
        today = dt.date(2026, 11, 25)
        ficha = dict.fromkeys(export_ana.FIELDS)
        ficha.update(IDE_INTERVENCION=3382, IDPC=18068, CODIGO='VILCAS-01',
                     DECRETO='DS 164', nombdep='Cajamarca', SECTOR='Vilcas',
                     META=.605, AVANCEKM=.01, VOLUMEN_M3=9464.45, AVANCEDESCOLMA=1,
                     ESTADO='En Ejecución', FEC_AVANCE='24/11/2026',
                     COSTO_DE_LA_ACTIVIDAD=444846.42)
        catalog = {'features': [{'attributes': ficha}]}
        report = {'id': '3382', 'code': 'VILCAS01', 'legal': 'DS164', 'period': '1',
                  'date': '2026-11-25', 'state': 'En Ejecucion',
                  'totals': {'META': .605, 'AVANCEKM': .12, 'VOLUMEN_M3': 9464.45,
                             'AVANCEDESCOLMA': 150}}
        with patch.object(export_ana, 'catalog_rows'):
            mismatch = export_ana.reconcile(catalog, None, [{**report, 'legal': 'DS165'}], set(), today)
            updated = export_ana.reconcile(catalog, None, [report], set(), today)
            still_updated = export_ana.reconcile(updated, catalog, [], set(), today)
            same_day = export_ana.reconcile(
                still_updated, None, [{**report, 'totals': {**report['totals'], 'AVANCEKM': .14}}],
                set(), today,
            )
        self.assertEqual(mismatch, catalog)
        self.assertEqual(still_updated, updated)
        row = same_day['features'][0]['attributes']
        self.assertEqual(row['AVANCEKM'], .14)
        self.assertEqual(row['FEC_AVANCE'], '25/11/2026')
        self.assertEqual(row['COSTO_DE_LA_ACTIVIDAD'], ficha['COSTO_DE_LA_ACTIVIDAD'])
        self.assertEqual(row['nombdep'], 'Cajamarca')  # Territorial correction is applied at export.

    def test_excludes_desestimados_without_losing_inventory(self):
        today = dt.date(2026, 12, 21)
        attrs = dict.fromkeys(export_ana.FIELDS)
        attrs.update(CODIGO='ABC', DECRETO='DS 164', nombdep='Lima', nombprov='Lima',
                     nombdistri='Lima', SECTOR='Sector', META=10, AVANCEKM=5,
                     VOLUMEN_M3=200, AVANCEDESCOLMA=100, ESTADO='En Ejecución',
                     FEC_AVANCE='20/12/2026', COSTO_DE_LA_ACTIVIDAD=1000)
        raw = {'features': [{'attributes': {**attrs, 'IDE_INTERVENCION': i, 'IDPC': i}}
                            for i in range(536)]}
        inventory = {(str(i), str(i)) for i in range(536)}
        excluded = raw['features'][0]['attributes']
        excluded.update(ESTADO='Desestimado', META=2, AVANCEKM=1,
                        VOLUMEN_M3=None, AVANCEDESCOLMA=None, COSTO_DE_LA_ACTIVIDAD=None)
        with patch.object(export_ana, 'ana_territory', return_value={}):
            rows, cut = export_ana.catalog_rows(raw, inventory, today)
        self.assertEqual(len(rows), 536)
        self.assertEqual(len(export_ana.included_rows(rows)), 535)
        self.assertEqual(sum(r['AVANCEKM'] for r in export_ana.included_rows(rows)), 2675)
        from tempfile import TemporaryDirectory
        from openpyxl import load_workbook
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            export_ana.details(rows, cut, out/'details.xlsx', 'ANA')
            export_ana.summary(rows, cut, out/'summary.xlsx', 'ANA')
            details = load_workbook(out/'details.xlsx')
            self.assertIn('1 DESESTIMADOS', details.active['A4'].value)
            self.assertEqual(details['Desestimados'].max_row, 2)
            summary = load_workbook(out/'summary.xlsx').active
            self.assertEqual(summary['R11'].value, 1)
            self.assertEqual(summary['S11'].value, 1)
            self.assertEqual(summary['T11'].value, 2)
            export_ana.final_summary(rows,cut,out/'final.xlsx','ANA')
            final = load_workbook(out/'final.xlsx').active
            self.assertEqual(final['E12'].value,535)
            self.assertEqual(final['F12'].value,5350)
            self.assertEqual(final['G12'].value,2675)
            self.assertEqual(summary['B11'].value, 535)
            self.assertEqual(summary['C11'].value, 2675)
            self.assertEqual(summary['D11'].value, 5350)

    def test_catalog_desestimado_survives_older_date_and_report(self):
        today = dt.date(2026, 12, 21)
        row = dict.fromkeys(export_ana.FIELDS)
        row.update(IDE_INTERVENCION=1, IDPC=1, CODIGO='ABC', DECRETO='DS 164',
                   ESTADO='Ejecutado', FEC_AVANCE='20/12/2026', META=5, AVANCEKM=5)
        old = {'features': [{'attributes': row}]}
        catalog = {'features': [{'attributes': {**row, 'ESTADO': 'Desestimado',
                                                'FEC_AVANCE': '19/12/2026'}}]}
        report = {'id':'1','code':'ABC','legal':'DS164','date':'2026-12-21',
                  'period':'1','state':'Ejecutado','totals':{'META':5,'AVANCEKM':5,
                  'VOLUMEN_M3':10,'AVANCEDESCOLMA':10}}
        with patch.object(export_ana, 'catalog_rows'):
            actual = export_ana.reconcile(old, catalog, [report], set(), today)
        self.assertEqual(actual['features'][0]['attributes']['ESTADO'], 'Desestimado')

