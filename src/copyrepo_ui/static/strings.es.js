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
    paletteBtn: "Comandos (Ctrl+K)",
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
    settingsPending: "El panel de diagnóstico, estado de .env y gestión de caché se activa en el Step 5/5.",
    backToWorkbench: "Volver a la mesa de auditoría",
  },

  compare: {
    heading: "Comparar repositorios lado a lado",
    lead: "Contrasta hasta 3 candidatos finalistas con la misma escala determinista antes de integrar una dependencia.",
    selectedCount: "repositorios en comparación (máx. 3)",
    needMoreNotice: "Selecciona al menos un repositorio adicional en Auditoría o Lista corta para contrastar diferencias lado a lado.",
    emptyTitle: "Ningún repositorio seleccionado para comparar",
    emptyBody: "Marca la casilla Comparar en 2 o 3 resultados de la mesa de auditoría o desde tu lista corta.",
    clearBtn: "Vaciar comparación",
    removeColBtn: "Quitar",
    bestBadge: "Mayor puntaje",
    colDimension: "Dimensión evaluada",
    rowAssay: "Puntaje y ensayo (35/30/20/15)",
    rowMaint: "Mantenimiento y frescura (35)",
    rowAdopt: "Adopción y uso diario (30)",
    rowFit: "Encaje técnico (20)",
    rowLegal: "Licencia y seguridad (15)",
    rowFlags: "Banderas de riesgo",
    rowMode: "Modo de integración",
    rowLicense: "Licencia efectiva",
    rowGithub: "Tracción en GitHub",
    rowRegistry: "Adopción en registro",
    rowFreshness: "Último push y release",
    rowSecurity: "OpenSSF Scorecard y OSV",
    rowHygiene: "Higiene en la raíz",
    rowCommunity: "Señales de comunidad (v0.4)",
    communityPending: "Pendiente core v0.4 (CG-04)",
    noRegistry: "Sin paquete en ecosyste.ms",
    noHygiene: "Sin marcadores detectados",
    originTarget: "Capacidad:",
  },

  history: {
    heading: "Historial de auditorías",
    lead: "Registro local de las últimas 50 auditorías ejecutadas en este equipo. Abrir un resultado guardado no consume cuota de API.",
    emptyTitle: "Todavía no hay auditorías en el historial",
    emptyBody: "Cuando ejecutes tu primera búsqueda en la mesa de auditoría, el resultado quedará disponible aquí.",
    openBtn: "Abrir resultados",
    fillFormBtn: "Cargar en formulario",
    deleteBtn: "Eliminar",
    anyStack: "Cualquier stack",
    reposReturned: "candidatos en top",
  },

  shortlist: {
    heading: "Lista corta de repositorios",
    lead: "Candidatos preseleccionados para tu proyecto junto con notas de decisión técnica guardadas localmente.",
    emptyTitle: "Tu lista corta está vacía",
    emptyBody: "Pulsa Guardar en cualquier fila de resultados o en la tabla comparativa para conservar candidatos finalistas.",
    noteLabel: "Nota técnica de decisión",
    notePlaceholder: "ej. Elegido para controlar dispositivos USB HID en Windows 11 por su rueda precompilada y actividad reciente.",
    saveNoteBtn: "Guardar nota",
    noteSavedMsg: "Nota guardada",
    removeBtn: "Quitar de lista",
    originTarget: "Capacidad:",
  },

  exportSheet: {
    title: "Exportar dictamen de auditoría",
    subtitle: "Salidas generadas directamente por copyrepo.formatter sin modificar slugs owner/repo.",
    closeBtn: "Cerrar",
    tabPrompt: "Prompt para IA",
    tabCompact: "Tabla compacta",
    tabHuman: "Informe Markdown",
    tabJson: "JSON completo",
    budgetLabel: "Presupuesto compacto:",
    charsUnit: "caracteres",
    copyBtn: "Copiar al portapapeles",
    copiedMsg: "Copiado al portapapeles",
    downloadBtn: "Descargar archivo",
    noResultMsg: "Ejecuta una auditoría o abre una entrada del historial para habilitar la exportación.",
  },

  palette: {
    title: "Ir a vista o ejecutar acción",
    placeholder: "Escribe para filtrar vistas, exportaciones o ejemplos…",
    empty: "Ningún comando coincide con la búsqueda.",
    closeHint: "Esc para cerrar",
    catView: "Vista",
    catExport: "Exportar",
    catExample: "Ejemplo",
    catSystem: "Sistema",
    cmdWorkbench: "Ir a Auditoría",
    cmdCompare: "Ir a Comparar repositorios",
    cmdHistory: "Ir a Historial de auditorías",
    cmdShortlist: "Ir a Lista corta",
    cmdExportPrompt: "Exportar resultado actual (Prompt para IA)",
    cmdExportCompact: "Exportar resultado actual (Tabla compacta)",
    cmdExportHuman: "Exportar resultado actual (Informe Markdown)",
    cmdExportJson: "Exportar resultado actual (JSON completo)",
    cmdSettings: "Abrir Ajustes y diagnóstico",
    cmdExamplePrefix: "Rellenar ejemplo:",
  },

  settingsDrawer: {
    title: "Ajustes y diagnóstico local",
    subtitle: "Estado de fuentes externas, presencia de credenciales .env, caché SQLite y valores por defecto.",
    closeBtn: "Cerrar",

    doctorSectionTitle: "Salud de proveedores (Doctor)",
    credentialsSectionTitle: "Credenciales",
    credStatusLabel: "Estado de GITHUB_TOKEN",
    credConfigured: "Configurado",
    credUnconfigured: "No configurado",
    credSourceLabel: "Origen activo",
    credInputLabel: "Nuevo GITHUB_TOKEN (solo escritura)",
    credInputPlaceholder: "Pega tu token personal de GitHub (ghp_… o github_pat_…)",
    credSaveBtn: "Guardar",
    credTestBtn: "Probar",
    credDeleteBtn: "Eliminar",
    credSavingMsg: "Validando token con GitHub…",
    credTestingMsg: "Probando token activo…",
    credKeyringUnavailable: "Almacén del sistema no disponible",
    credMailtoLabel: "ECOSYSTEMS_MAILTO (contacto no secreto)",
    credMailtoPlaceholder: "tu-correo@dominio.com (opcional)",
    credMailtoSaveBtn: "Guardar correo",
    credMailtoSavedMsg: "Correo guardado en ui_workspace.json",
    runDoctorBtn: "Ejecutar diagnóstico",
    runningDoctorMsg: "Verificando conectividad con GitHub, deps.dev y ecosyste.ms…",
    envDotenvLabel: "Archivo .env en proyecto",
    envPresent: "Detectado",
    envMissing: "No encontrado",
    envTokenLabel: "GITHUB_TOKEN",
    envMailtoLabel: "ECOSYSTEMS_MAILTO",
    secretConfigured: "Configurado (valor oculto)",
    secretMissing: "No configurado",
    githubQuotaLabel: "Cuota restante de GitHub Core",
    githubQuotaUnknown: "Pendiente de diagnóstico",
    githubTokenHint: "Configura GITHUB_TOKEN en .env para subir a 5,000/h",
    apiGithub: "GitHub REST API",
    apiDepsdev: "deps.dev (Scorecard y OSV)",
    apiEcosystems: "ecosyste.ms (Registros)",
    apiOk: "Operativo",
    apiFail: "Sin respuesta",

    cacheSectionTitle: "Caché local SQLite",
    cachePathLabel: "Archivo de base de datos",
    cacheSizeLabel: "Tamaño actual en disco",
    cacheModeLabel: "Modo de diario / TTL",
    cacheNotCreated: "Aún no inicializada",
    purgeBtn: "Limpiar entradas expiradas",
    purgedMsgPrefix: "Entradas expiradas eliminadas:",
    clearAllDisabledBtn: "Vaciar caché completa (v0.4 — CG-02)",
    clearAllNote: "En v1 la interfaz no ejecuta SQL directo sobre cache.db; solo invoca purge_expired() del núcleo.",

    defaultsSectionTitle: "Filtros por defecto para nuevas auditorías",
    saveDefaultsBtn: "Guardar filtros por defecto",
    defaultsSavedMsg: "Filtros por defecto guardados",

    gapsSectionTitle: "Registro de Core Gaps (v0.3 → v0.4)",
    gapsLead: "Capacidades previstas en el roadmap del núcleo que la interfaz no reimplementa por su cuenta.",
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
