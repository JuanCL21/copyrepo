# CopyRepo UI (v1)

Interfaz web local para personas sobre el motor determinista de **CopyRepo v0.3.0**. Consume `copyrepo` como caja negra (`run_audit`, modelos Pydantic v2, `SQLiteCache` y `formatter`) sin modificar ningún archivo de `src/copyrepo/`.

## Cómo arrancar

```powershell
uv sync --extra ui
uv run --extra ui copyrepo-ui
```

Opciones de línea de comandos:
- `--port <numero>` — Puerto local sobre `127.0.0.1` (por defecto `8765`). Si está ocupado, termina con mensaje claro sugiriendo `--port`.
- `--no-open` — Inicia el servidor sin abrir automáticamente el navegador.
- `Ctrl+C` — Cancela de inmediato cualquier auditoría activa antes de cerrar el servidor.

## Qué hace (v1)

- **Nivel 1 — Mesa de auditoría (`Audit Workbench`):** Búsqueda paralela de 1 a 5 capacidades (1 a 3 consultas por capacidad), ejemplos reales que solo rellenan el formulario, ejecución asíncrona con progreso por `SSE` y botón de cancelación real (`asyncio.Task.cancel()`).
- **Barra de Ensayo `35 / 30 / 20 / 15`:** Escala `0–100` 1:1 sin comprimir segmentos positivos, con superposición rayada de deducciones desde `max(0, puntaje_final)` hasta la suma de positivos, banderas explicadas en español claro y desglose completo de señales e higiene en raíz.
- **Nivel 2 — Modos de decisión:**
  - **Comparar (2–3 repos):** Matriz lado a lado con diferencias por dimensión, seguridad, higiene y espacio reservado para señales `v0.4`.
  - **Historial:** Hasta 50 auditorías guardadas localmente en `~/.cache/copyrepo/ui_workspace.json` para reabrir sin gastar cuota de API.
  - **Lista corta:** Repositorios preseleccionados con notas técnicas persistentes.
  - **Exportar:** Salidas literales de `copyrepo.formatter` (`prompt` y `compact` con medidor `/ 1800 caracteres`, `human` y `json`).
  - **Paleta rápida (`Ctrl+K`):** Salto por teclado entre vistas, exportaciones y ejemplos.
- **Nivel 3 — Ajustes, Credenciales y Diagnóstico (`Doctor`):**
  - **Credenciales solo escritura:** Ingreso seguro de `GITHUB_TOKEN` (validado en vivo contra `GET /rate_limit` con cuota `> 60/h` y guardado en el almacén del sistema mediante `keyring` bajo servicio `"copyrepo"`, usuario `"GITHUB_TOKEN"`). Prioridad estricta: **variable de entorno > `.env` > almacén del sistema (`keyring`)**. El valor del token nunca vuelve al navegador ni se guarda en archivos del repositorio.
  - **`ECOSYSTEMS_MAILTO`:** Correo de contacto no secreto almacenado en `defaults` de `~/.cache/copyrepo/ui_workspace.json`.
  - **Diagnóstico y caché:** Cuota restante de GitHub Core, latencia de proveedores, limpieza de expirados en caché SQLite (`purge_expired`) y filtros por defecto.
- **Seguridad y privacidad local:** Bind exclusivo en `127.0.0.1`, validación estricta de `Host` (`127.0.0.1`, `localhost`, `[::1]`) en todas las rutas y `Origin` coincidente en toda mutación (`403`), cero cabeceras CORS y fuentes `IBM Plex Sans/Mono` servidas localmente en `.woff2` (licencia `OFL.txt`, cero CDNs).

## Qué no hace (v1)

- No usa LLMs ni altera puntajes, filtros o rankings del núcleo.
- No muestra, lee al cliente ni edita valores secretos de `.env`.
- No ejecuta SQL directo sobre `cache.db` ni ofrece vaciado destructivo de toda la caché (`CG-02`).
- No trunca jamás identificadores `owner/repo` en tablas, comparativas ni exportaciones.
- No incluye selector multi-idioma (v1 opera en español con textos centralizados en `strings.es.js` y `messages.py`).
- No está diseñada para exposición en red pública ni uso multiusuario remoto.

## Core Gaps registrados (`CG-01` .. `CG-05`)

| ID | Brecha detectada en `copyrepo` v0.3.0 | Manejo en UI v1 |
| :--- | :--- | :--- |
| `CG-01` | `run_audit()` no emite callbacks de progreso por candidato/sub-fase. | Ejecuta `run_audit` íntegro en `asyncio.Task`, emite latidos `SSE` con cronómetro real y permite cancelación inmediata. |
| `CG-02` | `SQLiteCache` expone `purge_expired()`, pero no `stats()` ni `clear_all()`. | Muestra tamaño en disco de `cache.db`, modo WAL y botón de limpieza de expirados sin tocar el esquema SQL. |
| `CG-03` | `AuditRequest` aún no soporta `--profile library\|app\|hardware` ni modo `Firmware`. | Introspecciona `AuditRequest.model_fields`; muestra `Aplicación (v0.4)` y `Hardware / Firmware (v0.4)` listos para activarse solos en v0.4. |
| `CG-04` | Faltan señales anti-estrellas-falsas y comunidad (`contributors_count`, `STAR-ANOMALY`, HN). | Reserva la sección de comunidad en desglose y comparador, e incluye explicación humana de `STAR-ANOMALY`. |
| `CG-05` | `scoring._STACK_ALIASES` no incluye aún `c`, `cpp`, `c++`, `swift`, `elixir`, `dart`, `scala`. | Muestra aviso informativo cuando se eligen esos stacks indicando que los +5 pts de encaje llegarán en v0.4. |
| `CG-06` | El núcleo (CLI y MCP) aún no lee el almacén del sistema (`keyring`). | El `GITHUB_TOKEN` guardado desde la UI aplica automáticamente a `run_audit` y `doctor` en la UI, pero CLI/MCP siguen leyendo únicamente `env` / `.env` hasta v0.4. |
