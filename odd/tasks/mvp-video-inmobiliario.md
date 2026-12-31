# MVP Video Inmobiliario — Documento ODD

Proyecto: `video-inmobiliario/`
Clasificación: **GRANDE** (varias piezas y varias sesiones).
Estado: FASE 2 implementada (T1–T7 y T9 implementadas; pendiente verificación en contenedor Docker).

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
- CA1.4 — Duración objetivo seleccionable entre 30 y 60 segundos; el render ajusta escenas para alcanzar el tiempo elegido (L11).
- CA1.5 — El video generado queda disponible para descargar desde la página.
- CA1.6 — Al enviar el formulario, el servidor devuelve el `job_id`.
- CA1.7 — La página consulta el estado del trabajo cada 2 s; estados posibles: `queued`, `processing`, `done`, `error`.
- CA1.8 — Al arrancar la app, los trabajos que quedaron en 'processing' pasan a 'error' con mensaje 'interrumpido por reinicio'. (L4)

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

### S9 — Fotogramas de depuración (A9)
Cita literal:
> "Por cada escena con texto, el render guarda un fotograma en data/jobs/<job_id>/debug/ para revisión visual; el sistema no declara el texto 'legible' sin generarlos." (L3)

Criterios de aceptación:
- CA9.1 — El render genera un fotograma (.jpg) por cada escena con texto en la subcarpeta `debug/`.
- CA9.2 — La generación de estos fotogramas es obligatoria para considerar el proceso exitoso.

### S10 — Texto dinámico para video vertical
Cita literal:
> "el texto que se inyecta en el video debe tener transiciones, animaciones y dependiendo al texto escrito por el usuario debe poder dividirse en frases cortas y que durante el video aparezcan como para leer durante todo el video de forma dinamica y con impacto, letras que llaman la atencion de color blanco sin fondo negro pero proporcional para un celular para video rapidos ese texto segun a la descripcion"

Criterios de aceptación:
- CA10.1 — La descripción se divide automáticamente en frases de hasta 54 caracteres y líneas de hasta 22 caracteres.
- CA10.2 — Las frases aparecen secuencialmente con tiempo de lectura y transiciones animadas de entrada/salida.
- CA10.3 — El texto es blanco, de tamaño legible en celular, sin caja de fondo y con contorno/sombra para contraste.
- CA10.4 — Los fotogramas de depuración mantienen el texto visible sin depender de la animación.

### S11 — Estructura promocional y contacto persistente
Cita literal:
> "quiero que tenga una estrutura llamativa, tipo viral, al entrar un texto mas grande, como titulo principal, sobre el contexto que ahora cambie del contexto sea como un formulario: tiene titulo: Venta (casa/departamento/terreno); el precio que sea opcional decidir si o no ponerlo; UBicacion; numero de contacto telefono; ademas durante todo el video que aparezca el numero de telefono en la parte superior con animacion, y que tambien tenga; el nombre del asesor en este caso: Grima romero Agente; y que tambien tenga adjetivos como para vender, para seleccionar como Oportunidad unica, inversion, calidad, bienestar, acogedor,etc mas frases para llamar la atencion, y para que sea viral"

Criterios de aceptación:
- CA11.1 — El formulario captura casa, departamento, terreno u hotel; ubicación, detalles adicionales opcionales, teléfono, asesor, descripción opcional y frases promocionales seleccionables; el precio solo se incluye si se activa.
- CA11.6 — El usuario puede agregar y quitar frases promocionales; su lista personalizada se conserva en el navegador para futuros videos y las frases seleccionadas se aceptan en la API.
- CA11.2 — El video abre con un título principal de mayor tamaño y un gancho seleccionado.
- CA11.3 — El teléfono aparece solo como número en la parte superior; el asesor aparece como marca de agua animada durante todo el video.
- CA11.4 — El guion ordena gancho, beneficios, datos del inmueble y llamada a la acción.
- CA11.5 — El teléfono aparece de nuevo como título grande en la escena final.

### S12 — Duración objetivo configurable
Cita literal:
> "que el video pueda durar entre 30sec y 1minuto"

Criterios de aceptación:
- CA12.1 — El formulario permite seleccionar una duración objetivo entre 30 y 60 segundos.
- CA12.2 — La API rechaza duraciones fuera del rango y guarda la selección con el trabajo.
- CA12.3 — El guion repite escenas cuando falta material y ajusta su duración al objetivo, conservando el gancho, las frases elegidas, los datos del inmueble y la llamada a la acción.
- CA12.4 — El video generado dura el tiempo seleccionado, con tolerancia de un segundo.

### S13 — Animación y estilo profesional
Cita literal:
> "el titulo debe ser animado en modo zoom, hasta crecer poco a poco, y que tenga un margen de sangria profesional y apto para los videos, el numero de telefono no tiene que decir 'whatsapp' solo el numero, donde dice grima romero debe aparecer y desaparecer en todas partes del video como una marca de agua sutil"

Criterios de aceptación:
- CA13.1 — El título de apertura crece progresivamente con animación de zoom.
- CA13.2 — Título, subtítulos y datos respetan márgenes seguros; el título y los textos destacados usan animaciones distintas.
- CA13.3 — El teléfono se renderiza sin prefijo o etiqueta, en blanco con contorno y sombra para contraste.
- CA13.4 — El asesor aparece y desaparece periódicamente como marca de agua sutil en posiciones seguras durante el video.
- CA13.5 — El texto conserva blanco como color base y usa un acento cálido discreto para destacar frases.
- CA13.6 — El teléfono de la parte superior usa una fuente un poco más grande y entra con un fundido, un leve desplazamiento y un zoom sutil.

### S14 — Detalles opcionales y cierre con teléfono
Cita literal:
> "no aparece la opcion de venta hotel, ademas de una opcion opcional como detalles para poner algun detalle extra del terreno opcional, y el numero de telefono tiene que aparecer tambien al final del video a modo de titulo pero para terminar en grande, corrigelo"

Criterios de aceptación:
- CA14.1 — El selector muestra la opción “Venta de hotel”.
- CA14.2 — El formulario acepta detalles adicionales opcionales y el guion los agrega cuando se proporcionan.
- CA14.3 — El video termina con el teléfono en una escena grande y animada.

### S15 — Apertura con título y ubicación legibles
Cita literal:
> "la letra del titulo de 'Venta de casa . oportunidad unica' tiene que estar mas al centro con sangria entre los bordes del texto y la pantalla, ademas que aparezca como zoom, el titulo, el nombre de venta de casa/terreno/departamento/hotel + el lugar la ubicacion"

Criterios de aceptación:
- CA15.1 — El tipo de inmueble, la ubicación y el gancho aparecen en la apertura.
- CA15.2 — Título, ubicación y gancho se centran en líneas ajustadas al ancho con márgenes seguros.
- CA15.3 — El título crece progresivamente con zoom sin recortarse en el video vertical.

---

## Tasks

### T1 — Scaffold, Docker y control de versiones
- Specs: S6, S7, S8
- Alcance: crear estructura de carpetas y archivos esqueleto; `requirements.txt`; `Dockerfile`; `docker-compose.yml`; `.gitignore`; `AGENTS.md`; `README.md`; `git init`.
- Verificación: `docker compose build` **(no verificado: sin daemon)**; venv Python 3.12 verificado.
- Commit: `T1 = 0b28d9c`

### T2 — `app/jobs.py` (estado de trabajos y cola)
- Specs: S1 (CA1.2/1.8), S6 (CA6.4)
- Alcance: crear trabajo (`uuid4`), `data/jobs/<job_id>/`, `status.json`; cola simple de un worker.
- Verificación: tests deterministas (6 passed).
- Commit: `T2 = 3581fa0`

### T3 — `app/render.py` (FFmpeg: 9:16, duración 1–2 min, zoom, overlay, debug frames)
- Specs: S1 (CA1.2/1.3/1.4), S2 (CA2.3), S3 (CA3.1/3.2), S7 (CA7.3), S9 (CA9.1/9.2)
- Alcance: construir video 9:16 con FFmpeg; Ken Burns; overlay DejaVu Sans Bold; debug frames en `debug/`.
- Verificación: tests de integración con `ffprobe` (duración, resolución, existencia de archivos).
- Commit: `T3 = 904f52a`

### T4 — `app/script.py` (guion desde la descripción)
- Specs: S2 (CA2.2), S3 (CA3.2)
- Alcance: segmentar descripción en frases legibles + guion de portada.
- Verificación: tests deterministas de segmentación.
- Commit: `T4 = 83667b5`

### T5 — `app/main.py` (rutas FastAPI + validación de subida)
- Specs: S1 (CA1.1/1.5/1.6/1.7), S4 (CA4.1–4.6), S5 (CA5.1/5.2)
- Alcance: API endpoints (`/api/jobs`, `/api/jobs/{job_id}`, `/api/jobs/{job_id}/video`, `/api/config`), validación de tipo real por magic bytes, límites, `job_id`, protección path traversal.
- Verificación: `tests/test_main.py` **(pendiente de ejecutar en entorno con pytest/Docker)**.

### T6 — `app/static/index.html` (UI mobile-first)
- Specs: S7 (CA7.2), S1 (CA1.1/1.5/1.7), S5 (CA5.1/5.2)
- Alcance: Panel Observa1 para usuarios no técnicos en HTML/CSS/JS vanilla mobile-first con carga/reordenamiento de imágenes o videos, apartado `Contexto` (cadena de texto), botón `Generar`, polling cada 2 s, previsualización y descarga del video compacto.
- Verificación: Cubierto en `tests/test_main.py` y revisión manual en navegador **(pendiente)**.

### T7 — `tests/` (suite completa)
- Alcance: consolidar `test_jobs.py`, `test_render.py`, `test_script.py` y `test_main.py`.
- Verificación: **(pendiente de ejecutar en Docker/pytest)**.

### T8 — Cierre y verificación e2e
- Alcance: `music/`, README, runbook.
- Commit: `T8 = <pendiente>`

### T9 — Recuperación de trabajos interrumpidos (L4)
- Specs: S1 (CA1.8)
- Alcance: `app/jobs.py` limpia trabajos en `processing` al iniciar.
- Commit: `T9 = dfb705c`

### T10 — Frases animadas para celular (L5)
- Specs: S2 (CA2.2/2.3), S3 (CA3.2), S10
- Alcance: frases cortas de lectura rápida; texto blanco sin caja, contorno/sombra y animación de entrada/salida; conservar texto visible en fotogramas de depuración.
- Verificación: pruebas deterministas de segmentación y render FFmpeg.

### T11 — Anuncio estructurado y contacto persistente (L6)
- Specs: S5, S10, S11
- Alcance: reemplazar el contexto como eje del formulario por los datos del inmueble; añadir ganchos seleccionables, título de apertura y overlay global animado para teléfono/asesor.
- Verificación: pruebas de formulario/API, guion y render con datos de contacto.

### T12 — Duración objetivo configurable (L7)
- Specs: S1 (CA1.4), S12
- Alcance: exponer un control de 30–60 segundos; validar y guardar el objetivo en la API; repetir escenas y distribuir sus tiempos para alcanzar la duración seleccionada.
- Verificación: pruebas deterministas para 30 y 60 segundos y validación de límites en la API.

### T13 — Estilo y marca de agua (L8)
- Specs: S10, S11, S13
- Alcance: animar el título con zoom progresivo; añadir márgenes seguros y acentos de color; quitar la etiqueta del teléfono y hacer pulsar al asesor como marca de agua.
- Verificación: pruebas de filtros FFmpeg, contenido del overlay, opción hotel y render de escenas con título.

### T14 — Detalles del inmueble y cierre de contacto (L9)
- Specs: S11, S14
- Alcance: capturar detalles opcionales de la propiedad y generar una escena final con el teléfono destacado.
- Verificación: pruebas de formulario/API, guion y render de la escena final.

### T15 — Apertura legible con ubicación (L10)
- Specs: S13, S15
- Alcance: centrar título y gancho con ancho de línea seguro; incluir la ubicación en la apertura y conservar el zoom progresivo.
- Verificación: pruebas de segmentación, filtros de texto y render de una escena de apertura.

### T16 — Biblioteca de frases promocionales personalizable (L12)
- Specs: S11 (CA11.1/11.6)
- Alcance: permitir agregar, quitar y restaurar frases; guardar la biblioteca en el navegador y aceptar frases personalizadas en la API y el guion.
- Verificación: pruebas deterministas para frases personalizadas en guion/API y contenido de la interfaz.

### T17 — Entrada sutil del teléfono superior (L13)
- Specs: S11 (CA11.3), S13 (CA13.6)
- Alcance: aumentar moderadamente el tamaño del teléfono y animar su entrada con fundido, desplazamiento corto y crecimiento progresivo.
- Verificación: prueba determinista del filtro FFmpeg del overlay de contacto.

---

## Log

### L1 — Petición original
(Omitido por brevedad en este bloque, ver historial)

### L2 — F1 completo
(Omitido por brevedad en este bloque, ver historial)

### L3 — A9 y Depuración
"A9 no está cubierto por ninguna Spec." (Asociado a S9 y T3)

### L4 — Recuperación por reinicio
"Al arrancar la app, los trabajos que quedaron en 'processing' pasan a 'error' con mensaje 'interrumpido por reinicio'." (Asociado a S1.8 y T9)

### L5 — Texto dinámico y legible en celular
"el texto que se inyecta en el video debe tener transiciones, animaciones y dependiendo al texto escrito por el usuario debe poder dividirse en frases cortas y que durante el video aparezcan como para leer durante todo el video de forma dinamica y con impacto, letras que llaman la atencion de color blanco sin fondo negro pero proporcional para un celular para video rapidos ese texto segun a la descripcion" (Asociado a S10 y T10)

### L6 — Formulario promocional y contacto permanente
"quiero que tenga una estrutura llamativa, tipo viral, al entrar un texto mas grande, como titulo principal, sobre el contexto que ahora cambie del contexto sea como un formulario: tiene titulo: Venta (casa/departamento/terreno); el precio que sea opcional decidir si o no ponerlo; UBicacion; numero de contacto telefono; ademas durante todo el video que aparezca el numero de telefono en la parte superior con animacion, y que tambien tenga; el nombre del asesor en este caso: Grima romero Agente; y que tambien tenga adjetivos como para vender, para seleccionar como Oportunidad unica, inversion, calidad, bienestar, acogedor,etc mas frases para llamar la atencion, y para que sea viral" (Asociado a S11 y T11)

### L7 — Duración del anuncio configurable
"que se pueda gestionar el tiempo de 1min a 2min se pueda gestionar" (Asociado a S1 CA1.4, S12 y T12). Se acordó que la duración elegida es objetivo y que se repiten escenas si falta material.

### L8 — Animaciones y estilo profesional
"el texto que sale en la pantalla tiene que tener diferentes animaciones el titulo debe ser animado en modo zoom, hasta crecer poco a poco, y que tenga un margen de sangria profesional y apto para los videos, el numero de telefono no tiene que decir 'whatsapp' solo el numero, donde dice grima romero debe aparecer y desaparacer en todas partes del video como una marca de agua sutil, ademas corregir en las opciones de venta de texto del titulo de venta de /casa/departamento/ terreno u hotel, y que parezca profesional, que los colores de las fuente sean blancos por defecto pero que pueda ser parte a las imagenes en color, colores sin romper el estilo, del texto y profesional" (Asociado a S11 y S13).

### L9 — Detalles opcionales y teléfono final
"no aparece la opcion de venta hotel, ademas de una opcion opcional como detalles para poner algun detalle extra del terreno opcional, y el numero de telefono tiene que aparecer tambien al final del video a modo de titulo pero para terminar en grande, corrigelo" (Asociado a S11 y S14).

### L10 — Título centrado, ubicación y teléfono sin etiqueta
"en la imagen la letra del titulo de 'Venta de casa . oportunidad unica' tiene que estar mas al centro con sangria entre los bordes del texto y la pantalla, ademas que aparezca como zoom, el titulo, el nombre de venta de casa/terreno/departamento/hotel + el lugar la ubicacion, ademas corrige la parte de arriba del numero donde dice 'whatsap: [número omitido]' a únicamente el número, corrigelo y asegura la calidad" (Asociado a S13 y S15).

### L11 — Duración, teléfono predeterminado y calidad visual
"que el video pueda durar entre 30sec y 1minuto, que por defecto este escrito el numero de telefono de 978593996, y que el texto de los videos se vean mejor en definicion y con transiciones fluida"
(Actualiza S12; el teléfono predeterminado es 978593996 y se suavizan las transiciones y la codificación del video.)

### L12 — Biblioteca de frases editable y persistente
"sobre las frases para destacar que se puedan agregar mas frases o quitar frases que no quieras ademas que se pueda personalizar las frases para futuros videos: dejar frases como: Oportunidad única, Invierte con visión, Listo para construir, Espacios para crecer, Una inversión inteligente, Ubicación estratégica, Cerca de lo que necesitas, Rodeado de oportunidades, Pensado para tu futuro, Invierte en tu futuro, Invierte hoy, construye mañana, con todas estas frases pero que se puedan personalizar otras frases mas y agregar y que sea persistente las frases que se quiera"
(Asociado a S11 y T16; la lista inicial usa la ortografía corregida “Una inversión inteligente”.)

### L13 — Teléfono superior más visible y animado
"quiero que el numero que aparece en la parte superior sea un poco mas grande y tenga animaciones donde entra el numero de telefono mas grande que se note sutilmente"
(Asociado a S11, S13 y T17.)

### L14 — TikTok directo y Buffer en espera
"subir directamente a TikTok como borrador... y además soportar publicación directa según la guía oficial... Buffer en espera"
(Asociado a la integración Publisher: OAuth con PKCE, borrador con `video.upload`, Direct Post con `video.publish`, Query Creator Info y consentimiento explícito en UI; Buffer conservado pero inactivo.)

### L15 — Despliegue en Hostinger VPS IaaS
"ahora quiero que este programa se pueda subir a un vps de hostinger a una IaaS para que funcione todo bien"
(Se añade bootstrap de VPS Ubuntu/Debian, generación/validación de `.env` de producción, despliegue automático y manual por SSH/rsync, proxy Caddy opcional con HTTPS automático y callbacks `/tiktok/callback` al Publisher, y guía `deploy/HOSTINGER_VPS.md`.)
