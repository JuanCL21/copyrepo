"""Centralized Spanish messages, human flag explanations, and Core Gaps registry."""

from __future__ import annotations

from typing import Any

MESSAGES: dict[str, str] = {
    "forbidden_host": "Acceso rechazado: el encabezado Host debe apuntar a loopback local (127.0.0.1, localhost o [::1]).",
    "forbidden_origin": "Acceso rechazado: el encabezado Origin debe coincidir con la interfaz local.",
    "audit_conflict": "Ya hay una auditoría en curso. Cancélala o espera a que termine antes de iniciar otra.",
    "audit_not_found": "No se encontró la auditoría solicitada.",
    "audit_cancelled": "Auditoría cancelada por el usuario.",
    "invalid_payload": "Los parámetros enviados no son válidos.",
    "history_not_found": "No se encontró la entrada en el historial.",
    "shortlist_not_found": "El repositorio no está en la lista corta.",
    "port_in_use": "El puerto {port} ya está ocupado en 127.0.0.1. Ejecuta de nuevo indicando otro puerto con --port <numero>.",
    "stack_alias_notice": "En core v0.3.0 la búsqueda en GitHub filtra por este lenguaje, pero los +5 pts de encaje de stack llegarán en v0.4 (CG-05).",
    "token_malformed": "El token no es válido: debe ser texto ASCII sin espacios ni caracteres de control.",
    "token_invalid": "GitHub rechazó el token o no aplicó autenticación (cuota <= 60/h). El token no se guardó.",
    "token_network_error": "No se pudo contactar a GitHub; el token no se guardó.",
    "token_rate_limited": "GitHub reportó límite de cuota agotado (X-RateLimit-Remaining: 0); el token no se guardó.",
    "token_missing": "No hay ningún GITHUB_TOKEN configurado para probar.",
    "token_saved": "Token verificado y guardado en el almacén del sistema.",
    "token_saved_shadowed": "Guardado en el almacén del sistema, pero en uso: {source_label}. Elimina ese token para usar el guardado.",
    "token_deleted": "Token eliminado del almacén del sistema.",
    "token_deleted_still_active": "Eliminado del almacén del sistema, pero sigue activo el token de: {source_label}.",
    "token_test_ok": "Token válido y operativo.",
    "keyring_unavailable": "Almacén del sistema no disponible.",
    "scan_invalid_url": "URL no permitida. Usa únicamente https://github.com/<owner>/<repo> o https://skills.sh/<owner>/<repo>/<skill> (sin http://, IPs, puertos ni otros dominios).",
    "scan_export_not_found": "No se encontró el escaneo solicitado para exportar.",
    "scan_export_bad_format": "Formato de exportación no válido. Usa 'human' o 'json'.",
}

FLAG_EXPLANATIONS: dict[str, dict[str, Any]] = {
    "TOS-RISK": {
        "label": "Riesgo de bloqueo o términos de servicio",
        "severity": "critical",
        "penalty": -25,
        "detail": "Detecta patrones de self-bot, login por cookies o evasión de controles de plataforma (−25 pts).",
    },
    "OFF-DOMAIN": {
        "label": "Fuera del dominio buscado",
        "severity": "critical",
        "penalty": -25,
        "detail": "El repositorio apunta a otra plataforma competidora distinta de la solicitada (−25 pts).",
    },
    "AGPL": {
        "label": "Licencia copyleft de red (AGPL)",
        "severity": "critical",
        "penalty": -15,
        "detail": "Exige publicar el código fuente si se ofrece como servicio en red; penaliza legal/seguridad salvo que permitas AGPL.",
    },
    "STALE": {
        "label": "Inactivo más de 12 meses",
        "severity": "warning",
        "penalty": -15,
        "detail": "No registra commits recientes en el último año (−15 pts).",
    },
    "UNOFFICIAL": {
        "label": "Integración no oficial",
        "severity": "warning",
        "penalty": -8,
        "detail": "Usa ingeniería inversa, scraping web o API privada sin soporte oficial (−8 pts).",
    },
    "NO-LIC": {
        "label": "Sin licencia SPDX declarada",
        "severity": "warning",
        "penalty": 0,
        "detail": "Sin licencia clara el código tiene derechos reservados por defecto y limita su uso comercial.",
    },
    "ARCHIVED": {
        "label": "Repositorio archivado",
        "severity": "warning",
        "penalty": 0,
        "detail": "Marcado de solo lectura por su autor; no recibirá parches ni mantenimiento.",
    },
    "STAR-ANOMALY": {
        "label": "Anomalía de estrellas (v0.4)",
        "severity": "warning",
        "penalty": 0,
        "detail": "Desproporción entre estrellas y contribuidores/forks reales (señal planificada en core v0.4).",
    },
}


def explain_flag(flag: str) -> dict[str, Any]:
    """Return human-readable Spanish metadata for any core flag (including dynamic OSV:n)."""
    clean = (flag or "").strip().upper()
    if clean.startswith("OSV:"):
        count_part = clean.split(":", 1)[1]
        return {
            "code": clean,
            "label": f"Vulnerabilidades registradas ({count_part})",
            "severity": "critical",
            "penalty": 0,
            "detail": f"Registra {count_part} avisos de seguridad conocidos en la base OSV / deps.dev.",
        }
    base = FLAG_EXPLANATIONS.get(clean)
    if base is not None:
        return {"code": clean, **base}
    return {
        "code": clean,
        "label": clean,
        "severity": "neutral",
        "penalty": 0,
        "detail": "Señal reportada por el motor determinista.",
    }


CORE_GAPS: tuple[dict[str, str], ...] = (
    {
        "id": "CG-01",
        "title": "Progreso por sub-fase dentro de run_audit",
        "status": "Pendiente en core v0.4",
        "summary": "run_audit() es una corrutina atómica sin callback por candidato; la UI reporta estado en vivo por SSE y cancelación real de la tarea.",
    },
    {
        "id": "CG-02",
        "title": "Estadísticas detalladas y vaciado completo de caché",
        "status": "Pendiente en core v0.4",
        "summary": "SQLiteCache expone purge_expired(), pero no stats() ni clear_all(); la UI muestra tamaño en disco y limpia expirados sin tocar el esquema SQL.",
    },
    {
        "id": "CG-03",
        "title": "Perfiles de dominio (library, app, hardware) y modo Firmware",
        "status": "Pendiente en core v0.4",
        "summary": "Los perfiles distintos de library se habilitarán automáticamente cuando AuditRequest incorpore el campo profile.",
    },
    {
        "id": "CG-04",
        "title": "Señales de comunidad y anti-estrellas-falsas",
        "status": "Pendiente en core v0.4",
        "summary": "contributors_count, subscribers_count, STAR-ANOMALY y menciones en Hacker News aparecerán en cuanto el núcleo las publique.",
    },
    {
        "id": "CG-05",
        "title": "Alias de encaje para C/C++, Swift, Elixir, Dart y Scala",
        "status": "Pendiente en core v0.4",
        "summary": "GitHub filtra por lenguaje en la búsqueda, pero la tabla de +5 pts de encaje en scoring.py aún no incluye estos stacks.",
    },
    {
        "id": "CG-06",
        "title": "Lectura de keyring en el núcleo (CLI y MCP)",
        "status": "Pendiente en core v0.4",
        "summary": "El núcleo (CLI/MCP) aún no lee el almacén del sistema (keyring); el GITHUB_TOKEN guardado desde la UI solo aplica a la interfaz web.",
    },
)
