/**
 * Diccionario centralizado en español para CopyRepo UI v1.
 * Todos los textos visibles y ejemplos de formulario viven aquí (sin resultados precargados).
 */

export const STRINGS = {
  appName: "CopyRepo",
  appSubtitle: "Auditoría determinista de repositorios open source",
  coreBadge: "Motor v0.3.0 sin IA",

  nav: {
    workbench: "Auditoría",
    compare: "Comparar",
    history: "Historial",
    shortlist: "Lista corta",
    exportBtn: "Exportar resultado",
    settingsBtn: "Ajustes y diagnóstico",
    shortcutHint: "Ir a vista (Ctrl+K)",
  },

  workbench: {
    heading: "Auditar capacidades técnicas",
    lead: "Descompón lo que necesita tu proyecto en hasta 5 capacidades concretas. Cada candidato se evalúa de 0 a 100 con datos verificables de GitHub, ecosyste.ms y deps.dev.",
    examplesTitle: "Rellenar formulario con un caso real:",
    examplesNote: "Los ejemplos solo completan los campos de búsqueda; pulsa Ejecutar auditoría para consultar las fuentes en vivo.",
    targetNameLabel: "Capacidad",
    targetNamePlaceholder: "ej. usb_hid",
    targetQueriesLabel: "Consultas de búsqueda (1 a 3 sinónimos separados por coma)",
    targetQueriesPlaceholder: "ej. usb hid mouse, python hidapi, pyusb hid",
    addTargetBtn: "Añadir otra capacidad",
    removeTargetBtn: "Quitar capacidad",
    maxTargetsReached: "Máximo de 5 capacidades por auditoría alcanzado.",
    stackLabel: "Lenguaje o stack",
    profileLabel: "Perfil de evaluación",
    profileSoonSuffix: "(v0.4)",
    advancedSummary: "Parámetros de filtrado y frescura",
    minStarsLabel: "Estrellas mínimas",
    maxAgeLabel: "Antigüedad máxima de push (días)",
    topKLabel: "Candidatos por capacidad (top_k)",
    allowAgplLabel: "Permitir licencias AGPL sin veto legal",
    preferDockerLabel: "Priorizar integración con Docker / Compose",
    noCacheLabel: "Ignorar caché local en esta consulta",
    runBtn: "Ejecutar auditoría",
    cancelBtn: "Cancelar auditoría",
    clearFormBtn: "Limpiar campos",
  },

  examples: [
    {
      id: "usb_hid",
      label: "Control USB HID",
      description: "Comunicación con dispositivos HID y control de periféricos USB",
      stack: "python",
      targets: [
        {
          name: "usb_hid",
          queries: "hidapi, pyusb, usb hid mouse",
        },
      ],
    },
    {
      id: "local_voice",
      label: "Audio local y remuestreo",
      description: "Transcripción local con Whisper y conversión de frecuencia PCM",
      stack: "python",
      targets: [
        {
          name: "transcripcion_voz",
          queries: "faster-whisper, openai whisper",
        },
        {
          name: "remuestreo_pcm",
          queries: "python-soxr, soxr audio resample",
        },
      ],
    },
    {
      id: "async_http_cli",
      label: "HTTP asíncrono y CLI",
      description: "Cliente HTTP concurrente y framework de línea de comandos",
      stack: "python",
      targets: [
        {
          name: "cliente_http",
          queries: "httpx, aiohttp, async http",
        },
        {
          name: "interfaz_cli",
          queries: "typer, click, rich cli",
        },
      ],
    },
  ],

  progress: {
    runningTitle: "Consultando fuentes públicas y calculando rúbrica 35/30/20/15",
    runningDetail: "Buscando en GitHub, cruzando paquetes en ecosyste.ms y verificando seguridad en deps.dev.",
    cancellingTitle: "Cancelando auditoría activa…",
    cancelledBanner: "Auditoría cancelada. Puedes ajustar las consultas y ejecutarla de nuevo.",
    elapsedUnit: "s",
  },

  emptyState: {
    title: "Mesa de ensayo lista para auditar",
    body: "Define al menos una capacidad arriba o elige uno de los casos reales para rellenar el formulario. La escala inferior muestra cómo se reparte cada puntaje de 0 a 100.",
    legendMaint: "Mantenimiento (máx. 35)",
    legendAdopt: "Adopción real (máx. 30)",
    legendFit: "Encaje técnico (máx. 20)",
    legendLegal: "Legal y seguridad (máx. 15)",
    legendPenalty: "Deducción por riesgo",
  },

  assayShort: {
    maint: "Mant.",
    adopt: "Adop.",
    fit: "Encaje",
    legal: "Legal",
  },

  licenseSpecial: {
    nonStandardLabel: "Licencia no estándar (revisar)",
    nonStandardDetail: "El repositorio usa un texto de licencia personalizado o no reconocido por SPDX; revisa el archivo LICENSE antes de integrarlo.",
    missingLabel: "Sin licencia",
    missingDetail: "No declara licencia SPDX; sin permiso explícito el código tiene derechos reservados por defecto.",
  },

  results: {
    evaluatedCount: "candidatos evaluados",
    noCandidates: "Ningún repositorio superó los filtros obligatorios de estrellas, estado activo y frescura para esta capacidad.",
    colRepo: "Repositorio y propósito",
    colAssay: "Puntaje y barra de ensayo (35 / 30 / 20 / 15)",
    colMode: "Modo",
    colLicense: "Licencia",
    colAdoption: "Uso y tracción",
    colActivity: "Actividad",
    colActions: "Selección",
    compareCheck: "Comparar",
    compareLimitMsg: "Puedes comparar hasta 3 repositorios a la vez. Desmarca uno primero.",
    shortlistAdd: "Guardar",
    shortlistSaved: "En lista corta",
    expandBtn: "Desglose",
    collapseBtn: "Cerrar",
    noFlags: "Sin banderas de riesgo",
    warningsTitle: "Avisos de proveedores externos durante la consulta:",
  },

  breakdown: {
    equationTitle: "Ecuación determinista del puntaje",
    maintLabel: "Mantenimiento y frescura",
    adoptLabel: "Adopción y uso diario",
    fitLabel: "Encaje de integración",
    legalLabel: "Licencia y seguridad",
    penaltyLabel: "Deducciones por riesgo",
    totalLabel: "Puntaje final",
    signalsTitle: "Evidencia verificada en el repositorio",
    starsLabel: "Estrellas en GitHub",
    forksLabel: "Forks activos",
    issuesLabel: "Issues abiertos",
    downloadsLabel: "Descargas mensuales",
    dependentsLabel: "Repositorios dependientes",
    lastPushLabel: "Último push",
    lastReleaseLabel: "Último release publicado",
    scorecardLabel: "OpenSSF Scorecard",
    osvLabel: "Vulnerabilidades OSV",
    hygieneTitle: "Higiene detectada en la raíz",
    hygieneManifest: "Manifiesto de paquete",
    hygieneCi: "Integración continua (CI)",
    hygieneDocker: "Dockerfile",
    hygieneCompose: "Docker Compose",
    hygieneLicense: "Archivo LICENSE",
    hygieneCli: "Binario / CLI",
    communityV04Title: "Señales de comunidad (roadmap v0.4)",
    communityV04Note: "Contribuidores reales, suscriptores, detección STAR-ANOMALY y menciones externas se activarán cuando aterrice core v0.4 (CG-04).",
    yes: "Sí",
    no: "No",
    na: "No disponible",
  },

  modes: {
    Package: "Paquete",
    Docker: "Docker",
    CLI: "CLI",
    "Source-Only": "Código fuente",
    Firmware: "Firmware",
  },

  flags: {
    "TOS-RISK": {
      label: "Riesgo de bloqueo / ToS",
      severity: "critical",
      detail: "Patrón de self-bot, login por cookies o evasión de controles de plataforma (−25 pts).",
    },
    "OFF-DOMAIN": {
      label: "Fuera del dominio buscado",
      severity: "critical",
      detail: "Apunta a otra plataforma competidora distinta de la solicitada (−25 pts).",
    },
    AGPL: {
      label: "Licencia AGPL",
      severity: "critical",
      detail: "Copyleft de red estricto; exige publicar código si se expone por red.",
    },
    STALE: {
      label: "Sin cambios > 12 meses",
      severity: "warning",
      detail: "Más de un año desde el último push registrado (−15 pts).",
    },
    UNOFFICIAL: {
      label: "API o cliente no oficial",
      severity: "warning",
      detail: "Basado en ingeniería inversa, scraping o endpoints privados (−8 pts).",
    },
    "NO-LIC": {
      label: "Sin licencia SPDX",
      severity: "warning",
      detail: "No declara licencia estándar; derechos reservados por defecto.",
    },
    ARCHIVED: {
      label: "Archivado",
      severity: "warning",
      detail: "Repositorio congelado en modo solo lectura.",
    },
    "STAR-ANOMALY": {
      label: "Anomalía de estrellas (v0.4)",
      severity: "warning",
      detail: "Desproporción entre estrellas y contribuidores o forks reales.",
    },
  },

  placeholders: {
    level2PendingTitle: "Vista programada en el siguiente paso",
    comparePending: "La matriz comparativa lado a lado se activa en el Step 4/5. Tus repositorios seleccionados para comparar ya se conservan en memoria.",
    historyPending: "El explorador visual de historial (máx. 50 entradas) se activa en el Step 4/5. Las auditorías ejecutadas ya se guardan en ui_workspace.json.",
    shortlistPending: "La vista de lista corta con notas técnicas se activa en el Step 4/5. Tus repositorios guardados ya persisten en disco.",
    exportPending: "El panel de exportación en los 4 formatos oficiales se activa en el Step 4/5.",
    settingsPending: "El panel de diagnóstico, estado de .env y gestión de caché se activa en el Step 5/5.",
    backToWorkbench: "Volver a la mesa de auditoría",
  },

  errors: {
    missingTargets: "Agrega al menos una capacidad con nombre y al menos una consulta.",
    tooManyQueries: "Cada capacidad admite entre 1 y 3 consultas separadas por coma.",
    networkFailure: "No se pudo comunicar con el servidor local en 127.0.0.1. Verifica que copyrepo-ui siga ejecutándose.",
  },
};

export function describeFlag(code, serverDetails = {}) {
  const clean = String(code || "").trim().toUpperCase();
  if (serverDetails && serverDetails[clean]) {
    return serverDetails[clean];
  }
  if (clean.startsWith("OSV:")) {
    const count = clean.split(":")[1] || "?";
    return {
      code: clean,
      label: `Vulnerabilidades OSV (${count})`,
      severity: "critical",
      detail: `Registra ${count} avisos de seguridad conocidos en deps.dev / OSV.`,
    };
  }
  if (STRINGS.flags[clean]) {
    return { code: clean, ...STRINGS.flags[clean] };
  }
  return {
    code: clean,
    label: clean,
    severity: "warning",
    detail: "Señal reportada por la rúbrica determinista.",
  };
}
