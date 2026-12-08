# MVP Video Inmobiliario — Documento ODD

Proyecto: `video-inmobiliario/`
Clasificación: **GRANDE** (varias piezas y varias sesiones).
Estado: FASE 2 en curso (T1 y T2 hechas).

---

## Specs

Cada spec cita frases literales de la petición y los criterios de aceptación (CA) numerados.

### S1 — Flujo de subida + generación funcional (MVP end-to-end)
Cita literal:
> "Necesito que la generación de videos y la subida de imágenes, con un texto de descripción funcionen."
> "Diseñar un sistema que reciba imágenes/videos y una descripción en texto, y genere automáticamente un video publicitario vertical (9:16) de menos de 60 segundos para ventas inmobiliarias, listo para publicar en redes sociales."

Criterios de aceptación:
- CA1.1 — Existe una página web que permite subir varios archivos (imágenes y/o videos) junto con una descripción en texto.
- CA1.2 — Tras enviar, el sistema genera automáticamente un archivo de video reproducible.
- CA1.3 — El video resultante es vertical 9:16 (por defecto 1080x1920).
- CA1.4 — Duración total del video < 60 segundos.
- CA1.5 — El video generado queda disponible para descargar desde la página.
- CA1.6 — Al enviar el formulario, el servidor devuelve el `job_id`.
- CA1.7 — La página consulta el estado del trabajo cada 2 s; estados posibles: `queued`, `processing`, `done`, `error`.

### S2 — El texto no se escribe manualmente; el sistema lo agrega legible
Cita literal:
> "El texto no se escribe en la pantalla; el modelo automáticamente lo agrega al video, de forma que se pueda leer."

Criterios de aceptación:
- CA2.1 — El usuario NO ingresa texto por escena ni posiciona el texto manualmente.
- CA2.2 — A partir de la descripción, el sistema genera automáticamente el guion/texto a mostrar (`app/script.py`).
- CA2.3 — El texto se renderiza sobre el video con fuente legible (DejaVu Sans Bold) y contraste suficiente.

### S3 — MVP simple con zoom/movimiento y guion colocado
Cita literal:
> "Quiero un MVP básico y simple, de forma que se pueda probar la subida de imágenes y/o video, el texto, y que se puedan crear los videos con efectos de zoom o movimiento, y que el texto/guion a partir de la descripción sea colocado en el video creado."

Criterios de aceptación:
- CA3.1 — Cada imagen aparece con un efecto de zoom o movimiento (estilo Ken Burns / pan).
- CA3.2 — El guion derivado de la descripción aparece colocado (superpuesto) en el video creado.

### S4 — Validación de la subida (F1)
Cita literal:
> "Formatos aceptados: jpg, jpeg, png, webp, mp4, mov. Otros formatos se rechazan con un mensaje claro en español."
> "Máximo 20 archivos y 100 MB por archivo (configurable por variable de entorno)."
> "Validar el tipo real del archivo (no solo la extensión), guardar con nombres propios generados por el servidor (no el nombre original) y evitar path traversal. Al enviar, devuelve el job_id; la página consulta el estado cada 2 s (queued, processing, done, error)." (L2)

Criterios de aceptación:
- CA4.1 — Se aceptan los formatos jpg, jpeg, png, webp, mp4, mov.
- CA4.2 — Otros formatos se rechazan con un mensaje claro en español.
- CA4.3 — Máximo 20 archivos y máximo 100 MB por archivo, ambos configurables por variable de entorno.
- CA4.4 — Se valida el tipo REAL del archivo (magic bytes / ffprobe), no solo la extensión.
- CA4.5 — Los archivos se guardan con nombres propios generados por el servidor (no el nombre original del archivo).
- CA4.6 — Se evita path traversal: el nombre de origen nunca se usa como ruta en el sistema de archivos.

### S5 — Formulario y campos (F1)
Cita literal:
> "Formulario con: archivos (varios, imágenes y/o videos; el orden de selección define el orden del video), título, precio, ubicación, teléfono y descripción del inmueble (texto libre)."

Criterios de aceptación:
- CA5.1 — El formulario incluye: archivos (múltiple), título, precio, ubicación, teléfono y descripción (texto libre).
- CA5.2 — El orden de selección de los archivos define el orden de aparición en el video.

### S6 — Arquitectura obligatoria (monolito modular)
Cita literal:
> "Monolito modular, sin microservicios: video-inmobiliario/ - AGENTS.md - odd/tasks/ - app/main.py (rutas FastAPI) - app/jobs.py (estado de trabajos y cola) - app/script.py (guion a partir de la descripción) - app/render.py (FFmpeg) - app/static/index.html (página web) - tests/ - music/ (track.mp3 opcional) - data/ (trabajos generados; en .gitignore) - requirements.txt, Dockerfile, docker-compose.yml, .gitignore, README.md"
> "Cada módulo tiene una sola responsabilidad. render.py no conoce FastAPI, para poder extraerlo a un worker más adelante."
> "Sin base de datos: cada trabajo vive en data/jobs/<job_id>/ (job_id = uuid4) con un status.json."

Criterios de aceptación:
- CA6.1 — La estructura de carpetas y archivos coincide con la indicada.
- CA6.2 — `app/render.py` no importa ni depende de FastAPI.
- CA6.3 — Cada módulo tiene una sola responsabilidad.
- CA6.4 — Sin base de datos; cada trabajo vive en `data/jobs/<job_id>/` con `job_id = uuid4` y un `status.json`.

### S7 — Stack y diseño mobile-first
Cita literal:
> "Python 3.12 + FastAPI + uvicorn."
> "Una sola página HTML con CSS y JS vanilla, servida por FastAPI, diseñada mobile-first (sin frameworks de frontend)."
> "FFmpeg y ffprobe para todo el procesamiento de video."

Criterios de aceptación:
- CA7.1 — Backend en Python 3.12 + FastAPI + uvicorn.
- CA7.2 — Una única página HTML con CSS y JS vanilla, mobile-first, sin frameworks de frontend.
- CA7.3 — Todo el procesamiento de video se hace con FFmpeg/ffprobe.

### S8 — Docker
Cita literal:
> "Docker + docker-compose, con ffmpeg y la fuente DejaVu Sans Bold instalados."

Criterios de aceptación:
- CA8.1 — El Dockerfile instala ffmpeg, ffprobe y la fuente DejaVu Sans Bold.
- CA8.2 — `docker-compose.yml` levanta el servicio (web + volumen de `data/`).

---

## Tasks

> Regla de commits: ~400 líneas cambiadas como máximo por commit. Cada tarea termina con el hash del commit.
> Regla ODD: test primero (rojo → verde → refactor) donde exista un test ejecutable y determinista.

### T1 — Scaffold, Docker y control de versiones
- Specs: S6, S7, S8
- Alcance: crear estructura de carpetas y archivos esqueleto; `requirements.txt`; `Dockerfile` (python:3.12-slim + ffmpeg + `fonts-dejavu-core`/DejaVu Sans Bold); `docker-compose.yml`; `.gitignore` (incluye `data/`); `AGENTS.md`; `README.md`; `git init`.
- Verificación: `docker compose build` compila; `docker compose run --rm web ffmpeg -version`, `fc-list | grep -i "dejavu.*bold"`. (En este entorno NO hay daemon Docker → build pendiente; verificado en su lugar el import de `app.main` y `/`, `/health` con venv Python 3.12.)
- Commit: `T1 = 0b28d9c`

### T2 — `app/jobs.py` (estado de trabajos y cola)
- Specs: S1 (CA1.2), S6 (CA6.4)
- Alcance: crear trabajo (`uuid4`), `data/jobs/<job_id>/`, `status.json` con estados (`queued|processing|done|error`); guardar/leer estado; cola simple de un worker (sin DB).
- Verificación (test determinista): crear job en dir temporal → existe `status.json` con `id` y estado `queued`; transición de estado se persiste; cola FIFO con un solo trabajo activo (A10).
- Commit: `T2 = 3581fa0`

### T3 — `app/script.py` (guion desde la descripción)
- Specs: S2 (CA2.2), S3 (CA3.2)
- Alcance: a partir de la descripción (texto libre) generar el guion por escenas (segmentar en frases/bloques cortos y legibles) + guion de portada con título/precio/ubicación/teléfono sin escribir por el usuario.
- Verificación (test determinista): descripción de ejemplo → lista de escenas no vacía, longitudes acotadas, sin caracteres prohibidos para el overlay.
- Commit: `T3 = <pendiente>`

### T4 — `app/render.py` (FFmpeg: 9:16, <60s, zoom/movimiento, overlay de texto)
- Specs: S1 (CA1.2/1.3/1.4), S2 (CA2.3), S3 (CA3.1/3.2), S7 (CA7.3)
- Alcance: construir el video vertical 1080x1920 con FFmpeg; efecto Ken Burns/pan por cada imagen; overlay de texto legible con DejaVu Sans Bold; recorte de duración a <60s; sin dependencia de FastAPI (CA6.2).
- Verificación (test determinista): con 2 imágenes de prueba generar mp4 y comprobar con `ffprobe` que es 9:16 y `duration < 60`.
- Commit: `T4 = <pendiente>`

### T5 — `app/main.py` (rutas FastAPI + validación de subida)
- Specs: S1 (CA1.1/1.5/1.6/1.7), S4 (CA4.1–4.6), S5 (CA5.1/5.2), S6 (CA6.1/6.2/6.4)
- Alcance: `GET /` (sirve `index.html`), `POST /api/jobs` (multipart: archivos ordenados + campos) que **devuelve el `job_id`**, `GET /api/jobs/{id}` (status), `GET /api/jobs/{id}/video` (descarga). Validación de tipo real (magic/ffprobe), límites por env (`MAX_FILES`, `MAX_FILE_MB`), mensajes de error en español, guardado con nombres propios generados por el servidor y protección contra path traversal.
- Verificación (test determinista, TestClient): subir imagen válida → 200 con `job_id`; subir `.txt` renombrado a `.jpg` → 400 con mensaje en español; exceder nº de archivos → 400.
- Commit: `T5 = <pendiente>`

### T6 — `app/static/index.html` (UI mobile-first)
- Specs: S1 (CA1.1/1.5), S3, S4 (CA4.2), S5 (CA5.1/5.2), S7 (CA7.2)
- Alcance: una sola página HTML con CSS/JS vanilla, mobile-first: formulario (archivos múltiples con orden visible, título, precio, ubicación, teléfono, descripción), envío vía `fetch`, sondeo de estado y enlace/descarga del video; mensajes de error en español.
- Verificación (manual en móvil): completar el flujo de punta a punta desde un teléfono y descargar el video.
- Commit: `T6 = <pendiente>`

### T7 — `tests/` (suite determinista end-to-end mínima)
- Specs: S1–S5
- Alcance: consolidar tests de `jobs`, `script`, `render` (ffprobe) y API (`TestClient`); script reproducible `pytest`.
- Verificación: `pytest -q` en verde dentro de Docker.
- Commit: `T7 = <pendiente>`

### T8 — Cierre: `music/` opcional, `AGENTS.md`/`README`, verificación e2e
- Specs: S1 (CA1.1–1.5), S6, S8
- Alcance: soporte de `music/track.mp3` opcional (mezcla de audio); completar `AGENTS.md` y `README.md`; runbook de verificación e2e y reporte de cierre.
- Verificación: flujo completo (subir → generar → descargar) reproducible con evidencia.
- Commit: `T8 = <pendiente>`

---

## Log

### L1 — Petición original (sin editar)

"Necesito que la generación de videos y la subida de imágenes, con un texto de descripción funcionen."

"Diseñar un sistema que reciba imágenes/videos y una descripción en texto, y genere automáticamente un video publicitario vertical (9:16) de menos de 60 segundos para ventas inmobiliarias, listo para publicar en redes sociales."

"El texto no se escribe en la pantalla; el modelo automáticamente lo agrega al video, de forma que se pueda leer."

"Quiero un MVP básico y simple, de forma que se pueda probar la subida de imágenes y/o video, el texto, y que se puedan crear los videos con efectos de zoom o movimiento, y que el texto/guion a partir de la descripción sea colocado en el video creado."

### L2 — F1 completo (aclaración del requisito truncado)

"Validar el tipo real del archivo (no solo la extensión), guardar con nombres propios generados por el servidor (no el nombre original) y evitar path traversal. Al enviar, devuelve el job_id; la página consulta el estado cada 2 s (queued, processing, done, error)."

Specs afectadas: **S1** (nuevos CA1.6, CA1.7) y **S4** (CA4.5 redefinido, nuevo CA4.6). Tarea **T5** actualizada.

---

## Supuestos y pendientes

- Supuesto 1: ejecución principal vía **Docker** (el host tiene Python 3.14.10, no 3.12). El host sí tiene ffmpeg 8.1.3 y ffprobe 8.1.3.
- Supuesto 2: la fuente DejaVu Sans Bold se instala en la imagen Docker (el host no la tiene).
- Supuesto 3: sin publicación automática en redes, sin cuentas de usuario y sin base de datos (MVP).
- Supuesto 4: el despliegue es local/VPS; no se requieren servicios de pago.
- Pendiente P1 — **RESUELTO por L2**: F1 quedó aclarado (validación de tipo real, nombres generados por el servidor, anti path traversal, `job_id` + sondeo cada 2 s).
- Pendiente P2: formato/ubicación exactos del `track.mp3` en `music/` (opcional) para T8.
- Confirmación A10 — "un solo render a la vez": cubierto por **S6** (cita "app/jobs.py (estado de trabajos y cola)") e implementado en **T2** (cola FIFO de un único worker).
- Gap A9 — "fotogramas de depuración": **no está cubierto por ninguna Spec actual** (sin bloqueo para T1/T2; pendiente de definir si se requiere).
