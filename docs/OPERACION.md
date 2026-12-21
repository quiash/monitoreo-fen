# Mantenimiento

## Actualización

**Actions → Actualizar datos FEN → Run workflow** permite iniciar una consulta manual. La ejecución programada es cada tres horas.

El estado de las fuentes se guarda en `data/status.json`. Si una consulta falla, se conserva la última información válida. Los 94 puntos adicionales y las barreras mantienen su catálogo disponible.

ANA valida la identidad de las 536 intervenciones antes de actualizar el catálogo. Los cambios de ubicación siguen la ficha oficial. Vilcas (IDPC 18068) se registra en Sanagorán, Sánchez Carrión, La Libertad.

Si los servidores de la ANA no responden desde GitHub Actions, se puede usar una captura validada del mismo día en la rama `ana-source-cache`. Ejecutar `python tools/capture_ana.py /tmp/ana-sources.json` desde un entorno con acceso directo a la ANA y publicar el archivo como `ana-sources.json` en esa rama. La siguiente ejecución aplica las mismas validaciones y registra `transport: backup` en el estado de cada consulta. La fecha de consulta y la fecha del último avance se conservan por separado.

Lluvia y ríos utilizan el [conector SENAMHI](SENAMHI_BRIDGE.md). La referencia histórica se describe en [Datos de lluvia](PISCOP.md).

## Publicación

GitHub Pages publica desde `main`, carpeta raíz. Configuración: **Settings → Pages → Deploy from a branch → main → /(root)**.

Para reemplazar la base desde un HTML portable, usar [actualizar.html](https://quiash.github.io/monitoreo-fen/actualizar.html), descomprimir el ZIP y subir su contenido al repositorio. El manifiesto y las partes de la base deben pertenecer a la misma versión.

## Revisión local

```sh
python tools/validate_site.py
python tools/validate_live.py
python -m http.server 8000
```

Abrir `http://localhost:8000`.

## Cartografía

OpenStreetMap, Esri World Imagery y Sentinel-2 cloudless 2024 de EOX. Los fondos satelitales son de referencia; no representan necesariamente la fecha seleccionada.

Mantener las atribuciones y respetar las condiciones de [Esri](https://www.esri.com/en-us/legal/terms/web-site-service) y [EOX](https://eox.at/2025/03/sentinel-2-cloudless-2024/). EOX se ofrece bajo CC BY-NC-SA 4.0.

## Emergencias: GeoSINPAD

Desde el 21/12/2026, el visor usa exclusivamente la capa oficial `Emergencias/EMERGENCIAS_SINPAD/MapServer/0/query` de INDECI para los puntos de emergencia (desde 01/10/2026). Se consulta el inventario de OBJECTID y se validan los bloques de 500 antes de reemplazar el conjunto. El último día de ocurrencia publicado es distinto de la fecha de consulta. Se cuentan registros geográficos, no necesariamente códigos SINPAD únicos. No se fusionan con los reportes COEN históricos, que permanecen en `events` y `coenSnapshots` de la base original. La serie nueva se guarda en `geoSinpadEvents`; el visor y CSV usan esta serie. Los PDF INDECI son complementarios. Si no hay respuesta, se conserva el último conjunto GeoSINPAD válido, o se indica primera consulta pendiente. Respaldo: `python tools/capture_coen.py /tmp/coen-sources.json`, rama `coen-source-cache`, clave `geosinpad`.
