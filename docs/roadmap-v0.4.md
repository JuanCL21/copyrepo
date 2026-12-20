# copyrepo v0.4 — mejoras de señales y perfiles (input para AI Kit)

Objetivo: que copyrepo elija mejores repositorios sin IA, con señales más difíciles de inflar, y que funcione también para necesidades que no son librerías (hardware/firmware, herramientas de escritorio).

Uso: `aikit run --target C:\dev\activos\copyrepo --idea-file docs/roadmap-v0.4.md --from architect`

## Estado actual (v0.3.0, verificado en el código)

- Ya es determinista: GitHub Search → ecosyste.ms (paquete, descargas, dependientes) → deps.dev (Scorecard, OSV, licencia) → rúbrica 0–100 (mantenimiento 35, adopción 30, encaje 20, legal/seguridad 15) con penalizaciones `STALE`, `TOS-RISK`, `UNOFFICIAL`, `OFF-DOMAIN`.
- Caché SQLite 24 h, concurrencia acotada, salida compacta ≤1800 caracteres, CLI + MCP (`audit_capabilities`), benchmark dorado de 12 casos (`evals/benchmark.py`).

## Hallazgos

1. **Bug — stack C/C++ y otros nunca puntúan "stack match".** `scoring._STACK_ALIASES` no tiene `c`, `cpp`, `c++`, `swift`, `elixir`, `dart`, `scala`, aunque `providers/github._STACK_TO_GH_LANGUAGE` sí los mapea. Resultado: −5 pts de encaje a todo repo de firmware/C++.
2. **Adopción depende de estrellas y forks** cuando no hay paquete registrado (55/45). Las estrellas se pueden inflar: un estudio de 2024 encontró ~6 M de estrellas sospechosas en ~18 600 repos.
3. **Sin señales de comunidad real:** contribuidores, factor bus, respuesta a issues, watchers.
4. **Sin "opiniones" externas.** No hay ninguna señal de menciones fuera de GitHub.
5. **Todo lo que no es paquete cae en `Source-Only` (4/20 pts).** Un proyecto de firmware excelente (PlatformIO/Arduino, KiCad) queda castigado por diseño.
6. **Scorecard solo llega vía deps.dev.** Si deps.dev no conoce el proyecto, se usa un valor neutro (3/6).
7. **El regex `TOS-RISK` no cubre evasión de detección** (`undetected`, `anti-cheat bypass`, `humanize input to avoid detection`). Esos repos deben marcarse, no recomendarse por defecto.

## Requisitos (must)

1. Corregir `_STACK_ALIASES` y derivarlo de una única tabla compartida con `github.py`. Test que falle si las dos tablas divergen.
2. **Señales de confianza baratas** (1–2 llamadas extra por candidato, solo para la shortlist):
   - `contributors_count` con `GET /repos/{o}/{r}/contributors?per_page=1&anon=1` leyendo el header `Link` (último page).
   - `subscribers_count` del `GET /repos/{o}/{r}` que ya se usa al hidratar.
   - Ratio forks/estrellas y watchers/estrellas → flag `STAR-ANOMALY` cuando estrellas > 1000 y (forks/estrellas < 0.02 o contribuidores ≤ 2).
   - Repartir adopción sin paquete: estrellas 30 %, forks 30 %, contribuidores 25 %, watchers 15 %.
3. **Perfiles de dominio** `--profile library|app|hardware` (MCP: `profile`), default `library`:
   - `hardware`: detectar en root `platformio.ini`, `library.properties`, `library.json`, `*.ino`, `CMakeLists.txt`, `*.kicad_pro`, `boards/`, `firmware/`; topics `arduino`, `esp32`, `rp2040`, `stm32`, `usb-hid`, `firmware`. Nuevo modo de integración `Firmware` con base 11/20. `min_stars` por defecto 10.
   - `app`: premia releases con binarios (GitHub Releases assets) y Docker.
4. **Scorecard directo** como fallback: `GET https://api.scorecard.dev/projects/github.com/{o}/{r}` cuando deps.dev no devuelva score.
5. **Releases sin paquete:** `GET /repos/{o}/{r}/releases/latest` para `latest_release_at` cuando ecosyste.ms no tenga registro.
6. Ampliar `_TOS_RISK_RE` con términos de evasión de detección/anti-cheat y añadir el caso al benchmark (debe salir con `TOS-RISK`).
7. Cada cambio mantiene: salida compacta ≤1800 chars, `uv run pytest -q` verde, `uv run python evals/benchmark.py --offline` sin regresiones.

## Requisitos (should)

- **Menciones externas** (opcional, `--signals hn`): Hacker News vía `https://hn.algolia.com/api/v1/search?query=<owner/repo>&tags=story` → `hn_points_total`, `hn_stories`. Suma hasta +3 en adopción. Sin clave, cacheado 7 días.
- **Listas curadas:** `awesome.ecosyste.ms` como fuente extra de descubrimiento y señal "aparece en N awesome-lists".
- **Respuesta a issues:** ratio cerrados/abiertos de los últimos 90 días con dos búsquedas `is:issue` (cuenta contra el límite de 30 búsquedas/min; solo top_k final).
- Columna corta en la tabla para `contributors` y el nuevo flag.

## Fuera de alcance

- Cualquier LLM dentro de copyrepo (sigue 100 % determinista).
- Scraping de HTML de GitHub (página "Used by") o de Reddit.
- Muestreo de stargazers (caro en rate limit; considerar en v0.5).
- UI.

## Criterios de éxito

- `copyrepo audit --target "hid:usb hid mouse,rp2040 hid" --stack cpp --profile hardware --format json` devuelve candidatos con `integration_mode: Firmware` y stack match aplicado.
- Un repo con muchas estrellas y 1–2 contribuidores aparece con `STAR-ANOMALY` en un test con fixtures.
- Benchmark offline: los 12 casos actuales siguen pasando.

## Referencias

- Ideas a tomar de `repo-trust` (federar Scorecard/deps.dev/OSV, detección de estrellas falsas): https://docs.rs/crate/repo-trust/latest
- Scorecard REST API: https://api.scorecard.dev

## Estado de implementación (rama `core-v0.4`)

- **Implementado (`must`):**
  1. Tabla única de stacks en `src/copyrepo/stacks.py` compartida por `providers/github.py` y `scoring.py` (+ test de no divergencia).
  2. Señales de confianza solo para el top final (`top_k`): `contributors_count` vía header `Link`, `subscribers_count`, flag `STAR-ANOMALY` y reparto de adopción sin paquete `30/30/25/15`.
  3. Perfiles `library|app|hardware` en `AuditRequest`, CLI (`--profile`) y MCP (`profile`), con modo `Firmware` (base 11/20, `min_stars` 10 por defecto en `hardware`) y boost de releases con binarios + Docker en `app`.
  4. Fallback directo a `https://api.scorecard.dev/projects/github.com/{o}/{r}` (cacheado) cuando `deps.dev` no tiene puntaje.
  5. `latest_release_at` y detección de `assets` desde `GET /repos/{o}/{r}/releases/latest` (cacheado) cuando falta release en `ecosyste.ms` o `profile == "app"`.
  6. `_TOS_RISK_RE` ampliado con evasión de detección / anti-cheat + guardia en `evals/benchmark.py`.
- **Pendiente (`should`, diferido a v0.5):**
  - Menciones externas en Hacker News (`--signals hn`, cache 7 días).
  - Descubrimiento extra vía `awesome.ecosyste.ms`.
  - Ratio cerrados/abiertos de issues de los últimos 90 días.
  - Columna corta adicional en la tabla compacta para `contributors`.
