"""Refresh public FEN sources without replacing validated history on source failure."""
from __future__ import annotations
import io
from html.parser import HTMLParser
import argparse, base64, concurrent.futures, copy, datetime as dt, gzip, hashlib, json, math, os, re, time, unicodedata
from pathlib import Path
from urllib.parse import urlencode, urlparse, parse_qs, quote
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
LIMA = ZoneInfo('America/Lima')
ANA = 'https://snirh.ana.gob.pe/apiIntervencion/api/Reporte/datos/'
ANA_CATALOG = 'https://snirhgeo.ana.gob.pe/server/rest/services/PC_Priorizados_2026/Puntos_Criticos_Final_Priorizados_2026_Automatizado/FeatureServer/0/query'
ANA_BACKUP = 'https://raw.githubusercontent.com/quiash/monitoreo-fen/ana-source-cache/ana-sources.json'
ANA_CATALOG_QUERY = ANA_CATALOG + '?' + urlencode({'where':'1=1', 'outFields':'*', 'returnGeometry':'false', 'f':'json'})
COEN = 'https://coen.indeci.gob.pe/api/v2/mer/emergencies/geojson-last-emergencies?daysAgo=30'
COEN_BACKUP = 'https://raw.githubusercontent.com/quiash/monitoreo-fen/coen-source-cache/coen-sources.json'
GEOSINPAD = 'https://geosinpad.indeci.gob.pe/indeci/rest/services/Emergencias/EMERGENCIAS_SINPAD/MapServer/0/query'
GEOSINPAD_START = '2026-10-01'
GEOSINPAD_FIELDS = ('OBJECTID','IDE_SINPAD','FECHA','COD_UBIGEO','DEPARTAMENTO','PROVINCIA','DISTRITO','FENOMENO','DES_GRUPAL_FENOMENO','SAFECTA','SDAMNI','SFALLE','SLESI','SDESA','SAFECTAVIVI','SINHABIVIVI','SDESTRUVIVI','SCCEE_AFECTA','SAFECTA_SALUD','SCARRE_AFECTA','SAREACULTI_AFECTA','SAREACULTI_PERDIDO')

RAIN_PAGE = 'https://www.senamhi.gob.pe/mapas/mapa-monitoreo-meteo/monitoreo-precipitacion.php'
WFS = 'https://idesep.senamhi.gob.pe/geoserver/monitoreo_meteorologico/ows'
WCS = 'https://idesep.senamhi.gob.pe/geoserver/monitoreo_meteorologico/wcs'
HYDRO = 'https://www.senamhi.gob.pe/mapas/mapa-monitoreohidro/include/mnt-grafica-new.php'


def dumps(obj): return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
def pack(obj): return base64.b64encode(gzip.compress(dumps(obj).encode(), mtime=0)).decode()
def unpack(value): return json.loads(gzip.decompress(base64.b64decode(value)))
def number(value):
    if isinstance(value, bool) or value is None or value == '': return None
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError): return None

def norm(value):
    return re.sub('[^A-Z0-9]', '', unicodedata.normalize('NFKD', str(value or '')).encode('ascii', 'ignore').decode().upper())
def code(value):
    # Catalog fichas include a descriptive prefix absent from the report API.
    value = norm(value)
    match = re.search(r'\d{4}20\d{2}ANA.*', value)
    return match[0] if match else value

BRIDGE_ORIGIN = 'https://fen-senamhi-bridge.cierna-estocastico.chatgpt.site'

class NoBridgeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def bridge_request(url, form=None):
    token=os.environ.get('SENAMHI_BRIDGE_TOKEN','').strip()
    if not token:return None
    parsed=urlparse(url);path=None
    if url==RAIN_PAGE:path='/v1/rain/page'
    elif url==ANA_CATALOG_QUERY:path='/v1/ana/catalog'
    elif url==ANA+'avancediario':path='/v1/ana/reports/daily'
    elif url==ANA+'general':path='/v1/ana/reports/general'
    elif url==HYDRO:path='/v1/hydro/daily'
    elif url=='https://www.senamhi.gob.pe/mapas/mapa-monitoreohidro/js/mnt-grafica-new.js':path='/v1/hydro/preflight'
    elif parsed.scheme=='https' and parsed.hostname=='idesep.senamhi.gob.pe':
        params=parse_qs(parsed.query)
        if parsed.path=='/geoserver/monitoreo_meteorologico/ows':
            match=re.fullmatch(r'monitoreo_meteorologico:prec_([1-9]|1[0-5])_all_points',params.get('typeName',[''])[0])
            if match:path='/v1/rain/stations?rank='+match[1]
        elif parsed.path=='/geoserver/monitoreo_meteorologico/wcs':
            match=re.fullmatch(r'monitoreo_meteorologico__prec_([1-9]|1[0-5])',params.get('coverageId',[''])[0])
            if match:path='/v1/rain/surface?rank='+match[1]
    if path is None:
        if parsed.hostname in ['www.senamhi.gob.pe','idesep.senamhi.gob.pe']:raise ValueError('Consulta SENAMHI no admitida por el conector')
        return None
    return Request(BRIDGE_ORIGIN+path,data=urlencode(form).encode() if form is not None else None,headers={'OAI-Sites-Authorization':'Bearer '+token,'User-Agent':'MonitoreoFEN/1.0','Accept':'*/*'})

def fetch(url, form=None, timeout=45, retries=3, *, direct=False):
    proxied=None if direct else bridge_request(url,form)
    req=proxied or Request(url,data=urlencode(form).encode() if form is not None else None,headers={'User-Agent':'MonitoreoFEN/1.0 (+https://github.com/quiash/monitoreo-fen)','Accept':'*/*'})
    # Refuse redirects before a private credential can be forwarded to another host.
    open_request=build_opener(NoBridgeRedirect()).open if proxied else urlopen
    for attempt in range(retries):
        try:
            with open_request(req, timeout=max(timeout,70) if proxied else timeout) as response:
                content = response.read(60_000_001)
            if len(content) > 60_000_000: raise ValueError('Respuesta demasiado grande')
            return content
        except Exception:
            if attempt == retries-1: raise
            time.sleep(2 ** attempt)

def get_json(url): return json.loads(fetch(url))


def fetch_ana_report(dataset):
    url = ANA + dataset
    if bridge_request(url) is not None:
        try:
            raw = json.loads(fetch(url, retries=1))
            report_rows(raw)
            return raw
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            print(f'ANA {dataset}: conector sin respuesta válida ({exc}); consulta directa.', flush=True)
        return json.loads(fetch(url, timeout=65, retries=2, direct=True))
    return get_json(url)
def report_rows(raw):
    if raw.get('success') is not True: raise ValueError('ANA no confirmó éxito')
    table = raw['data'][0]
    rows = table['filas']
    if not rows or len(rows) != table['totalFilas']: raise ValueError('Reporte ANA incompleto')
    return rows

def merge_patch(target, patch):
    if not isinstance(patch, dict): return copy.deepcopy(patch)
    result = copy.deepcopy(target) if isinstance(target, dict) else {}
    for key, value in patch.items(): result[key] = merge_patch(result.get(key), value)
    return result

def difference(old, new):
    if isinstance(old, dict) and isinstance(new, dict):
        # Updaters preserve historical keys. Deletion is deliberately unsupported.
        return {key: difference(old.get(key), value) for key, value in new.items() if key not in old or value != old[key]}
    return new

def hydrate(base, patch):
    data = merge_patch(base, patch)
    original = {point['id']: point for point in base['ana']}
    for point in data['ana']:
        old = original.get(point['id'])
        if old:
            point['history'] = {**old.get('history', {}), base['meta']['anaDate']: old['current'], base['meta']['anaPreviousDate']: old['previous'], **point.get('history', {})}
    return data

def load_base(root=ROOT):
    manifest = json.loads((root/'data/manifest.json').read_text())
    payload = ''.join((root/name).read_text() for name in manifest['parts'])
    if hashlib.sha256(payload.encode()).hexdigest() != manifest['payloadSha256']: raise ValueError('Checksum de base incorrecto')
    return unpack(payload)

def load_live(root=ROOT):
    path = root/'data/live.json'
    if not path.exists(): return {}
    obj = json.loads(path.read_text())
    if obj.get('schema') != 'fen-live/v1': raise ValueError('Formato de actualización incorrecto')
    return unpack(obj['data'])

INDECI_REPORTS = 'https://portal.indeci.gob.pe/informe/reportes-preliminares-complementarios-emergencias/'


class IndeciReportParser(HTMLParser):
    """Only article headings and their own download link; exclude header carousels."""
    def __init__(self):
        super().__init__(); self.rows=[]; self.article=None; self.heading=False
    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs)
        if tag=='article': self.article={'title':'', 'pageUrl':'', 'pdfUrl':''}
        if self.article is None: return
        if tag=='h3': self.heading=True
        if tag=='a':
            if self.heading: self.article['pageUrl']=attrs.get('href','')
            if 'btn-download' in attrs.get('class','').split(): self.article['pdfUrl']=attrs.get('href','')
    def handle_data(self, value):
        if self.article is not None and self.heading: self.article['title']+=value
    def handle_endtag(self, tag):
        if tag=='h3': self.heading=False
        if tag=='article' and self.article is not None:
            self.rows.append(self.article); self.article=None; self.heading=False


def official_report_url(url, pdf=False):
    p=urlparse(url)
    return p.scheme=='https' and p.hostname=='portal.indeci.gob.pe' and not p.username and not p.password and (p.path.lower().endswith('.pdf') if pdf else p.path.startswith('/emergencias/'))


def parse_indeci_reports(html, today):
    parser=IndeciReportParser(); parser.feed(html)
    rows=[]
    for row in parser.rows:
        title=' '.join(row['title'].split())
        if not re.match(r'^(REPORTE (COMPLEMENTARIO|PRELIMINAR)|INFORME DE EMERGENCIA)',title,re.I): continue
        match=re.search(r'(?<![0-9])([0-9]{1,2})/([0-9]{1,2})/(20[0-9]{2})(?![0-9])', title)
        if not match or not official_report_url(row['pageUrl']) or not official_report_url(row['pdfUrl'],True): continue
        day=dt.date(int(match[3]),int(match[2]),int(match[1])).isoformat()
        if day>today: continue
        rows.append({**row,'title':title,'publishedDate':day,'id':hashlib.sha256(row['pageUrl'].encode()).hexdigest()[:24]})
    if not rows: raise ValueError('Portal INDECI sin reportes reconocidos; historial conservado')
    return rows


def read_coen_backup(today):
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return {}
    try:
        envelope = json.loads(fetch(COEN_BACKUP, timeout=12, retries=1))
        if envelope.get('schema') != 'fen-coen-sources/v1' or envelope.get('date') != today:
            return {}
        return unpack(envelope['data'])
    except Exception as exc:
        print(f'COEN: respaldo no disponible ({exc}).', flush=True)
        return {}


def update_indeci_reports(data, today):
    previous=data.get('coenDocuments',{})
    existing={row['id']:copy.deepcopy(row) for row in previous.get('reports',[])}
    found={}; pages=0; page_errors={}; transports=set(); backup=None
    # Bounded rolling window. Historical entries are retained, even when no longer listed.
    for page in range(1,4):
        url=INDECI_REPORTS if page==1 else INDECI_REPORTS+'page/'+str(page)+'/'
        try:
            rows=parse_indeci_reports(fetch(url,timeout=15,retries=1).decode('utf-8'),today)
            transports.add('direct')
        except Exception as exc:
            if backup is None: backup=read_coen_backup(today)
            try:
                rows=parse_indeci_reports(backup['portal'][str(page)],today)
                transports.add('backup')
            except Exception:
                page_errors[str(page)]=str(exc)
                continue
        found.update({row['id']:row for row in rows}); pages+=1
    if not found: raise ValueError('Portal INDECI sin reportes reconocidos: '+dumps(page_errors))
    for ident,row in found.items():
        old=existing.get(ident,{})
        if old and old.get('pdfUrl')!=row['pdfUrl']:
            row['previousDocuments']=old.get('previousDocuments',[])+[{k:old[k] for k in ['pdfUrl','pdfSha256','downloadedAt'] if k in old}]
        else: row={**old,**row}
        row.update(lastSeen=today,state='pendiente_revision')
        existing[ident]=row
    pending=[r for r in sorted(existing.values(),key=lambda r:(r['publishedDate'],r['id']),reverse=True) if not r.get('pdfSha256')][:6]
    def download(row):
        try:
            raw=fetch(quote(row['pdfUrl'],safe=':/%?=&'),timeout=15,retries=1)
            if not raw.startswith(b'%PDF-'): raise ValueError('Documento no es PDF')
            result={'pdfSha256':hashlib.sha256(raw).hexdigest(),'pdfBytes':len(raw),'downloadedAt':today,'downloadError':None}
            from pypdf import PdfReader
            reader=PdfReader(io.BytesIO(raw))
            text='\n'.join(page.extract_text() or '' for page in reader.pages[:8])
            result.update(textGzip=pack(text),textPages=min(8,len(reader.pages)),pdfPages=len(reader.pages))
            # A code found in a document remains a candidate until the event is reconciled.
            result['sinpadCandidates']=sorted(set(re.findall(r'SINPAD\s*(?:N[.°ºoO]*\s*)?[:#-]?\s*([0-9]{5,10})',text,re.I)))
            return row['id'],result
        except Exception as exc: return row['id'],{'downloadError':str(exc)[:250]}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for ident,result in pool.map(download,pending): existing[ident].update(result)
    reports=sorted(existing.values(),key=lambda r:(r['publishedDate'],r['id']),reverse=True)
    data['coenDocuments']={'sourceUrl':INDECI_REPORTS,'queriedAt':today,'latestPublication':max(r['publishedDate'] for r in found.values()),'pagesChecked':pages,'reports':reports,'coverage':'Últimas tres páginas por consulta; archivo acumulativo de documentos, sin equivalencia con emergencias únicas.'}
    return {'portalCut':today,'portalLatestPublication':data['coenDocuments']['latestPublication'],'portalReports':len(reports),'portalPdfDownloaded':sum(bool(r.get('pdfSha256')) for r in reports),'portalUrl':INDECI_REPORTS,'portalTransport':'+'.join(sorted(transports)),
            'portalPageErrors':page_errors}



def fetch_geosinpad(today, *, direct=False):
    """Get an exact inventory and paged point features; fail closed on missing rows."""
    end=(dt.date.fromisoformat(today)+dt.timedelta(days=1)).isoformat()
    where=f"FECHA >= DATE '{GEOSINPAD_START}' AND FECHA < DATE '{end}'"
    def request(params):
        raw=json.loads(fetch(GEOSINPAD+'?'+urlencode({'f':'json',**params}),timeout=25,retries=1,direct=direct))
        if raw.get('error') or raw.get('exceededTransferLimit'): raise ValueError('GeoSINPAD: consulta incompleta o error')
        return raw
    ids=request({'where':where,'returnIdsOnly':'true'}).get('objectIds')
    if not isinstance(ids,list) or not ids or len(set(ids))!=len(ids): raise ValueError('GeoSINPAD: inventario vacío o no válido')
    if len(ids)>100000: raise ValueError('GeoSINPAD: inventario supera límite de validación')
    rows=[]
    for pos in range(0,len(ids),500):
        batch=ids[pos:pos+500]
        page=request({'objectIds':','.join(map(str,batch)),'outFields':','.join(GEOSINPAD_FIELDS),'returnGeometry':'true','outSR':4326})
        features=page.get('features',[])
        if len(features)!=len(batch) or {x['attributes']['OBJECTID'] for x in features}!=set(batch):
            raise ValueError('GeoSINPAD: IDs incompletos o duplicados en bloque')
        rows.extend(features)
    raw={'start':GEOSINPAD_START,'date':today,'features':rows,'objectIds':ids}
    normalize_geosinpad(raw,today)
    return raw


def normalize_geosinpad(raw, today):
    """Keep one record per official point OBJECTID; no synthetic dates, IDs or locations."""
    if raw.get('start')!=GEOSINPAD_START or raw.get('date')!=today: raise ValueError('GeoSINPAD: periodo de captura incorrecto')
    rows=raw.get('features'); ids=raw.get('objectIds')
    if not isinstance(rows,list) or not rows or not isinstance(ids,list) or len(rows)!=len(ids) or len(set(ids))!=len(ids):
        raise ValueError('GeoSINPAD: captura vacía o incompleta')
    expected=set(ids); observed=set(); records=[]
    metrics={'SAFECTA':'personas_afectadas','SDAMNI':'personas_damnificadas','SFALLE':'personas_fallecidas','SLESI':'personas_lesionadas','SDESA':'personas_desaparecidas','SAFECTAVIVI':'viviendas_afectadas','SINHABIVIVI':'viviendas_inhabitables','SDESTRUVIVI':'viviendas_destruidas','SCCEE_AFECTA':'centros_educativos_afectados','SAFECTA_SALUD':'establecimientos_salud_afectados','SCARRE_AFECTA':'carretera_afectada','SAREACULTI_AFECTA':'area_cultivo_afectada','SAREACULTI_PERDIDO':'area_cultivo_perdida'}
    for feature in rows:
        attrs=feature['attributes']; oid=attrs['OBJECTID']; code=attrs.get('IDE_SINPAD')
        if oid in observed or oid not in expected or code is None: raise ValueError('GeoSINPAD: identidad inválida')
        observed.add(oid)
        ms=attrs.get('FECHA')
        if not isinstance(ms,(int,float)) or not math.isfinite(ms): raise ValueError('GeoSINPAD: fecha sin valor')
        # ArcGIS Date values are UTC milliseconds; retain the published calendar date,
        # without inventing a time of occurrence or shifting nominal midnight.
        day=dt.datetime.fromtimestamp(ms/1000,dt.timezone.utc).date().isoformat()
        if day<GEOSINPAD_START or day>today: raise ValueError('GeoSINPAD: fecha fuera del periodo')
        g=feature.get('geometry') or {}; x,y=g.get('x'),g.get('y')
        coords=[y,x] if all(isinstance(v,(int,float)) and math.isfinite(v) for v in (x,y)) and -90<=y<=90 and -180<=x<=180 and (x or y) else None
        values=[]
        for field,label in metrics.items():
            val=number(attrs.get(field))
            if val is not None and val>=0:
                values.append({'indicador':label,'valor_propuesto':val,'unidad':''})
        sinpad=str(int(code)) if isinstance(code,(int,float)) and float(code).is_integer() else str(code)
        url=GEOSINPAD+'?'+urlencode({'objectIds':str(oid),'outFields':'*','returnGeometry':'true','f':'pjson'})
        records.append({'id':'sinpad-'+str(oid),'source':'geosinpad','sinpad':sinpad,'report':'','type':'reporte_emergencia',
          'state':'registro_geosinpad','department':str(attrs.get('DEPARTAMENTO') or ''),'province':str(attrs.get('PROVINCIA') or ''),
          'district':str(attrs.get('DISTRITO') or ''),'ubigeo':str(attrs.get('COD_UBIGEO') or ''),'hazard':str(attrs.get('FENOMENO') or 'Sin peligro consignado'),
          'hazardGroup':str(attrs.get('DES_GRUPAL_FENOMENO') or ''),'date':day,'dateSource':'GeoSINPAD','occurred':day,'originalDate':day,
          'coords':coords,'url':url,'metrics':values,'exposure':[],'duplicateCandidate':False,'note':'Registro geográfico oficial SINPAD; no equivale a un reporte documental COEN.'})
    if observed!=set(ids): raise ValueError('GeoSINPAD: inventario no conciliado')
    return sorted(records,key=lambda r:(r['date'],r['id']))


def update_geosinpad_api(data,today):
    transport='direct'
    try:
        raw=fetch_geosinpad(today)
        records=normalize_geosinpad(raw,today)
    except Exception as exc:
        raw=read_coen_backup(today).get('geosinpad')
        if raw is None: raise ValueError(f'GeoSINPAD: {exc}; sin respaldo válido del día') from exc
        records=normalize_geosinpad(raw,today); transport='backup'
    cut=max(r['date'] for r in records)
    if cut < data['meta'].get('geoSinpadDate',''): raise ValueError('GeoSINPAD: corte anterior al último válido')
    data['geoSinpadEvents']=records
    data['geoSinpadSnapshot']={'queriedAt':today,'sourceUrl':GEOSINPAD,'originalGzip':pack(raw)}
    data['meta'].update(geoSinpadDate=cut,geoSinpadStart=GEOSINPAD_START,geoSinpadQueryDate=today)
    return {'source':'geosinpad','cut':cut,'latestObservation':cut,'queryDate':today,'url':GEOSINPAD,'records':len(records),
            'uniqueSinpad':len({r['sinpad'] for r in records}),'missingCoordinates':sum(not r['coords'] for r in records),'apiTransport':transport}


SINPAD_PUBLIC='https://sinpad2.indeci.gob.pe/sinpad2/faces/public/listSinpadEnviadosPubli.xhtml'
DISTRICTS=json.loads((ROOT/'tools/districts.json').read_text(encoding='utf8'))['districts']
DISTRICT_KEYS={tuple(map(norm,v[:3])):key for key,v in DISTRICTS.items()}

def district_event(key,day,hazard,code_,source,url,ident):
    dep,prov,dist,lat,lon=DISTRICTS[key]
    return dict(id=ident,source=source,sinpad=code_,report='',type='reporte_emergencia',
        state='referencia_distrital',department=dep,province=prov,district=dist,ubigeo=key,
        hazard=hazard,hazardGroup='',date=day,dateSource=source,occurred=day,originalDate=day,
        coords=[lat,lon],approximate=True,url=url,metrics=[],exposure=[],duplicateCandidate=False,
        note='Referencia distrital aproximada. No utilizar para distancias.')

class PublicRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows=[]; self.row=None; self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=='tr': self.row=[]
        if tag=='td' and self.row is not None:self.cell=[]
        if tag=='br' and self.cell is not None:self.cell.append('/')
    def handle_data(self,value):
        if self.cell is not None:self.cell.append(value)
    def handle_endtag(self,tag):
        if tag=='td' and self.cell is not None:
            self.row.append(' '.join(' '.join(self.cell).split())); self.cell=None
        if tag=='tr' and self.row is not None:
            self.rows.append(self.row);self.row=None

def public_events(html,today):
    parser=PublicRows();parser.feed(html)
    for row in parser.rows:
        for i,cell in enumerate(row):
            if not re.fullmatch(r'\d{5,10}',cell) or len(row)<i+5:continue
            key=DISTRICT_KEYS.get(tuple(map(norm,row[i+3].split('/'))))
            stamp=re.search(r'\b(\d{1,2}/\d{1,2}/20\d\d)\b',row[i+4])
            if not key or not stamp:continue
            try:day=dt.datetime.strptime(stamp[1],'%d/%m/%Y').date().isoformat()
            except ValueError:continue
            if GEOSINPAD_START<=day<=today and row[i+2]:
                yield district_event(key,day,row[i+2],cell,'SINPAD',SINPAD_PUBLIC,'public-'+cell)
                break

MONTHS='ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE'.split()

def pdf_event(doc,today):
    if not doc.get('textGzip') or not official_report_url(doc['pdfUrl'],True):return
    body=' '.join(unpack(doc['textGzip']).upper().split()).replace('SETIEMBRE','SEPTIEMBRE')
    words=' '.join(re.sub(r'[^A-Z0-9 ]',' ',unicodedata.normalize('NFKD',body).encode('ascii','ignore').decode()).split())
    start=re.search(r'\bHECHOS\b',words)
    narrative=words[start.end():start.end()+1200] if start else words[:1200]
    when=re.search(r'\bEL (\d{1,2}) DE ([A-Z]+) DEL? (20\d\d)\b',narrative[:240])
    numeric=re.search(r'\bEL (\d{1,2}) (\d{1,2}) (20\d\d)\b',narrative[:240])
    table=re.search(r'\bHECHOS\s*:\s*FECHA\b[^0-9]{1,100}?(\d{1,2})/(\d{1,2})/(20\d\d)\s+\d{1,2}:\d{2}',body)
    if table:
        day=dt.date(int(table[3]),int(table[2]),int(table[1])).isoformat()
    elif when and when[2] in MONTHS:
        day=dt.date(int(when[3]),MONTHS.index(when[2])+1,int(when[1])).isoformat()
    elif numeric:
        day=dt.date(int(numeric[3]),int(numeric[2]),int(numeric[1])).isoformat()
    else:return
    if not GEOSINPAD_START<=day<=doc['publishedDate']<=today:return
    title=' '.join(doc['title'].upper().split())
    hazard=None
    for label in ['LLUVIAS INTENSAS','INUNDACIÓN','DESBORDE','HUAICO','HUAYCO','DESLIZAMIENTO','DERRUMBE','INCENDIO FORESTAL','INCENDIO URBANO','INCENDIO INDUSTRIAL','INCENDIO ESTRUCTURAL','VIENTOS FUERTES','GRANIZADA','NEVADA','HELADA','SISMO','EROSIÓN FLUVIAL','TORMENTA ELÉCTRICA','OLEAJES ANÓMALOS']:
        if norm(label) in norm(title+' '+body[:240]):
            hazard=label;break
    if not hazard:return
    if 'DISTRITOS DE' in narrative or narrative.count('DISTRITO DE ')>1:return
    loc=norm(narrative)
    keys=[k for (d,p,t),k in DISTRICT_KEYS.items() if 'DISTRITODE'+t+'PROVINCIADE'+p in loc and d in norm(title+' '+body[:500])]
    if not keys:
        match=re.search(r'\bEN EL DISTRITO DE (.+?)\s*[-–—]\s*([A-ZÁÉÍÓÚÑÜ ]+)$',title)
        if not match:return
        dep,dist=norm(match[2]),norm(match[1])
        keys=[k for (d,p,t),k in DISTRICT_KEYS.items() if d==dep and t==dist and 'DISTRITODE'+dist in loc]
    if len(keys)!=1:return
    key=keys[0]
    codes=doc.get('sinpadCandidates',[])
    if len(codes)>1:return
    code_=codes[0] if codes else ''
    return district_event(key,day,hazard,code_,'INDECI PDF',doc['pdfUrl'],'pdf-'+doc['id'])

def fallback_events(data,today,errors):
    old=data.get('geoSinpadEvents',[])
    records=[r for r in old if not r.get('approximate')]
    codes={r['sinpad'] for r in records if r['sinpad']}
    signature=lambda r:(r['date'],str(r['ubigeo']).zfill(6),norm(r['hazard']))
    seen={signature(r) for r in records}
    try:
        direct=list(public_events(fetch(SINPAD_PUBLIC,timeout=15,retries=1).decode('utf8'),today))
        if not direct:errors['sinpad']='Sin filas públicas verificables en el listado inicial'
    except Exception as exc:
        errors['sinpad']=str(exc);direct=[]
    docs=[]
    for doc in data.get('coenDocuments',{}).get('reports',[]):
        try:event=pdf_event(doc,today)
        except Exception:continue
        if event:docs.append(event)
    prior=[r for r in old if r.get('approximate')]
    for r in direct+[x for x in prior if x['source']=='SINPAD']+docs+prior:
        sig=signature(r)
        if r['sinpad'] in codes or (not r['sinpad'] and sig in seen):continue
        if r['sinpad'] and sig in seen and any(not x['sinpad'] and signature(x)==sig for x in records):continue
        records.append(r);seen.add(sig)
        if r['sinpad']:codes.add(r['sinpad'])
    if not records:return
    records.sort(key=lambda r:(r['date'],r['id']))
    data['geoSinpadEvents']=records
    cut=records[-1]['date']
    data['meta'].update(geoSinpadDate=cut,geoSinpadStart=records[0]['date'],geoSinpadPartial=True)
    return dict(source='geosinpad',cut=cut,latestObservation=cut,records=len(records),
        approximate=sum(bool(r.get('approximate')) for r in records),publicRows=len(direct),
        pdfMatched=len(docs),url=GEOSINPAD,apiTransport='partial',missingCoordinates=sum(not r['coords'] for r in records))


def update_geosinpad(data,today):

    errors={}; api=None; portal=None
    candidate=copy.deepcopy(data)
    try:
        api=update_geosinpad_api(candidate,today)
        data.clear();data.update(candidate)
    except Exception as exc: errors['api']=str(exc)
    candidate=copy.deepcopy(data)
    try:
        portal=update_indeci_reports(candidate,today)
        data.clear();data.update(candidate)
    except Exception as exc: errors['portal']=str(exc)
    fallback=None
    if api:
        data['meta']['geoSinpadPartial']=False
        api.update(approximate=0,publicRows=0,pdfMatched=0)
    else:
        fallback=fallback_events(data,today,errors)
    if not (api or portal or fallback): raise ValueError('GeoSINPAD: '+dumps(errors))
    result=api or fallback or {'source':'geosinpad','cut':data['meta'].get('geoSinpadDate'),'records':len(data.get('geoSinpadEvents',[])),'url':GEOSINPAD}
    portal_partial=bool(portal and portal.get('portalPageErrors'))
    return {**result,**(portal or {}),'partial':bool(errors) or portal_partial,'apiState':'ok' if api else 'error',
            'portalState':('partial' if portal_partial else 'ok') if portal else 'error','sourceErrors':errors}


def update_coen(data, today):
    # Independent candidates keep API events and documentary evidence separate.
    errors={}; api=None; portal=None
    candidate=copy.deepcopy(data)
    try:
        api=update_coen_api(candidate,today)
        data.clear(); data.update(candidate)
    except Exception as exc: errors['api']=str(exc)
    candidate=copy.deepcopy(data)
    try:
        portal=update_indeci_reports(candidate,today)
        data.clear(); data.update(candidate)
    except Exception as exc: errors['portal']=str(exc)
    if api is None and portal is None: raise ValueError('COEN: '+dumps(errors))
    result=api or {'cut':data['meta']['coenDate'],'records':len(data.get('events',[])),'url':COEN}
    portal_partial=bool(portal and portal.get('portalPageErrors'))
    return {**result,**(portal or {}),'partial':bool(errors) or portal_partial,'apiState':'ok' if api else 'error','portalState':('partial' if portal_partial else 'ok') if portal else 'error','sourceErrors':errors}


def validate_coen_geojson(raw, today):
    if raw.get('type') != 'FeatureCollection' or not raw.get('features'): raise ValueError('COEN vacío o sin GeoJSON válido')
    for feature in raw['features']:
        p=feature['properties']; ident=str(p['id'])
        occurred=p.get('Fecha de ocurrencia') or p.get('Fecha de registro')
        if not occurred or not re.match(r'^20\d\d-\d\d-\d\dT', occurred): raise ValueError('Fecha COEN no reconocida')
        if occurred[:10]>today: raise ValueError('Fecha futura COEN')


def update_coen_api(data, today):
    transport='direct'
    try:
        raw=json.loads(fetch(COEN, timeout=20, retries=2))
        validate_coen_geojson(raw,today)
    except Exception as exc:
        raw=read_coen_backup(today).get('api')
        if raw is None: raise ValueError(f'COEN API: {exc}; sin respaldo válido del día') from exc
        validate_coen_geojson(raw,today)
        transport='backup'
    existing = {str(row['id']): row for row in data['events']}
    changed = 0
    for feature in raw['features']:
        p = feature['properties']; ident = str(p['id'])
        occurred = p.get('Fecha de ocurrencia') or p.get('Fecha de registro')
        if not occurred or not re.match(r'^20\d\d-\d\d-\d\dT', occurred): raise ValueError('Fecha COEN no reconocida')
        url = p.get('document') or ''
        old = existing.get(ident)
        coords = (feature.get('geometry') or {}).get('coordinates')
        coords = [coords[1], coords[0]] if coords and len(coords) >= 2 and -90 <= coords[1] <= 90 and -180 <= coords[0] <= 180 else None
        record = dict(old) if old else {'id': ident, 'state': 'propuesta_revisar', 'type': 'reporte_emergencia', 'report': '', 'sinpad': '', 'note': '', 'metrics': [], 'exposure': [], 'duplicateCandidate': False}
        if old and old.get('url') != url:
            record.update(state='propuesta_revisar', metrics=[], exposure=[], report='', sinpad='', note='Documento actualizado; pendiente de revisión.')
        record.update(department=p.get('Departamento') or '', province=p.get('Provincia') or '', district=p.get('Distrito') or '', hazard=p.get('Tipo de peligro') or '', originalDate=occurred, coords=coords, url=url, apiUpdated=p.get('Fecha de actualización') or '', lastSeenCut=today)
        if not old or old.get('dateSource') != 'PDF' or old.get('url') != url:
            record.update(date=occurred[:10], dateSource='API', occurred=occurred)
        if old != record:
            revisions = data.setdefault('eventRevisions', {}).setdefault(ident, [])
            if old and (not revisions or revisions[-1].get('record') != old): revisions.append({'cut': old.get('lastSeenCut', data['meta']['coenDate']), 'record': old})
            if revisions and revisions[-1].get('cut') == today: revisions[-1] = {'cut': today, 'record': record}
            else: revisions.append({'cut': today, 'record': record})
            changed += 1
        existing[ident] = record
    data['events'] = list(existing.values())
    data['coenSnapshots'][today] = raw
    data['meta']['coenDate'] = today
    data['meta']['coenCuts'] = sorted(data['coenSnapshots'])
    data['meta']['missingCoordinates'] = sum(not row.get('coords') for row in data['events'])
    return {'cut': today, 'records': len(raw['features']), 'changed': changed, 'latestObservation': max((row['properties'].get('Fecha de ocurrencia') or row['properties']['Fecha de registro']) for row in raw['features'])[:10], 'url': COEN, 'apiTransport':transport}


def update_ana_reports(data, today, *, snapshot=None):
    daily_raw = snapshot['daily'] if snapshot else fetch_ana_report('avancediario')
    daily = report_rows(daily_raw)
    general_raw = snapshot['general'] if snapshot else fetch_ana_report('general')
    general = report_rows(general_raw)
    grouped = {}; current = {}
    for index, row in enumerate(daily):
        if not row.get('CODIGO_INTERVENCION') or not row.get('FECHA_INTERVENCION'): raise ValueError('Diario ANA sin campos requeridos')
        grouped.setdefault(code(row['CODIGO_INTERVENCION']), []).append((index, row))
    for row in general: current.setdefault(code(row['CODIGO_INTERVENCION']), []).append(row)
    catalog = {}
    for point in data['ana']: catalog.setdefault(code(point['current']['CODIGO']), []).append(point)
    matched = current_legal = previous_only = updated = general_matched = 0; excluded = []; matched_dates = []
    export_totals = []
    fields = {'META':'META_KM','AVANCEKM':'TOTAL_AVANCE_KM','AVANCEKMPOR':'TOTAL_PCT_AVANCE_KM','VOLUMEN_M3':'META_M3','AVANCEDESCOLMA':'TOTAL_AVANCE_M3','AVANCEDESCOLMAPOR':'TOTAL_PCT_AVANCE_M3','POB':'HABITANTES','VIVIENDAS':'VIVIENDA','CULTIVO':'AREA_CULTIVO'}
    for point in data['ana']:
        point.setdefault('history', {}).setdefault(data['meta']['anaDate'], copy.deepcopy(point['current']))
        point['history'].setdefault(data['meta']['anaPreviousDate'], copy.deepcopy(point['previous']))
        previous_cut = max((cut for cut in point['history'] if cut < today), default=data['meta']['anaDate'])
        point['previous'] = point['history'][previous_cut]
        point.setdefault('currentSourceDate', data['meta']['anaDate'])
        point['history'][today] = point['current']
        key = code(point['current']['CODIGO'])
        if len(catalog[key]) != 1: continue
        legal = norm(point['current'].get('DECRETO'))
        candidates = [r for r in current.get(key, []) if norm(r.get('DECRETO_URGENCIA')) == legal]
        if len(candidates) == 1:
            general_matched += 1
            report = candidates[0]
            period = str(report.get('PERIODO') or '')
            dates = [
                row['FECHA_INTERVENCION'][:10] for _, row in grouped.get(key, [])
                if norm(row.get('DECRETO_URGENCIA')) == legal
                and str(row.get('PERIODO') or '') == period
            ]
            if dates and period and max(dates) <= today:
                totals = {target: number(report.get(source)) for target, source in fields.items()
                          if target in ('META', 'AVANCEKM', 'VOLUMEN_M3', 'AVANCEDESCOLMA')}
                if all(value is not None and value >= 0 for value in totals.values()):
                    export_totals.append({
                        'id': str(point['id']), 'code': key, 'legal': legal, 'period': period,
                        'date': max(dates), 'state': report.get('ESTADO_INTERVENCION'), 'totals': totals,
                    })
        if len(candidates) == 1 and point.get('currentSource') != 'ana_feature_server':
            r = candidates[0]; before = copy.deepcopy(point['current']); after = copy.deepcopy(before)
            for target, source in fields.items():
                if r.get(source) is not None: after[target] = number(r[source])
            after['ESTADO'] = r.get('ESTADO_INTERVENCION') or before.get('ESTADO')
            dates = [row['FECHA_INTERVENCION'][:10] for _, row in grouped.get(key, []) if norm(row.get('DECRETO_URGENCIA')) == legal and row['FECHA_INTERVENCION'][:10] <= today]
            if dates: after['FEC_AVANCE'] = dt.date.fromisoformat(max(dates)).strftime('%d/%m/%Y')
            point.setdefault('history', {}).setdefault(data['meta']['anaDate'], before)
            previous_cut = max((cut for cut in point['history'] if cut < today), default=data['meta']['anaDate'])
            point['previous'] = point['history'][previous_cut]
            point['current'] = after; point['currentSourceDate'] = today; point['history'][today] = after; updated += 1
        rows = grouped.get(key, [])
        if not rows: continue
        groups = {}; matched += 1
        for index, row in rows:
            date = row['FECHA_INTERVENCION'][:10]
            if date > today:
                excluded.append({'pointId': point['id'], 'rowIndex': index, 'date': date}); continue
            matched_dates.append(date)
            group_key = str(row['PERIODO'])+'|'+norm(row['DECRETO_URGENCIA'])
            group = groups.setdefault(group_key, {'key':group_key,'period':row['PERIODO'],'legal':row['DECRETO_URGENCIA'],'matchesCurrentLegal':norm(row['DECRETO_URGENCIA']) == legal,'rows':[]})
            group['rows'].append({'date':date, **{out:number(row.get(src)) for out,src in {'km':'AVANCE_KM','m3':'AVANCE_M3','eliminatedM3':'AVANCE_ELI_M3','metaKm':'META_KM','metaM3':'META_M3','pctKm':'PCT_AVANCE_KM','pctM3':'PCT_AVANCE_M3'}.items()},'sourceRow':index})
        for group in groups.values():
            group['rows'].sort(key=lambda r:r['date'])
            if len({r['date'] for r in group['rows']}) != len(group['rows']): raise ValueError('Diario duplicado en ficha, norma y periodo; requiere revisión')
        # Preserve periods no longer returned by the API, without mixing their totals.
        for old_group in point.get('diary', []):
            if old_group['key'] not in groups: groups[old_group['key']] = old_group
            else:
                dates = {r['date'] for r in groups[old_group['key']]['rows']}
                groups[old_group['key']]['rows'] += [r for r in old_group['rows'] if r['date'] not in dates]
                groups[old_group['key']]['rows'].sort(key=lambda r:r['date'])
        point['diary'] = list(groups.values())
        matching = [g for g in groups.values() if g['matchesCurrentLegal']]
        point['diaryCurrentKey'] = max(matching, key=lambda g:(g['rows'][-1]['date'] if g['rows'] else '',number(g['period']) or -1))['key'] if matching else None
        current_legal += bool(matching); previous_only += not bool(matching)
    if matched < 250 or general_matched < 250: raise ValueError(f'Vinculación ANA insuficiente: {matched} diarios, {updated} estados')
    diary = data['anaDiary']
    diary.update(sourceFilename='API_ANA_avancediario_'+today+'.json',sourceDate=today,queryTimestamp=daily_raw.get('timestamp'),sourceRowCount=len(daily),matchedPoints=matched,currentLegalPoints=current_legal,unmatchedPoints=len(data['ana'])-matched,previousOnlyPoints=previous_only,futureExcluded=excluded,originalGzip=pack(daily_raw))
    diary['exportTotals'] = export_totals
    diary.setdefault('snapshots', {})[today] = {'filename':diary['sourceFilename'],'timestamp':daily_raw.get('timestamp'),'originalGzip':diary['originalGzip']}
    data['meta'].update(anaPreviousDate=max((cut for cut in data['meta']['anaCuts'] if cut < today), default=data['meta']['anaDate']),anaDate=today,anaCuts=sorted(set(data['meta']['anaCuts']+[today]),reverse=True))
    return {'cut':today,'records':len(daily),'matched':matched,'updatedStates':updated,'matchedStates':general_matched,'partial':general_matched<len(data['ana']),'latestObservation':max(matched_dates),'url':ANA+'avancediario'}


# ArcGIS publishes one row per catalog point. Its *_ACUMULADO_* and
# *_ATENDIDOS fields repeat totals across rows; only per-point fields belong
# in the current ficha. Preserve the complete response as source evidence.
ANA_CATALOG_FIELDS = {
    'SECTOR', 'RUTA', 'VIDEO', 'TRANSMISION', 'GALERIA', 'AAA', 'ALA', 'CUENCA',
    'FUENTE_NATURAL', 'NOMBRE', 'MARGEN', 'NOMBRE_DE_ACTIVIDAD', 'ESTADO', 'UN',
    'META', 'AVANCEKM', 'AVANCEKMPOR', 'VOLUMEN_M3', 'AVANCEDESCOLMA',
    'AVANCEDESCOLMAPOR', 'COSTO_DIRECTO', 'IGV', 'GASTOS_GENERALES_10_CD',
    'UTILIDAD_5_CD', 'SUPERVISION_3_CD', 'COSTO_DE_FICHA_DEFINITIVA',
    'COSTO_DE_LA_ACTIVIDAD', 'AVANCEPRESUPUESTO', 'AVANCEPRESUPUESTOPOR',
    'POB', 'VIVIENDAS', 'SUPERFICIE_HA', 'TIPO_DE_CULTIVOS', 'PELIGRO',
    'NIVEL_DE_PELIGRO', 'RESPONSABLE', 'RES', 'RESPONSABLE_MIDAGRI',
    'ENTIDAD', 'CULTIVO', 'FECHAINGRESO', 'FECHAFIN', 'FEC_AVANCE',
    'FLG_GALERIA', 'COOPERACION', 'CODCUENCA', 'entidad_ejecuto',
    'sustento_ejecuto', 'comentario_ejecuto'
}


ANA_CATALOG_BATCH_SIZE = 96
ANA_CATALOG_TIMEOUT = 30
ANA_CATALOG_ATTEMPTS = 2


def fetch_ana_catalog():
    """Download stable object-ID batches; never accept a partial inventory."""
    def request(params):
        url = ANA_CATALOG + '?' + urlencode({'f':'json', **params})
        raw = json.loads(fetch(url, timeout=ANA_CATALOG_TIMEOUT, retries=ANA_CATALOG_ATTEMPTS))
        if raw.get('error') or raw.get('exceededTransferLimit'):
            raise ValueError('Catálogo ANA con error o respuesta truncada')
        return raw

    inventory = request({'where':'1=1', 'returnIdsOnly':'true'})
    ids = inventory.get('objectIds')
    field = inventory.get('objectIdFieldName')
    if not isinstance(ids, list) or len(ids) != 536 or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('Inventario de IDs ANA incompleto o distinto de 536')
    if not isinstance(field, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', field):
        raise ValueError('Campo de identidad ArcGIS ANA no válido')
    ids = sorted(ids)
    fields = sorted(ANA_CATALOG_FIELDS | {field, 'IDE_INTERVENCION', 'IDPC', 'CODIGO', 'DECRETO', 'nombdep', 'nombprov', 'nombdistri'})
    batches = [ids[i:i+ANA_CATALOG_BATCH_SIZE] for i in range(0, len(ids), ANA_CATALOG_BATCH_SIZE)]
    def download(batch):
        raw = request({'objectIds':','.join(map(str, batch)), 'outFields':','.join(fields), 'returnGeometry':'false'})
        features = raw.get('features')
        if not isinstance(features, list) or len(features) != len(batch):
            raise ValueError('Bloque de catálogo ANA incompleto')
        received = [feature.get('attributes', {}).get(field) for feature in features]
        if any(type(i) is not int for i in received) or len(set(received)) != len(received) or set(received) != set(batch):
            raise ValueError('IDs distintos o duplicados en bloque de catálogo ANA')
        return features
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        pages = list(pool.map(download, batches))
    return {'objectIdFieldName':field, 'features':[feature for page in pages for feature in page],
            'downloadMode':'object_id_batches', 'batchCount':len(batches),
            'batchSize':ANA_CATALOG_BATCH_SIZE, 'requestTimeoutSeconds':ANA_CATALOG_TIMEOUT,
            'requestAttempts':ANA_CATALOG_ATTEMPTS}


ANA_TERRITORY_FIELDS = ('nombdep', 'nombprov', 'nombdistri')


ANA_FIXED = json.loads((ROOT/'assets/ana-territory-20261118.json').read_text(encoding='utf8'))
if len(ANA_FIXED)!=536 or any(len(v)!=3 or not all(v) for v in ANA_FIXED.values()):
    raise ValueError('Referencia territorial ANA incompleta')

def ana_territory(row):
    key=f"{row['IDE_INTERVENCION']}:{row['IDPC']}"
    if key not in ANA_FIXED:
        raise ValueError('Identidad sin referencia territorial: '+key)
    return dict(zip(ANA_TERRITORY_FIELDS, ANA_FIXED[key]))


def update_ana_catalog(data, today):
    if bridge_request(ANA_CATALOG_QUERY) is not None:
        try:
            raw = json.loads(fetch(ANA_CATALOG_QUERY, retries=1))
            return apply_ana_catalog(data, today, raw, transport='bridge')
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            print(f'ANA catálogo: conector sin respuesta válida ({exc}); consulta directa.', flush=True)
    return apply_ana_catalog(data, today, fetch_ana_catalog(), transport='direct')


def apply_ana_catalog(data, today, raw, *, transport):
    url = ANA_CATALOG_QUERY
    if raw.get('error') or raw.get('exceededTransferLimit'):
        raise ValueError('Catálogo ANA con error o respuesta truncada')
    rows = [f.get('attributes', {}) for f in raw.get('features', [])]
    # A changed inventory requires reconciliation rather than silently adding
    # or dropping fichas from the established 536-point universe.
    if len(rows) != len(data['ana']) or len(rows) != 536:
        raise ValueError(f'Catálogo ANA incompleto o distinto: {len(rows)} de 536')
    index = {}
    for row in rows:
        ident = str(row.get('IDE_INTERVENCION'))
        if ident in index: raise ValueError('ID de intervención duplicado en catálogo ANA')
        index[ident] = row
    matches = []; observation_dates = []
    for point in data['ana']:
        old = point['current']; row = index.get(str(point['id']))
        if not row or str(row.get('IDPC')) != str(old.get('IDPC')) or code(row.get('CODIGO')) != code(old.get('CODIGO')):
            raise ValueError('Identidad de ficha ANA distinta: '+str(point['id']))
        if norm(row.get('DECRETO')) != norm(old.get('DECRETO')):
            raise ValueError('Norma ANA distinta: '+str(point['id']))
        territory = ana_territory(row)
        observed = row.get('FEC_AVANCE')
        if observed:
            day = dt.datetime.strptime(observed, '%d/%m/%Y').date().isoformat()
            if day > today: raise ValueError('Fecha futura en catálogo ANA')
            observation_dates.append(day)
        matches.append((point, row, territory))
    if not observation_dates: raise ValueError('Catálogo ANA sin fechas de avance')
    for point, row, territory in matches:
        old = copy.deepcopy(point['current'])
        point.setdefault('history', {}).setdefault(data['meta']['anaDate'], old)
        point['history'].setdefault(data['meta']['anaPreviousDate'], copy.deepcopy(point.get('previous', old)))
        after = copy.deepcopy(old)
        # Null means unpublished, not zero. Explicit zero remains valid.
        after.update({k:row[k] for k in ANA_CATALOG_FIELDS if k in row and row[k] is not None})
        after.update(territory)
        prior = max((cut for cut in point['history'] if cut < today), default=data['meta']['anaDate'])
        point['previous'] = point['history'][prior]
        point.update(current=after, currentSource='ana_feature_server', currentSourceDate=today)
        point['history'][today] = copy.deepcopy(after)
    differences = [{'id':point['id'],'idpc':row['IDPC'],'reported':[row.get(k) for k in territory],
                    'fixed':list(territory.values())} for point,row,territory in matches
                   if any(norm(row.get(k))!=norm(v) for k,v in territory.items())]
    if differences: print(f'::warning::ANA: {len(differences)} diferencias territoriales. Ver status.json')
    data['anaCatalog'] = {'url':url, 'queriedAt':dt.datetime.now(LIMA).isoformat(timespec='seconds'),
        'records':len(rows), 'latestObservation':max(observation_dates),
        'encoding':'gzip-base64', 'originalGzip':pack(raw)}
    data['meta'].update(anaPreviousDate=max((c for c in data['meta']['anaCuts'] if c < today), default=data['meta']['anaDate']),
        anaDate=today, anaCuts=sorted(set(data['meta']['anaCuts']+[today]), reverse=True))
    return {'territoryReference':'2026-11-18','territoryDifferences':differences,'records':len(rows), 'updatedStates':len(matches), 'latestObservation':max(observation_dates), 'url':url, 'transport':transport,
        **{k:raw[k] for k in ['downloadMode','batchCount','batchSize','requestTimeoutSeconds','requestAttempts'] if k in raw}}


class AnaSourceError(ValueError):
    def __init__(self, source_errors):
        super().__init__('ANA: '+dumps(source_errors))
        self.source_errors = source_errors


def read_ana_backup(today):
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        return None
    try:
        envelope = json.loads(fetch(ANA_BACKUP, timeout=12, retries=1))
        if envelope['schema'] != 'fen-ana-sources/v1' or envelope['date'] != today:
            return None
        return unpack(envelope['data'])
    except (OSError, ValueError, KeyError, TypeError, EOFError) as exc:
        print(f'ANA: copia oficial de respaldo no disponible ({exc}).', flush=True)
        return None


def update_ana(data, today):
    results = {}; errors = {}
    snapshot = read_ana_backup(today)
    backups = {
        'reports': lambda candidate: update_ana_reports(candidate, today, snapshot=snapshot),
        'catalog': lambda candidate: apply_ana_catalog(candidate, today, snapshot['catalog'], transport='backup'),
    }
    # Each source commits only its validated candidate; the other source still
    # runs on failure. Last valid catalog attributes survive report-only runs.
    for name, fn in [('reports', update_ana_reports), ('catalog', update_ana_catalog)]:
        if snapshot:
            candidate = copy.deepcopy(data)
            try:
                result = backups[name](candidate)
                data.clear(); data.update(candidate)
                results[name] = {**result, 'transport':'backup'}
                continue
            except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                print(f'ANA {name}: copia de respaldo no válida ({exc}); consulta en línea.', flush=True)
        candidate = copy.deepcopy(data)
        try:
            result = fn(candidate, today)
            data.clear(); data.update(candidate); results[name] = result
        except Exception as exc:
            errors[name] = str(exc)
    if not results:
        raise AnaSourceError(errors)
    reports = results.get('reports', {}); catalog = results.get('catalog', {})
    dates = [r['latestObservation'] for r in results.values() if r.get('latestObservation')]
    return {**reports, 'cut':data['meta']['anaDate'], 'records':reports.get('records', catalog.get('records', 0)),
        'updatedStates':catalog.get('updatedStates', reports.get('updatedStates', 0)),
        'partial':bool(errors) or (not catalog and reports.get('partial', False)),
        'latestObservation':max(dates), 'catalog':{'state':'ok', **catalog} if catalog else {'state':'error', 'error':errors['catalog']},
        'reports':{'state':'ok', **reports} if reports else {'state':'error', 'error':errors['reports']},
        'sourceErrors':errors}


def rain_dates(page):
    dates = {int(rank):date for rank,date in re.findall(r'data-corrltv="(\d+)"[^>]*>\s*(\d{4}-\d{2}-\d{2})', page)}
    if 1 not in dates: raise ValueError('SENAMHI no publicó fecha de lluvia')
    return dates

def rain_surface(raw, palette):
    import numpy as np
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.enums import Resampling
    from rasterio.features import shapes
    from rasterio.warp import transform_geom
    from shapely.geometry import shape, mapping
    with MemoryFile(raw) as file:
        with file.open() as src:
            if src.count != 1 or not src.crs: raise ValueError('Raster de lluvia no reconocido')
            height = min(700, src.height); width = round(src.width*height/src.height)
            values = src.read(1,out_shape=(height,width),resampling=Resampling.bilinear,masked=True)
            valid = ~np.ma.getmaskarray(values) & np.isfinite(values.data) & (values.data >= 0)
            bins = np.searchsorted([float(p['quantity']) for p in palette], values.data,side='left').clip(0,len(palette)-1).astype('int16')
            affine = src.transform * src.transform.scale(src.width/width, src.height/height)
            features = []
            for geom, index in shapes(bins,mask=valid,transform=affine):
                i=int(index); p=palette[i]
                geom=transform_geom(src.crs,'EPSG:4326',geom,precision=5)
                geom=mapping(shape(geom).simplify(.0008,preserve_topology=True))
                features.append({'type':'Feature','geometry':geom,'properties':{'mmMin':float(palette[i-1]['quantity']) if i else 0,'mmMax':float(p['quantity']),'color':p['color'],'label':p['label']}})
            if not features: raise ValueError('Superficie de lluvia vacía')
            return {'type':'FeatureCollection','features':features}, [src.width,src.height]


def rain_grid(raw):
    """Keep numerical daily values independently of the binned display polygons."""
    import numpy as np
    from rasterio.io import MemoryFile
    from rasterio.warp import calculate_default_transform, reproject, Resampling
    with MemoryFile(raw) as file:
        with file.open() as src:
            if src.count != 1 or not src.crs: raise ValueError('Raster de lluvia no reconocido')
            affine, width, height = calculate_default_transform(src.crs, 'EPSG:4326', src.width, src.height, *src.bounds)
            if width * height > 5000000: raise ValueError('Grilla diaria demasiado grande')
            values = np.full((height, width), np.nan, dtype='float32')
            original = src.read(1, masked=True).astype('float32').filled(np.nan)
            original[~np.isfinite(original) | (original < 0)] = np.nan
            reproject(original, values, src_transform=src.transform, src_crs=src.crs,
                      src_nodata=np.nan, dst_transform=affine, dst_crs='EPSG:4326',
                      dst_nodata=np.nan, resampling=Resampling.nearest)
            if not np.isfinite(values).any(): raise ValueError('Grilla diaria vacía')
            return {'schema':'fen-rain-grid/v1', 'units':'mm/24h', 'width':width, 'height':height,
                    'transform':list(affine)[:6], 'values':[round(float(v),4) if np.isfinite(v) else None for v in values.flat]}


def update_rain(data, today):
    published = rain_dates(fetch(RAIN_PAGE, timeout=15, retries=2).decode())
    days = []
    for rank, observation in sorted(published.items()):
        end = (dt.date.fromisoformat(observation)+dt.timedelta(days=1)).isoformat()
        # Reprocess the latest available day and backfill days missing from history.
        if rank == 1 or end not in data['rainHistory'] or not (data['rainHistory'][end].get('gridGzip') or data['rainHistory'][end].get('gridFile')): days.append((rank,observation,end))
    if len(days) > 7: days=days[:7] # bounded recovery after prolonged outage
    latest = None
    for rank,observation,end in reversed(days):
        if end > today: raise ValueError('Periodo de lluvia futuro')
        params={'service':'WFS','version':'1.0.0','request':'GetFeature','typeName':f'monitoreo_meteorologico:prec_{rank}_all_points','maxFeatures':100000,'outputFormat':'application/json'}
        source_wfs=WFS+'?'+urlencode(params); raw=get_json(source_wfs)
        if raw.get('type')!='FeatureCollection' or len(raw.get('features',[]))<100: raise ValueError('Estaciones de lluvia incompletas')
        if raw.get('numberReturned',len(raw['features'])) != len(raw['features']): raise ValueError('WFS truncado')
        stations=[]
        for feature in raw['features']:
            p=feature['properties']; value=number(p.get('prec')); coords=feature['geometry']['coordinates']
            if value is None or value < 0: continue
            stations.append({'id':str(p['gid']),'name':p.get('estacion') or 'Sin nombre','department':p.get('departamen') or '', 'province':p.get('provincia') or '', 'district':p.get('distrito') or '', 'coords':[coords[1],coords[0]],'value':value,'subtitle':f'{value:g} mm / 24 h','url':RAIN_PAGE,'periodStart':observation+'T07:00:00-05:00','periodEnd':end+'T07:00:00-05:00','details':[['Precipitación acumulada',f'{value:g} mm / 24 h'],['Inicio de observación',observation+' · 07:00 h'],['Fin de observación',end+' · 07:00 h'],['Zona horaria','Perú · UTC−5'],['Fecha asignada por SENAMHI',observation]]})
        source_wcs=WCS+'?'+urlencode({'service':'WCS','version':'2.0.1','request':'GetCoverage','coverageId':f'monitoreo_meteorologico__prec_{rank}','format':'image/tiff'})
        raster=fetch(source_wcs)
        # Re-read the publication date to reject a source rollover during extraction.
        if rain_dates(fetch(RAIN_PAGE).decode()).get(rank)!=observation: raise ValueError('Cambio de fecha SENAMHI durante la descarga; se reintentará')
        geo,grid=rain_surface(raster,data['rainSurface']['palette'])
        grid_file='data/rain-grid-'+end+'.json'
        atomic_json(ROOT/grid_file, {'encoding':'gzip-base64','data':pack(rain_grid(raster))})
        entry={'endDate':end,'observationDate':observation,'periodStart':observation+'T07:00:00-05:00','periodEnd':end+'T07:00:00-05:00','geojsonGzip':pack(geo),'gridFile':grid_file,'encoding':'gzip-base64','stations':stations,'polygonCount':len(geo['features']),'sourceGridSize':grid,'sourceAccessDate':today,'sourceWCS':source_wcs,'sourceWFS':source_wfs,'maximumMm':max(s['value'] for s in stations)}
        data['rainHistory'][end]=entry
        if rank==1: latest=entry
    if latest is None: raise ValueError('Sin capa de lluvia más reciente')
    data['rain']=latest['stations'];data['meta']['rainLatestEndDate']=latest['endDate'];data['meta']['rainAvailableEndDates']=sorted(data['rainHistory'])
    data['rainSurface'].update(periodStart=latest['periodStart'],periodEnd=latest['periodEnd'],sourceAccessDate=today,observationDate=latest['observationDate'])
    return {'cut':latest['endDate'],'records':len(latest['stations']),'url':RAIN_PAGE,'latestObservation':latest['endDate'],'periodStart':latest['periodStart'],'periodEnd':latest['periodEnd']}


def parse_hydro(html):
    match=re.search(r'var\s+data\s*=\s*',html)
    if not match: raise ValueError('Sin serie diaria publicada')
    obj,_=json.JSONDecoder().raw_decode(html[match.end():])
    if not obj.get('fechaHora') or len(obj.get('datoActual',[]))!=len(obj['fechaHora']): raise ValueError('Serie SENAMHI incompleta')
    return obj

def update_hydro(data, today):
    # Check the official host once before opening 160 station requests.
    fetch('https://www.senamhi.gob.pe/mapas/mapa-monitoreohidro/js/mnt-grafica-new.js', timeout=10, retries=1)
    tasks=[]
    for ident, station in data['hydroHistory']['byStation'].items():
        for kind in ['caudal','level']:
            if kind in station: tasks.append((ident,kind))
    def request(task):
        ident,kind=task
        form={'id':ident,'fecha_hora':today+' 23:59:00','rbtVariable':'CAUDAL' if kind=='caudal' else 'NIVEL','variable_opcion':'C' if kind=='caudal' else 'N','btnTipo':'D'}
        try:
            raw=parse_hydro(fetch(HYDRO,form,timeout=18,retries=1).decode())
            if str(raw['codEstacion'])!=ident or raw['variable']!=form['rbtVariable']: raise ValueError('Estación o variable distinta')
            unit=raw['unidad']; expected=data['hydroHistory']['byStation'][ident][kind]['unit']
            if norm(unit)!=norm(expected): raise ValueError('Cambio de unidad: requiere revisión')
            days={}
            for i,millis in enumerate(raw['fechaHora']):
                day=dt.datetime.fromtimestamp(millis/1000,dt.timezone.utc).date().isoformat()
                # Daily timestamps encode the published calendar date in UTC, not an hourly observation.
                if day>today or day<data['meta']['defaultStartDate']:continue
                sample=lambda value:number(value[1] if isinstance(value,list) and len(value)==2 else value)
                value=sample(raw['datoActual'][i])
                if value is None:continue
                days[day]={'value':value,'thresholds':{color:sample(raw.get(color,[None]*len(raw['fechaHora']))[i]) for color in ['amarillo','naranja','rojo']}}
            if not days: raise ValueError('Sin valores diarios válidos')
            return ident,kind,days,None
        except Exception as exc: return ident,kind,{},str(exc)
    errors=[];count=0;latest=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for ident,kind,days,error in pool.map(request,tasks):
            if error: errors.append({'id':ident,'variable':kind,'error':error});continue
            data['hydroHistory']['byStation'][ident][kind]['days'].update(days)
            count+=1;latest.append(max(days))
            if count % 25 == 0: print('hydro: series procesadas',count,'/',len(tasks),flush=True)
    if not count:raise ValueError('Ninguna estación devolvió una serie válida')
    data['hydroHistory']['sourceDate']=max(latest);data['hydroHistory']['errors']=errors
    return {'cut':max(latest),'records':count,'requested':len(tasks),'failedStations':len(errors),'latestObservation':max(latest),'url':HYDRO,'partial':bool(errors)}


def atomic_json(path, obj):
    temp=path.with_suffix(path.suffix+'.tmp');temp.write_text(dumps(obj)+'\n');temp.replace(path)

def persist_data(base, data, status, root):
    for name,cut in [('barriers',data['meta']['barrierDate']),('additional','2026-11-05')]:
        status['sources'].setdefault(name,{'state':'manual','cut':cut,'note':'Catálogo conservado; sin consulta automática de avance habilitada.'})
    cuts=[data['meta'].get('geoSinpadDate') or data['meta']['coenDate'],data['meta']['anaDate'],data['meta']['rainLatestEndDate'],data['hydroHistory']['sourceDate']]
    data['meta']['mapEndDate']=max(cuts);data['meta']['updatedAt']=max(cuts)
    data['meta']['note']='Actualización automática por fuente. Se conserva la última versión válida ante errores.'
    status['checkedAt']=dt.datetime.now(LIMA).isoformat(timespec='seconds')
    atomic_json(root/'data/live.json',{'schema':'fen-live/v1','encoding':'gzip-base64','data':pack(difference(base,data))})
    atomic_json(root/'data/status.json',status)

def refresh(root=ROOT, only=None):
    base=load_base(root);data=hydrate(base,load_live(root))
    today=dt.datetime.now(LIMA).date().isoformat();now=dt.datetime.now(LIMA).isoformat(timespec='seconds')
    status_path=root/'data/status.json'
    status=json.loads(status_path.read_text()) if status_path.exists() else {'schema':'fen-status/v1','sources':{}}
    jobs={'coen':update_geosinpad,'ana':update_ana,'rain':update_rain,'hydro':update_hydro}
    for name,fn in jobs.items():
        if only and name not in only:continue
        previous=status['sources'].get(name,{})
        if name=='coen' and previous.get('source')!='geosinpad':
            previous={'source':'geosinpad','cut':data['meta'].get('geoSinpadDate'),'records':len(data.get('geoSinpadEvents',[])),'url':GEOSINPAD}
        executor='github_bridge' if os.environ.get('GITHUB_ACTIONS')=='true' and os.environ.get('SENAMHI_BRIDGE_TOKEN') and name in ['rain','hydro'] else 'github_actions' if os.environ.get('GITHUB_ACTIONS')=='true' else 'interactive_cloud'
        status['sources'][name]={**previous,'executor':executor,'state':'error','lastAttempt':now,'error':'La última consulta aún no se completó.'}
        persist_data(base,data,status,root)
        candidate=copy.deepcopy(data)
        try:
            result=fn(candidate,today)
            status['sources'][name]={**previous,**result,'executor':executor,'state':'partial' if result.get('partial') else 'ok','lastAttempt':now,'lastSuccess':now,'error':None}
            data=candidate;print(name,'OK',dumps(result),flush=True)
        except Exception as exc:
            status['sources'][name]={**previous,'executor':executor,'state':'error','lastAttempt':now,'error':str(exc)}
            if isinstance(exc, AnaSourceError):
                status['sources'][name]['sourceErrors'] = exc.source_errors
                for source, error in exc.source_errors.items():
                    status['sources'][name][source] = {**previous.get(source, {}), 'state':'error', 'error':error}
            print(name,'ERROR',str(exc),flush=True)
        persist_data(base,data,status,root)
    summary=['## Actualización FEN', '', '| Fuente | Estado | Corte |', '|---|---|---|']
    summary += [f"| {name} | {value['state']} | {value.get('cut','Sin actualización')} |" for name,value in status['sources'].items()]
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as f:f.write('\n'.join(summary)+'\n')
    return status

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--only',nargs='+',choices=['coen','ana','rain','hydro']);args=parser.parse_args()
    refresh(only=args.only)


