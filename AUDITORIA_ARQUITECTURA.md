# Auditoria Arquitectonica y de Dependencias

## Resultado

El proyecto es un monolito modular en una sola aplicacion FastAPI. Los limites
internos conservan el almacenamiento de trabajos, el guion y el render como
modulos independientes. El render no depende de FastAPI.

## Arquitectura implementada

- `app/main.py`: transporte HTTP, validacion, autenticacion opcional y cola.
- `app/jobs.py`: estado persistente en disco, recuperacion y cola FIFO de un worker.
- `app/script.py`: guion determinista con proveedor IA opcional.
- `app/render.py`: FFmpeg/ffprobe, formato 9:16, texto y fotogramas debug.
- `app/static/index.html`: unica interfaz mobile-first sin framework frontend.
- `app/config.py`: lectura central de variables de entorno.
- `app/models.py`: contratos Pydantic y schemas OpenAPI.
- `data/jobs/<uuid>/status.json`: almacenamiento sin base de datos.

## API publica

Se implemento versionado `/api/v1` conservando `/api` como compatibilidad.
OpenAPI/Swagger esta disponible en `/openapi.json` y `/docs`.

La clave opcional `OBSERVA1_API_KEY` protege el consumo si esta configurada,
mediante `X-Observa1-Api-Key`. CORS se habilita de forma opt-in con
`CORS_ORIGINS`. Los errores HTTP mantienen `detail` en español y el registro
HTTP contiene metodo, ruta, estado y duracion.

## Dependencias verificadas

Stack operativo comprobado en Docker:

| Dependencia | Version final | Funcion |
|---|---:|---|
| Python | 3.12 | Runtime |
| FastAPI | 0.167.0 | API y OpenAPI |
| Uvicorn | 0.56.0 | Servidor ASGI |
| python-multipart | 0.0.34 | Formularios multipart |
| HTTPX | 0.29.0 | Cliente IA opcional |
| Pytest | 9.2.0 | Desarrollo/pruebas |
| FFmpeg | 7.1.6 | Render |
| ffprobe | 7.1.6 | Inspeccion de medios |
| DejaVu Sans Bold | Sistema Debian | Texto quemado |

`pip check` no encontro requisitos rotos. `pip-audit -r requirements.txt`
no encontro vulnerabilidades conocidas al finalizar la auditoria.

## Pruebas realizadas

- 32 pruebas deterministas en `docker compose run --rm web pytest -q`.
- Render real de prueba 1080x1920 con fotogramas de depuracion.
- Cola FIFO de un worker.
- Recuperacion de trabajos interrumpidos.
- Validacion de extensiones, magic bytes y limites.
- Contratos `/api/v1`, clave API opcional y OpenAPI.
- `/health`, `/health/live`, `/health/ready`, `/api/v1/config`.
- `docker compose build` y arranque real mediante Compose.
- `pip check` y auditoria `pip-audit`.

Se corrigio el flujo web para consumir `/api/v1/config` y `/api/v1/jobs`,
y los errores `Failed to fetch` se presentan ahora como problemas de conexion
legibles en español.

## Docker y reproduccion

- `Dockerfile` usa un stage `runtime` y un stage `test`.
- Compose usa el stage `test` por defecto para ejecutar la suite.
- Produccion puede construir `--target runtime`.
- `.dockerignore` excluye datos, repositorio Git y caches locales.
- FFmpeg, ffprobe y la fuente se instalan dentro de la imagen.

## Escalabilidad y limitaciones

El monolito conserva un solo worker en memoria por proceso. El estado de los
trabajos y los archivos siguen siendo persistentes, pero varias replicas no
comparten cola; para despliegues multi-replica debe añadirse una cola externa
durable antes de habilitar replicas.

No hay base de datos ni migraciones por decision deliberada del MVP. No existe
cifrado de archivos en reposo ni almacenamiento distribuido. Las metricas
Prometheus y tracing externo no estan implementados; quedan para una fase con
observabilidad centralizada.

Las rutas legacy `/api` permanecen para compatibilidad. Las nuevas integraciones
deben usar `/api/v1`.
