'use strict';
async function siteText(path){const response=await fetch(path,{cache:'no-cache'});if(!response.ok)throw Error('No se pudo cargar '+path+' ('+response.status+').');return response.text();}
async function loadSourcePayload(manifest){
 const chunks=new Array(manifest.parts.length);let cursor=0;
 await Promise.all(Array.from({length:Math.min(4,manifest.parts.length)},async()=>{while(cursor<manifest.parts.length){const i=cursor++;chunks[i]=await siteText(manifest.parts[i]);}}));
 const payload=chunks.join('');if(payload.length!==manifest.payloadCharacters)throw Error('La base descargada está incompleta.');
 document.getElementById('embeddedData').textContent=JSON.stringify({encoding:'gzip-base64',data:payload});
 try{document.getElementById('liveData').textContent=await siteText('data/live.json');}catch(e){window.__siteUpdateWarning='No se pudo cargar la actualización; se muestra la base disponible.';}
 window.__fullSourceReady=true;
}
async function ensureFullSiteData(){
 if(!window.__siteManifest||window.__fullSourceReady)return;
 if(!window.__fullSourcePromise)window.__fullSourcePromise=loadSourcePayload(window.__siteManifest).catch(error=>{window.__fullSourcePromise=null;throw error;});
 await window.__fullSourcePromise;
}
async function prepareWebData(){
 const embedded=document.getElementById('embeddedData');
 try{if(JSON.parse(embedded.textContent||'null')?.data)return;}catch{}
 const manifest=JSON.parse(await siteText('data/manifest.json'));
 if(manifest.schema!=='fen-site/v1'||!Array.isArray(manifest.parts)||!manifest.parts.length)throw Error('Manifiesto de datos no válido.');
 window.__siteManifest=manifest;window.__siteAssets=manifest.assets;window.__siteSnapshot=manifest.snapshotDate;
 const [statusText,view]=await Promise.all([siteText('data/status.json').catch(()=>''),manifest.runtime?siteText(manifest.runtime).then(JSON.parse).catch(()=>null):Promise.resolve(null)]);
 let status=null;try{status=JSON.parse(statusText);}catch{}
 if(view?.schema==='fen-view/v1'&&view.encoding==='gzip-base64'&&view.data&&view.baseSha256===manifest.payloadSha256&&status?.checkedAt&&view.checkedAt===status.checkedAt){
  embedded.textContent=JSON.stringify({encoding:'gzip-base64',data:view.data});document.getElementById('liveData').textContent='null';window.__fullSourceReady=false;
 }else await loadSourcePayload(manifest);
 document.getElementById('sourceStatusData').textContent=statusText||'null';
 let reference=JSON.parse(await siteText(manifest.reference));
 if(reference?.encoding==='gzip-base64-parts'){const chunks=await Promise.all(reference.parts.map(siteText));reference={encoding:'gzip-base64',data:chunks.join('')};}
 document.getElementById('rainClimateReference').textContent=JSON.stringify(reference);
}
function applySitePatch(target,patch){
 if(!patch||typeof patch!=='object'||Array.isArray(patch))return patch;
 const result=target&&typeof target==='object'&&!Array.isArray(target)?target:{};
 for(const [key,value] of Object.entries(patch)){if(['__proto__','constructor','prototype'].includes(key))continue;result[key]=applySitePatch(result[key],value);}
 return result;
}
function applyBarrierSnapshot(data){
 const snapshot=JSON.parse(document.getElementById('barrierSnapshot')?.textContent||'null');
 if(!snapshot||snapshot.cut<data.meta.barrierDate)return;
 const key=a=>{
  const normalize=s=>s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim();
  return normalize(a.QUEBRADA).replace(/^la ronda$/,'ronda')+'|'+normalize(a.nombdist);
 };
 const bySite=new Map(snapshot.records.map(row=>[key(row),row]));
 const updates=data.barriers.map(row=>bySite.get(key(row.attributes)));
 if(updates.some(row=>!row)||new Set(updates).size!==bySite.size)return;
 data.meta.barrierDate=snapshot.cut;
 data.meta.barrierSnapshot=true;
 data.barriers.forEach((row,i)=>{
  const {QUEBRADA,nombdist,...progress}=updates[i];
  Object.assign(row.attributes,progress);
 });
}
function applySiteUpdates(data){
 const originalCut=data.meta.anaDate;
 const history=new Map(data.ana.map(r=>[r.id,{...r.history,[data.meta.anaDate]:r.current,[data.meta.anaPreviousDate]:r.previous}]));
 try{const live=JSON.parse(document.getElementById('liveData')?.textContent||'null');if(live){if(live.schema!=='fen-live/v1'||live.encoding!=='gzip-base64')throw Error('Formato de actualización no reconocido.');const patch=JSON.parse(pako.ungzip(Uint8Array.from(atob(live.data),c=>c.charCodeAt(0)),{to:'string'}));data=applySitePatch(data,patch);}}catch(error){window.__siteUpdateWarning='Actualización no disponible: '+error.message;}
 for(const point of data.ana){point.currentSourceDate||=Object.prototype.hasOwnProperty.call(point.history||{},data.meta.anaDate)?data.meta.anaDate:originalCut;point.history={...history.get(point.id),...point.history};}
 applyBarrierSnapshot(data);
 return data;
}
function hydroUpdateSummary(data,status,format){
 const errors=data.hydroHistory?.errors||[],failed=Number.isFinite(status.failedStations)?status.failedStations:errors.length;
 let text=Number.isFinite(status.requested)&&Number.isFinite(status.records)?status.records+' de '+status.requested+' series consultadas'+(failed?'; '+failed+' sin respuesta válida':''):failed?'Consulta parcial; '+failed+' series sin respuesta válida':'Consulta automática completada';
 const cut=status.cut||data.hydroHistory?.sourceDate;let current=0,older=0;
 for(const station of Object.values(data.hydroHistory?.byStation||{}))for(const kind of ['caudal','level']){
  const days=Object.entries(station[kind]?.days||{}).filter(([day,v])=>day<=cut&&Number.isFinite(v.value)).map(([day])=>day).sort();
  if(days.length){if(days.at(-1)===cut)current++;else older++;}
 }
 if(current||older)text+='. '+current+' series con lectura al '+format(cut)+(older?'; '+older+' con última lectura anterior':'');
 if(errors.length)text+='. Sin respuesta válida: '+errors.map(error=>{const station=data.hydro.find(r=>String(r.id)===String(error.id)),days=Object.keys(data.hydroHistory.byStation[error.id]?.[error.variable]?.days||{}).filter(day=>day<=cut).sort(),last=days.at(-1);return (station?.station||error.id)+' ('+(error.variable==='caudal'?'caudal':'nivel')+(last?'; último dato '+format(last):'')+')';}).join(', ');
 return text;
}
function renderSourceStatus(data){
 const el=id=>document.getElementById(id),format=day=>day?new Date(day.slice(0,10)+'T12:00:00').toLocaleDateString('es-PE'):'Sin consulta válida';
 el('updateLabel').textContent='Datos al '+format(data.meta.updatedAt);
 if(el('mapPeriodNote'))el('mapPeriodNote').textContent='Periodo: '+format(data.meta.defaultStartDate)+'–'+format(data.meta.mapEndDate||data.meta.coenDate)+' · Cortes independientes por fuente.';
 if(el('rainAvailableNote'))el('rainAvailableNote').textContent='Lluvia disponible hasta '+format(data.meta.rainLatestEndDate)+'.';
 let status=null;try{status=JSON.parse(el('sourceStatusData').textContent||'null');}catch{}
 const names={coen:'GeoSINPAD / INDECI',ana:'ANA · 536 puntos críticos',rain:'SENAMHI · lluvia',hydro:'SENAMHI · ríos',barriers:'Barreras dinámicas',additional:'94 adicionales ANA'};
 const fallback={coen:data.meta.coenDate,ana:data.meta.anaDate,rain:data.meta.rainLatestEndDate,hydro:data.hydroHistory?.sourceDate};
 const host=el('sourceUpdates');host.replaceChildren();
 const head=document.createElement('h3');head.textContent='Estado de actualización';host.appendChild(head);
 for(const [key,name] of Object.entries(names)){
  const old=status?.sources?.[key]||{},value=key==='coen'&&old.source!=='geosinpad'?{}:old,p=document.createElement('p');
  let state=value.state==='error'?'Último intento fallido; versión anterior conservada':(value.state==='partial'||key==='ana'&&Number.isFinite(value.updatedStates)&&value.updatedStates<data.ana.length)?'Actualización parcial; se conservan registros sin respuesta':value.state==='manual'?'Catálogo de referencia':value.state==='ok'?'Consulta automática completada':'Pendiente de consulta automática';
  if(key==='barriers'&&data.meta.barrierSnapshot){p.textContent=name+' · '+format(data.meta.barrierDate)+' · Catálogo oficial ANA incorporado al visor.';host.appendChild(p);continue;}
  if(key==='hydro'&&['ok','partial'].includes(value.state))state=hydroUpdateSummary(data,value,format);
  p.textContent=name+' · '+(key==='hydro'?'Corte ':'')+format(value.cut||fallback[key])+' · '+state+'.';if(key==='hydro'&&value.lastAttempt)p.textContent+=' Última consulta: '+new Date(value.lastAttempt).toLocaleString('es-PE',{timeZone:'America/Lima',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})+'.';if(key==='coen'&&value.portalState==='ok')p.textContent+=' Portal documental consultado al '+format(value.portalCut)+'.'+(value.apiState==='error'?' GeoSINPAD sin respuesta.':'');host.appendChild(p);
 }
 const docs=data.coenDocuments;
 if(docs?.reports?.length){
  const section=document.createElement('section'),title=document.createElement('h3'),note=document.createElement('p');
  title.textContent='Reportes recientes INDECI';
  note.textContent='Publicaciones al '+format(docs.latestPublication)+'. Documentos pendientes de revisión; pueden referirse a una misma emergencia. La fecha corresponde a la publicación. No se añaden puntos ni cifras de daños al mapa.';
  section.append(title,note);
  const input=document.createElement('input');input.type='search';input.placeholder='Buscar lugar o peligro';input.setAttribute('aria-label','Buscar reportes INDECI');input.style.cssText='width:100%;margin:8px 0;padding:10px';
  const list=document.createElement('div'),count=document.createElement('p');section.append(input,count,list);
  const normalize=text=>text.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase();
  const safe=url=>{try{const u=new URL(url);return u.protocol==='https:'&&u.hostname==='portal.indeci.gob.pe'&&!u.username&&!u.password;}catch{return false;}};
  const draw=()=>{list.replaceChildren();const matches=docs.reports.filter(row=>normalize(row.title).includes(normalize(input.value)));count.textContent=matches.length+' documentos · se muestran hasta 60';
   for(const row of matches.slice(0,60)){const p=document.createElement('p'),a=document.createElement('a');a.textContent=row.title;a.href=safe(row.pdfUrl)?row.pdfUrl:docs.sourceUrl;a.target='_blank';a.rel='noopener noreferrer';p.append(a);list.append(p);}
  };input.addEventListener('input',draw);draw();host.append(section);
 }
 if(status?.checkedAt){const p=document.createElement('p');p.textContent='Última comprobación: '+new Date(status.checkedAt).toLocaleString('es-PE',{timeZone:'America/Lima'})+' · hora Perú.';host.appendChild(p);}
 if(window.__siteUpdateWarning){const p=document.createElement('p');p.textContent=window.__siteUpdateWarning;host.appendChild(p);}
 const cards=el('method').querySelectorAll('.source-card');
 if(cards[5]){const p=cards[5].querySelector('p');if(p)p.textContent='SENAMHI · '+Object.keys(data.rainHistory).length+' acumulados diarios conservados. Último periodo: '+format(data.rainSurface.periodStart)+' 07:00–'+format(data.rainSurface.periodEnd)+' 07:00, hora Perú. Superficie derivada de la grilla oficial; estaciones con valores observados. Las fechas sin capa se indican sin sustituir datos.';}
 if(cards[0]){cards[0].replaceChildren();const p=document.createElement('p');p.textContent=data.meta.geoSinpadPartial?'INDECI · Cobertura parcial. Las referencias distritales son aproximadas. La ausencia de reportes no implica ausencia de emergencias.':'GeoSINPAD / INDECI · '+data.events.length.toLocaleString('es-PE')+' puntos registrados. Última fecha de ocurrencia publicada: '+format(data.meta.coenDate)+'. Consulta: '+format(data.meta.geoSinpadQueryDate)+'. Cada registro corresponde a un punto oficial, no necesariamente a una emergencia única. El histórico COEN se conserva separado en la base. No se atribuyen automáticamente al FEN.';cards[0].appendChild(p);}
 if(cards[1]){cards[1].replaceChildren();const p=document.createElement('p');p.textContent='ANA · inventario de 536 puntos. Atributos consultados al '+format(data.meta.anaDate)+'. Diario: '+data.anaDiary.sourceRowCount.toLocaleString('es-PE')+' filas; '+data.anaDiary.matchedPoints+' puntos vinculados por ficha. Normas y periodos separados. Se excluyen fechas futuras de los cálculos. La suma diaria puede diferir del acumulado oficial. Trazados conservados del inventario original.';cards[1].appendChild(p);}
}
async function createPortableSiteTemplate(){
 if(!window.__siteAssets)return;
 await ensureFullSiteData();
 const values=new Map();await Promise.all(window.__siteAssets.map(async path=>{const response=await fetch(path,{cache:'no-cache'});if(!response.ok)throw Error('No se pudo preparar la copia portable.');values.set(path,await response.text());}));
 let html=window.__TERRITORIO_TEMPLATE__;
 html=html.replace(/<script([^>]*?)\s+src="([^"]+)"([^>]*)>\s*<\/script>/g,(tag,before,path,after)=>values.has(path.split('?')[0])?'<script'+before+after+'>'+values.get(path.split('?')[0]).replace(/<\/script/gi,'<\\/script')+'<'+ '/script>':tag);
 html=html.replace(/<link\s+rel="stylesheet"\s+href="([^"]+)"\s*\/?\s*>/g,(tag,path)=>values.has(path.split('?')[0])?'<style>'+values.get(path.split('?')[0])+'</style>':tag);
 for(const id of ['embeddedData','rainClimateReference','liveData','sourceStatusData']){const payload=document.getElementById(id).textContent.replace(/</g,'\\u003c');html=html.replace(new RegExp('(<script\\b[^>]*id="'+id+'"[^>]*>)[\\s\\S]*?(<\\/script\\s*>)'),(_,open,close)=>open+payload+close);}
 window.__TERRITORIO_TEMPLATE__=html;window.__portablePrepared=true;
}


