"use strict";

/**
 * Frontend MasterCal — sélection du Master, des cours/options et des groupes,
 * et génération de l'URL d'abonnement iCalendar (.ics).
 */
const STORAGE_STATE_KEY = "mastercal_selection_v1";
const STORAGE_THEME_KEY = "mastercal_theme";
const STORAGE_CATALOG_KEY = "mastercal_catalog_cache_v3";
const VALID_UE_CODE_RE = /^[A-Z0-9_-]{2,24}$/;
const VALID_GROUP_RE = /^[1-9]\d?$/;
const MAX_SELECTED_UES = 20;
const MAX_SEARCH_RESULTS = 30;
const MAX_ROOM_CHARS = 80;

/** Intitulés officiels vérifiés des UEs du Master Informatique de Sorbonne Université. */
const UE_FULL_TITLES = {
  ANGLAIS: "Langue vivante — Anglais",
  OIP: "Orientation et insertion professionnelle",
  // M1 RES
  UM4IN001: "Architecture des réseaux",
  UM4IN002: "Réseaux de télécommunications",
  UM4IN011: "Algorithmique pour les réseaux",
  UM4IN012: "Communications numériques",
  UM4IN013: "Informatique sans fil et mobile (WiMob)",
  UM4IN014: "Programmation réseaux",
  // M1 SESI
  UM4EE101: "Électronique des systèmes analogiques",
  UM4IN100: "Architecture des processeurs",
  UM4IN101: "Conception de circuits intégrés numériques (VLSI)",
  UM4IN103: "Modélisation objet pour la conception de circuits",
  UM4IN104: "Traitement du signal",
  UM4IN106: "Architecture des systèmes multi-processeurs et multi-cœurs",
  UM4IN108: "Systèmes programmables sur FPGA",
  UM4IN109: "Interface et objets connectés (IoT)",
  UM4IN111: "Programmation parallèle pour systèmes embarqués",
  // M1 ANDROIDE (AI2D)
  UM4IN200: "Modélisation, optimisation, graphes et programmation linéaire",
  UM4IN201: "Résolution de problèmes",
  UM4IN202: "Fondements des systèmes multi-agents",
  UM4IN203: "Interaction humain-machine",
  UM4IN204: "Décision et jeux",
  UM4IN207: "Apprentissage et robotique",
  UM4IN211: "Introduction à la recherche",
  // M1 SAR
  UM4IN400: "Programmation système concurrente et répartie",
  UM4IN401: "Architecture avancée des noyaux des systèmes",
  UM4IN402: "Programmation au cœur du noyau Linux",
  UM4IN403: "Algorithmique répartie",
  UM4IN404: "Systèmes répartis et client/serveur",
  UM4IN405: "Sécurité et administration des systèmes",
  UM4IN407: "Sécurité, fiabilité et temps réel",
  // M1 STL
  UM4IN500: "Algorithmique avancée",
  UM4IN501: "Développement de langages de programmation",
  UM4IN503: "Analyse des programmes et sémantique",
  UM4IN504: "Compilation avancée",
  UM4IN505: "Conception et pratique de l'algorithmique",
  UM4IN506: "Composants logiciels",
  UM4IN507: "Programmation concurrente, réactive, répartie et réticulaire",
  UM4IN510: "Programmation avancée en style fonctionnel",
  UM4IN511: "Ouverture professionnelle et thématique",
  // M1 IMA
  UM4IN600: "Bases du traitement d'images",
  UM4IN601: "Modèles et algorithmes probabilistes et statistiques",
  UM4IN602: "Informatique graphique 3D",
  // M1 BIM
  UM4IN700: "Algorithmes sur les arbres et les graphes en bio-informatique",
  UM4IN701: "Statistiques en bio-informatique et algorithmes sur les séquences",
  UM4IN702: "Modèles mathématiques et computationnels en neurosciences",
  UM4IN704: "Systèmes dynamiques et équations différentielles",
  UM4IN705: "Deep Learning pour la biologie et la biomédecine",
  // M1 DAC (MIND)
  UM4IN800: "Logique et représentation des connaissances",
  UM4IN801: "Modèles et langages pour les bases de données avancés",
  UM4IN803: "Stockage et accès aux mégadonnées (Big Data)",
  UM4IN806: "Intelligence artificielle et manipulation symbolique",
  UM4IN811: "Apprentissage automatique (Machine Learning)",
  UM4IN813: "Recherche d'information et traitement automatique des langues",
  UM4IN814: "Science des données, apprentissage et applications",
  UM4IN815: "Introduction au Deep Learning",
  // M1 SFPN (CCA)
  UM4IN900: "Complexité, algorithmes probabilistes et approchés",
  UM4IN901: "Modélisation numérique et symbolique",
  UM4IN902: "Fondements de l'algorithmique algébrique",
  UM4IN903: "Programmation parallèle et calcul haute performance",
  UM4IN904: "Introduction à la cryptologie moderne",
  UM4IN910: "Algorithmique numérique",
  UM4IN920: "Algorithmique numérique avancée",
  // M1 IQ
  UM4INQ01: "Bases de physique quantique",
  UM4INQ02: "Physique quantique pour l'informatique",
  UM4INQ05: "Informatique et communications quantiques",
  UM4INQ51: "Introduction à l'information quantique",
  // M2 RES
  UM5IN050: "Réseaux cellulaires et mobiles (4G/5G)",
  UM5IN051: "Méthodologie d'analyse de données réseaux",
  UM5IN053: "Ingénierie du trafic et qualité de service",
  UM5IN054: "Modélisation et évaluation de performances des systèmes",
  UM5IN056: "Virtualisation et automatisation des réseaux",
  UM5IN059: "Sécurité des réseaux",
  UM5IN060: "Internet of Blockchain",
  UM5IN067: "Analyse de graphes et métrologie des réseaux",
  // M2 SESI
  UM5IN150: "Modélisation, analyse et simulation de systèmes sur puce (SoC)",
  UM5IN156: "Conception sur plateforme et synthèse de haut niveau (HLS)",
  UM5IN159: "Méthodes et outils pour la conception avancée de circuits",
  UM5IN160: "Parallélisme et accélérateurs pour le calcul sur cluster",
  UM5IN161: "Traitement numérique du signal (DSP)",
  UM5IN162: "Systèmes many-cœurs",
  UM5IN165: "Interfaces matérielles pour systèmes embarqués",
  UM5IN166: "Séminaires thématiques avancés (Hot Topics)",
  // M2 ANDROIDE (AI2D)
  UM5IN250: "Coordination et consensus multi-agents",
  UM5IN251: "Modèles et algorithmes d'ordonnancement",
  UM5IN252: "Interaction humain-intelligence artificielle",
  UM5IN253: "Modèles et algorithmes pour la décision dans l'incertain",
  UM5IN254: "Modélisation et simulation multi-agents",
  UM5IN256: "Décision multicritère et décision collective",
  UM5IN257: "Algorithmes pour l'optimisation et la théorie des jeux",
  UM5IN258: "IA pour l'adaptation d'environnements multimodaux",
  // M2 SAR
  UM5IN450: "Algorithmique répartie avancée",
  UM5IN451: "Infrastructures et plateformes Cloud distribuées",
  UM5IN453: "Noyaux multi-cœurs et virtualisation",
  UM5IN455: "Applications et systèmes temps réel embarqués",
  // M2 STL
  UM5IN550: "Analyse d'algorithmes et génération aléatoire",
  UM5IN551: "Architecture logicielle pour systèmes cyber-physiques autonomes",
  UM5IN552: "Développement d'algorithmes d'applications réticulaires",
  UM5IN553: "Paradigmes de programmation concurrente",
  UM5IN554: "Spécification et validation de programmes",
  UM5IN555: "Typage et analyse statique",
  UM5IN556: "Groupe de recherche en algorithmique et programmation avancées",
  UM5IN558: "Gestion de projet logiciel",
  UM5IN559: "Projet d'ingénierie logicielle",
  // M2 IMA
  UM5IN650: "Méthodes avancées pour l'analyse d'images",
  UM5IN651: "Vision par ordinateur avancée",
  UM5IN652: "Reconnaissance des formes et IA pour l'image",
  UM5IN653: "Informatique graphique 3D avancée",
  UM5IN654: "Imagerie biomédicale",
  UM5IN655: "Méthodologie et applications en imagerie médicale",
  UM5IN656: "Séminaires et pratique en imagerie",
  // M2 BIM
  UM5IN733: "Génomique computationnelle",
  UM5IN752: "Génétique des populations",
  UM5IN755: "Bio-informatique structurale",
  UM5IN757: "Projet collaboratif de biologie computationnelle",
  // M2 DAC (MIND)
  UM5IN852: "Analyse de données à grande échelle (Large Scale Data Analytics)",
  UM5IN861: "Apprentissage profond (Deep Learning)",
  UM5IN863: "Méthodologie en science des données et recherche",
  UM5IN868: "IA explicable (Explainable AI)",
  UM5IN870: "Graphes de données et de connaissances",
  UM5IN871: "Approches symboliques pour l'éthique computationnelle",
  UM5IN872: "Apprentissage par renforcement (Reinforcement Learning)",
  UM5IN873: "Apprentissage profond avancé (Advanced Deep Learning)",
  UM5IN874: "Grands modèles de langage (Large Language Models)",
  // M2 SFPN (CCA)
  UM5IN950: "Arithmétique flottante et analyse d'erreurs",
  UM5IN951: "Cryptologie avancée et appliquée",
  UM5IN952: "Calcul haute performance et architectures many-cœurs",
  UM5IN953: "Résolution de systèmes polynomiaux",
  UM5IN954: "Attaques par canaux auxiliaires (Side-Channel Attacks)",
  // M2 IQ
  UM5INQ01: "Algorithmes quantiques (Quantum Algorithms)",
  UM5INQ02: "Cryptographie quantique (Quantum Cryptography)",
  UM5INQ11: "Algorithmes quantiques avancés",
  UM5INQ12: "Cryptographie quantique avancée",
  UM5PYQ03: "Théorie de l'information quantique",
  UM5PYQ04: "Calcul quantique photonique",
};

const SPECIALTY_KEYWORDS = {
  ANDROIDE: "AI2D intelligence artificielle decision robotique recherche operationnelle multi agents",
  BIM: "bioinformatique biologie modelisation",
  DAC: "MIND donnees apprentissage connaissances data science machine learning",
  IMA: "image vision informatique graphique 3d",
  IQ: "QI information quantique quantum",
  RES: "reseaux internet cybersecurite telecoms cloud",
  SAR: "systemes repartis distribues os noyau linux",
  SESI: "systemes electroniques embarques materiel soc vlsi",
  SFPN: "CCA HPC securite fiabilite performance cryptologie calcul haute performance",
  STL: "science technologie logiciel genie programmation langages",
};

const state = {
  catalog: null,
  allUesIndex: [], // Index pré-calculé une seule fois pour la recherche instantanée
  ueByCode: new Map(),
  level: "M1",
  specialty: "STL",
  semesterFilter: "ALL", // "ALL" | "S1" | "S2"
  optionParcoursTab: "", // Parcours ouvert dans le sélecteur d'options (ex. "DAC")
  // Map<code, { code, name, groups: number[], group: string, sourceParcours: string, semester: string }>
  selected: new Map(),
  anglaisRoom: "",
  apiBase: "",
};

const el = {
  themeToggle: document.getElementById("theme-toggle"),
  levelRadios: Array.from(document.querySelectorAll('input[name="level"]')),
  semesterRadios: Array.from(document.querySelectorAll('input[name="semester"]')),
  specialty: document.getElementById("specialty-select"),
  resetBtn: document.getElementById("reset-btn"),
  selectedCount: document.getElementById("selected-count"),
  parcoursDesc: document.getElementById("parcours-desc"),
  selectAllBtn: document.getElementById("select-all-btn"),
  clearParcoursBtn: document.getElementById("clear-parcours-btn"),
  ueList: document.getElementById("ue-list"),
  extraCount: document.getElementById("extra-count"),
  clearExtrasBtn: document.getElementById("clear-extras-btn"),
  selectedExtras: document.getElementById("selected-extras"),
  ueSearch: document.getElementById("ue-search"),
  optionParcoursTabs: document.getElementById("option-parcours-tabs"),
  optionHint: document.getElementById("option-hint"),
  optionResults: document.getElementById("option-results"),
  optGeneral: document.getElementById("opt-general"),
  optRooms: document.getElementById("opt-rooms"),
  optHideCancelled: document.getElementById("opt-hide-cancelled"),
  optClean: document.getElementById("opt-clean"),
  conflictStatus: document.getElementById("conflict-status"),
  groupsContainer: document.getElementById("groups-container"),
  conflictsBox: document.getElementById("conflicts-box"),
  resultUrl: document.getElementById("result-url"),
  copyBtn: document.getElementById("copy-btn"),
  gcalLink: document.getElementById("gcal-link"),
  webcalLink: document.getElementById("webcal-link"),
  downloadLink: document.getElementById("download-link"),
  shareBtn: document.getElementById("share-btn"),
  copyStatus: document.getElementById("copy-status"),
  roomLookupInput: document.getElementById("room-lookup-input"),
  roomLookupResult: document.getElementById("room-lookup-result"),
  catalogMeta: document.getElementById("catalog-meta"),
};

let conflictTimer = null;
let conflictAbortController = null;

/** Formate une date ISO (YYYY-MM-DD...) au format français dd/mm/yyyy. */
function formatDateFR(isoString) {
  const match = String(isoString || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return "";
  return `${match[3]}/${match[2]}/${match[1]}`;
}

/** Retourne le libellé affiché du cours (priorité au nom lisible, jamais le code brut seul). */
function getCourseDisplayName(item) {
  if (item.code === "ANGLAIS") return "Anglais";
  if (item.code === "OIP") return "OIP";
  return item.name || item.code;
}

/** Indique si le code UE doit apparaître en secondaire (masqué pour ANGLAIS / OIP). */
function shouldShowCode(item) {
  const display = getCourseDisplayName(item);
  return Boolean(item.code) && item.code.toUpperCase() !== display.toUpperCase();
}

/** Retourne l'intitulé complet vérifié d'une UE (chaîne vide si inconnu). */
function getCourseFullTitle(item) {
  if (!item || !item.code) return "";
  return UE_FULL_TITLES[item.code.toUpperCase()] || "";
}

/** Normalise une chaîne pour la recherche (sans accents, majuscules, ponctuation unifiée). */
function normalizeSearchText(str) {
  return String(str || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, " ")
    .trim();
}

/** Génère les variantes de code UE (UM4IN801, MU4IN801, 4IN801) pour tolérer les brochures IPWeb/Moodle. */
function buildUeCodeSearchTokens(code) {
  const upper = String(code || "").toUpperCase();
  if (!upper) return "";
  const variants = [upper];
  if (upper.startsWith("UM")) {
    const bare = upper.slice(2);
    variants.push(`MU${bare}`, bare);
  } else if (upper.startsWith("MU")) {
    const bare = upper.slice(2);
    variants.push(`UM${bare}`, bare);
  }
  return variants.join(" ");
}

/* ---- Gestion du thème clair / sombre (bouton lune SVG) ---- */

function isDarkActive() {
  const attr = document.documentElement.getAttribute("data-theme");
  if (attr === "dark") return true;
  if (attr === "light") return false;
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function syncThemeButton() {
  const dark = isDarkActive();
  el.themeToggle.setAttribute("aria-pressed", String(dark));
  el.themeToggle.setAttribute(
    "aria-label",
    dark ? "Passer en mode clair" : "Passer en mode sombre"
  );
}

function toggleTheme() {
  const next = isDarkActive() ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  try {
    localStorage.setItem(STORAGE_THEME_KEY, next);
  } catch (_err) {
    // Stockage local indisponible
  }
  syncThemeButton();
}

/* ---- Résolution API & chargement instantané du catalogue ---- */

function resolveInitialApiBase() {
  const { protocol, hostname, origin } = window.location;
  const isHttp = protocol === "http:" || protocol === "https:";
  if (!isHttp || hostname.endsWith(".github.io")) {
    return "";
  }
  return origin.replace(/\/+$/, "");
}

function catalogHasSemesters(cat) {
  if (!cat || !cat.parcours) return false;
  for (const ues of Object.values(cat.parcours)) {
    for (const ue of ues) {
      if (ue && ue.semester) return true;
    }
  }
  return false;
}

function readCachedCatalog() {
  try {
    const raw = localStorage.getItem(STORAGE_CATALOG_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return catalogHasSemesters(parsed) ? parsed : null;
  } catch (_err) {
    return null;
  }
}

function writeCachedCatalog(cat) {
  try {
    localStorage.setItem(STORAGE_CATALOG_KEY, JSON.stringify(cat));
  } catch (_err) {
    // Quota ou navigation privée
  }
}

async function fetchJsonWithTimeout(url, timeoutMs = 4000) {
  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
  try {
    const resp = await fetch(url, {
      cache: "no-cache",
      signal: controller ? controller.signal : undefined,
    });
    if (!resp.ok) return null;
    return await resp.json();
  } catch (_err) {
    return null;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function loadFastCatalog() {
  const localData = await fetchJsonWithTimeout("./catalog.json", 3000);
  if (catalogHasSemesters(localData)) return localData;
  if (state.apiBase) {
    const apiData = await fetchJsonWithTimeout(`${state.apiBase}/api/catalog`, 5000);
    if (apiData) return apiData;
  }
  if (localData) return localData;
  throw new Error("Catalogue indisponible.");
}

async function revalidateCatalogFromApi() {
  if (!state.apiBase) return null;
  const apiData = await fetchJsonWithTimeout(`${state.apiBase}/api/catalog`, 4000);
  return catalogHasSemesters(apiData) ? apiData : null;
}

function buildSearchIndex() {
  state.ueByCode.clear();
  const seen = new Map();
  for (const [parcoursKey, ues] of Object.entries(state.catalog.parcours || {})) {
    const [, specId = ""] = parcoursKey.split("_");
    const specKeywords = SPECIALTY_KEYWORDS[specId] || "";
    for (const ue of ues) {
      const displayName = getCourseDisplayName(ue);
      const compactName = displayName.replace(/[^A-Za-z0-9]/g, "");
      const fullTitle = getCourseFullTitle(ue);
      const rawSearch = [
        displayName,
        compactName,
        buildUeCodeSearchTokens(ue.code),
        fullTitle,
        parcoursKey.replace("_", " "),
        specKeywords,
      ].join(" ");
      const enriched = {
        ...ue,
        name: displayName,
        fullTitle,
        sourceParcours: parcoursKey,
        parcoursSet: new Set([parcoursKey]),
        nameNorm: normalizeSearchText(displayName),
        codeNorm: normalizeSearchText(buildUeCodeSearchTokens(ue.code)),
        searchKey: normalizeSearchText(rawSearch),
      };
      if (!state.ueByCode.has(ue.code)) {
        state.ueByCode.set(ue.code, enriched);
      }
      if (ue.code === "ANGLAIS" || ue.code === "OIP") continue;

      const existing = seen.get(ue.code);
      if (existing) {
        existing.parcoursSet.add(parcoursKey);
        existing.searchKey = `${existing.searchKey} ${normalizeSearchText(`${parcoursKey.replace("_", " ")} ${specKeywords}`)}`.trim();
      } else {
        seen.set(ue.code, enriched);
      }
    }
  }
  state.allUesIndex = Array.from(seen.values()).sort((a, b) => a.name.localeCompare(b.name, "fr"));
}

function matchesSemester(ue, filter) {
  if (filter === "ALL") return true;
  const sem = String(ue.semester || "").toUpperCase();
  if (!sem) return false;
  return sem === filter || sem.split("/").includes(filter);
}

function getParcoursUes(level, specialty, applySemesterFilter = true) {
  const key = `${level}_${specialty}`;
  const ues = (state.catalog && state.catalog.parcours && state.catalog.parcours[key]) || [];
  if (!applySemesterFilter || state.semesterFilter === "ALL") {
    return ues;
  }
  return ues.filter((ue) => matchesSemester(ue, state.semesterFilter));
}

function getCurrentParcoursUes(applySemesterFilter = true) {
  return getParcoursUes(state.level, state.specialty, applySemesterFilter);
}

/* ---- Persistance (permalien URL ?ue=... prioritaire sur localStorage) ---- */

function sanitizeRoomValue(raw) {
  return String(raw || "")
    .replace(/[\x00-\x1f\x7f<>]/g, "")
    .slice(0, MAX_ROOM_CHARS);
}

function saveSelection() {
  try {
    const payload = {
      level: state.level,
      specialty: state.specialty,
      selected: Array.from(state.selected.values()),
      anglaisRoom: sanitizeRoomValue(state.anglaisRoom).trim(),
      options: {
        general: el.optGeneral.checked,
        rooms: el.optRooms.checked,
        hideCancelled: el.optHideCancelled.checked,
        clean: el.optClean.checked,
      },
    };
    localStorage.setItem(STORAGE_STATE_KEY, JSON.stringify(payload));
  } catch (_err) {
    // Stockage local indisponible
  }
}

function restoreFromUrlParams() {
  const params = new URLSearchParams(window.location.search);
  const rawUe = (params.get("ue") || "").trim();
  if (!rawUe) return false;

  const lvl = (params.get("level") || "").toUpperCase();
  if (lvl === "M1" || lvl === "M2") state.level = lvl;

  const spec = (params.get("parcours") || "").toUpperCase();
  if (spec && state.catalog.specialties.some((s) => s.id === spec)) {
    state.specialty = spec;
  }

  const currentKey = `${state.level}_${state.specialty}`;
  const parcoursUes = new Map(getCurrentParcoursUes(false).map((u) => [u.code, u]));

  for (const token of rawUe.split(",")) {
    if (state.selected.size >= MAX_SELECTED_UES) break;
    const trimmed = token.trim();
    if (!trimmed) continue;
    const [rawCode, rawGroup = ""] = trimmed.split(":");
    const code = rawCode.trim().toUpperCase();
    if (!VALID_UE_CODE_RE.test(code)) continue;
    const cleanGroup = rawGroup.trim();
    const group = VALID_GROUP_RE.test(cleanGroup) ? cleanGroup : "";
    const meta = parcoursUes.get(code) || state.ueByCode.get(code);
    state.selected.set(code, {
      code,
      name: meta ? getCourseDisplayName(meta) : code,
      groups: meta ? meta.groups || [] : [],
      group,
      sourceParcours: parcoursUes.has(code) ? currentKey : (meta ? meta.sourceParcours : currentKey),
      semester: meta ? meta.semester || "" : "",
    });
  }

  if (params.has("general")) el.optGeneral.checked = params.get("general") !== "0";
  if (params.has("rooms")) el.optRooms.checked = params.get("rooms") !== "0";
  if (params.has("cancelled")) el.optHideCancelled.checked = params.get("cancelled") === "hide";
  if (params.has("clean")) el.optClean.checked = params.get("clean") === "1";
  if (params.has("anglais_room")) {
    state.anglaisRoom = sanitizeRoomValue(params.get("anglais_room")).trim();
  }
  return state.selected.size > 0;
}

function restoreFromStorage() {
  try {
    const raw = localStorage.getItem(STORAGE_STATE_KEY);
    if (!raw) return;
    const saved = JSON.parse(raw);
    if (!saved || typeof saved !== "object") return;
    if (saved.level === "M1" || saved.level === "M2") state.level = saved.level;
    if (saved.specialty && state.catalog.specialties.some((s) => s.id === saved.specialty)) {
      state.specialty = saved.specialty;
    }
    if (Array.isArray(saved.selected)) {
      for (const item of saved.selected) {
        if (state.selected.size >= MAX_SELECTED_UES) break;
        if (!item || typeof item.code !== "string") continue;
        const code = item.code.trim().toUpperCase();
        if (!VALID_UE_CODE_RE.test(code)) continue;
        const rawGroup = typeof item.group === "string" ? item.group.trim() : "";
        const group = VALID_GROUP_RE.test(rawGroup) ? rawGroup : "";
        const fresh = state.ueByCode.get(code);
        const safeGroups = Array.isArray(item.groups)
          ? item.groups.filter((g) => Number.isInteger(g) && g >= 1 && g <= 99)
          : [];
        state.selected.set(code, {
          code,
          name: fresh ? getCourseDisplayName(fresh) : getCourseDisplayName(item),
          groups: fresh ? fresh.groups || [] : safeGroups,
          group,
          sourceParcours: typeof item.sourceParcours === "string" ? item.sourceParcours : "",
          semester: fresh ? fresh.semester || "" : (typeof item.semester === "string" ? item.semester : ""),
        });
      }
    }
    if (typeof saved.anglaisRoom === "string") {
      state.anglaisRoom = sanitizeRoomValue(saved.anglaisRoom).trim();
    }
    if (saved.options) {
      el.optGeneral.checked = saved.options.general !== false;
      el.optRooms.checked = saved.options.rooms !== false;
      el.optHideCancelled.checked = Boolean(saved.options.hideCancelled);
      el.optClean.checked = Boolean(saved.options.clean);
    }
  } catch (_err) {
    localStorage.removeItem(STORAGE_STATE_KEY);
  }
}

/* ---- Rendu DOM ---- */

function syncLevelRadios() {
  for (const radio of el.levelRadios) {
    radio.checked = radio.value === state.level;
  }
}

function syncSemesterRadios() {
  for (const radio of el.semesterRadios) {
    radio.checked = radio.value === state.semesterFilter;
  }
}

function renderSpecialties() {
  const frag = document.createDocumentFragment();
  for (const spec of state.catalog.specialties) {
    const opt = document.createElement("option");
    opt.value = spec.id;
    opt.textContent = spec.label;
    opt.selected = spec.id === state.specialty;
    frag.appendChild(opt);
  }
  el.specialty.replaceChildren(frag);
}

/** Fabrique une carte de cours homogène (nom en premier, code UE et intitulé complet en secondaire). */
function createCourseCard(ue, sourceParcours, showOrigin = false) {
  const label = document.createElement("label");
  label.className = "ue-card";

  const cb = document.createElement("input");
  cb.type = "checkbox";
  cb.checked = state.selected.has(ue.code);
  cb.addEventListener("change", () => toggleUe(ue, sourceParcours, cb.checked));

  const body = document.createElement("span");
  body.className = "ue-card-body";

  const top = document.createElement("span");
  top.className = "ue-card-top";

  const stack = document.createElement("span");
  stack.className = "ue-label-stack";

  const displayName = getCourseDisplayName(ue);
  const nameSpan = document.createElement("span");
  nameSpan.className = "course-name";
  nameSpan.textContent = displayName;
  stack.appendChild(nameSpan);

  if (shouldShowCode(ue)) {
    const codeSpan = document.createElement("span");
    codeSpan.className = "course-code";
    codeSpan.textContent = ue.code;
    stack.appendChild(codeSpan);
  }
  top.appendChild(stack);

  const metaParts = [];
  if (showOrigin && sourceParcours) {
    metaParts.push(sourceParcours.replace("_", " "));
  }
  if (ue.semester && state.semesterFilter === "ALL") {
    metaParts.push(ue.semester);
  }
  if (ue.groups && ue.groups.length > 0) {
    metaParts.push(`${ue.groups.length} gr.`);
  }
  if (metaParts.length > 0) {
    const meta = document.createElement("span");
    meta.className = "ue-meta";
    meta.textContent = metaParts.join(" · ");
    top.appendChild(meta);
  }

  body.appendChild(top);

  const fullTitle = getCourseFullTitle(ue);
  if (fullTitle) {
    const sub = document.createElement("span");
    sub.className = "course-subtitle";
    sub.textContent = fullTitle;
    body.appendChild(sub);
    label.title = shouldShowCode(ue)
      ? `${displayName} (${ue.code}) — ${fullTitle}`
      : `${displayName} — ${fullTitle}`;
  }

  label.append(cb, body);
  return label;
}

function toggleUe(ue, sourceParcours, checked) {
  if (checked) {
    if (!state.selected.has(ue.code)) {
      const defaultGroup = ue.groups && ue.groups.length > 0 ? String(ue.groups[0]) : "";
      state.selected.set(ue.code, {
        code: ue.code,
        name: getCourseDisplayName(ue),
        groups: ue.groups || [],
        group: defaultGroup,
        sourceParcours,
        semester: ue.semester || "",
      });
    }
  } else {
    state.selected.delete(ue.code);
  }
  refreshSelectionViews();
}

function updateParcoursHeader() {
  const visibleParcoursUes = getCurrentParcoursUes(true);
  const checkedInParcours = visibleParcoursUes.filter((u) => state.selected.has(u.code)).length;
  el.selectedCount.textContent = `${checkedInParcours} / ${visibleParcoursUes.length} cochés`;

  const semSuffix = state.semesterFilter !== "ALL" ? ` (${state.semesterFilter})` : "";
  el.parcoursDesc.textContent = `Cochez uniquement les UEs suivies au sein de ${state.level} ${state.specialty}${semSuffix}.`;
}

function refreshSelectionViews() {
  el.resetBtn.hidden = state.selected.size === 0;
  updateParcoursHeader();
  renderUeList();
  renderSelectedExtras();
  renderOptionParcoursTabs();
  renderOptionResults();
  renderGroups();
  updateGeneratedUrl();
  saveSelection();
  scheduleConflictCheck();
}

function renderUeList() {
  const ues = getCurrentParcoursUes(true);
  const parcoursKey = `${state.level}_${state.specialty}`;

  if (ues.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent =
      state.semesterFilter !== "ALL"
        ? `Aucun cours recensé au ${state.semesterFilter} sur ce parcours.`
        : "Aucun cours recensé pour cette sélection.";
    el.ueList.replaceChildren(empty);
    return;
  }

  const frag = document.createDocumentFragment();
  for (const ue of ues) {
    frag.appendChild(createCourseCard(ue, parcoursKey, false));
  }
  el.ueList.replaceChildren(frag);
}

/* ---- Étape 03 : Options d'autres parcours ---- */

function renderSelectedExtras() {
  const currentCodes = new Set(getCurrentParcoursUes(false).map((u) => u.code));
  const extras = Array.from(state.selected.values()).filter((item) => !currentCodes.has(item.code));

  if (extras.length === 0) {
    el.extraCount.textContent = "Facultatif";
    el.clearExtrasBtn.hidden = true;
    el.selectedExtras.hidden = true;
    el.selectedExtras.replaceChildren();
    return;
  }

  el.extraCount.textContent =
    extras.length === 1 ? "1 option ajoutée" : `${extras.length} options ajoutées`;
  el.clearExtrasBtn.hidden = false;
  el.selectedExtras.hidden = false;

  const frag = document.createDocumentFragment();
  for (const item of extras) {
    const chip = document.createElement("span");
    chip.className = "chip";

    const name = document.createElement("span");
    name.className = "course-name";
    name.textContent = getCourseDisplayName(item);
    chip.appendChild(name);

    if (shouldShowCode(item)) {
      const code = document.createElement("span");
      code.className = "course-code";
      code.textContent = item.code;
      chip.appendChild(code);
    }

    if (item.sourceParcours) {
      const origin = document.createElement("span");
      origin.className = "chip-origin";
      const shortOrigin = item.sourceParcours.includes("_")
        ? item.sourceParcours.split("_")[1]
        : item.sourceParcours;
      origin.textContent = `· ${shortOrigin}`;
      chip.appendChild(origin);
    }

    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "chip-remove";
    rm.setAttribute("aria-label", `Retirer ${getCourseDisplayName(item)}`);
    rm.textContent = "×";
    rm.addEventListener("click", () => toggleUe(item, item.sourceParcours, false));
    chip.appendChild(rm);

    frag.appendChild(chip);
  }
  el.selectedExtras.replaceChildren(frag);
}

/** Retourne toutes les UEs hors parcours principal pour le niveau et semestre courants. */
function getAllExternalUesForCurrentLevel() {
  if (!state.catalog || !state.catalog.specialties) return [];
  const currentCodes = new Set(getCurrentParcoursUes(false).map((u) => u.code));
  const seen = new Set();
  const list = [];

  for (const spec of state.catalog.specialties) {
    if (spec.id === state.specialty) continue;
    const sourceParcours = `${state.level}_${spec.id}`;
    const ues = getParcoursUes(state.level, spec.id, true);
    for (const ue of ues) {
      if (ue.code === "ANGLAIS" || ue.code === "OIP") continue;
      if (currentCodes.has(ue.code) || seen.has(ue.code)) continue;
      seen.add(ue.code);
      list.push({ ue, sourceParcours });
    }
  }
  return list.sort((a, b) =>
    getCourseDisplayName(a.ue).localeCompare(getCourseDisplayName(b.ue), "fr")
  );
}

function createParcoursTabButton(tabId, labelText, count) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "parcours-tab";
  btn.setAttribute("role", "tab");
  const isActive = state.optionParcoursTab === tabId;
  btn.setAttribute("aria-selected", String(isActive));

  const lbl = document.createElement("span");
  lbl.textContent = labelText;
  const cnt = document.createElement("span");
  cnt.className = "parcours-tab-count";
  cnt.textContent = `· ${count}`;
  btn.append(lbl, cnt);

  btn.addEventListener("click", () => {
    // Cliquer sur l'onglet actif le referme proprement
    state.optionParcoursTab = isActive ? "" : tabId;
    el.ueSearch.value = "";
    renderOptionParcoursTabs();
    renderOptionResults();
  });
  return btn;
}

function renderOptionParcoursTabs() {
  if (!state.catalog || !state.catalog.specialties) return;
  if (state.optionParcoursTab === state.specialty) {
    state.optionParcoursTab = "";
  }

  const frag = document.createDocumentFragment();
  const allExternal = getAllExternalUesForCurrentLevel();
  if (allExternal.length > 0) {
    frag.appendChild(createParcoursTabButton("ALL", "Tous", allExternal.length));
  } else if (state.optionParcoursTab === "ALL") {
    state.optionParcoursTab = "";
  }

  for (const spec of state.catalog.specialties) {
    if (spec.id === state.specialty) continue;

    const ues = getParcoursUes(state.level, spec.id, true).filter(
      (u) => u.code !== "ANGLAIS" && u.code !== "OIP"
    );
    if (ues.length === 0) continue;

    frag.appendChild(createParcoursTabButton(spec.id, spec.label, ues.length));
  }
  el.optionParcoursTabs.replaceChildren(frag);
}

function findOptionSearchMatches(query) {
  const needle = normalizeSearchText(query);
  if (!needle) return [];
  const tokens = needle.split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return [];

  const currentCodes = new Set(getCurrentParcoursUes(false).map((u) => u.code));
  const levelPrefix = `${state.level}_`;
  const scored = [];

  for (const ue of state.allUesIndex) {
    if (currentCodes.has(ue.code) || !matchesSemester(ue, state.semesterFilter)) {
      continue;
    }
    if (!tokens.every((tok) => ue.searchKey.includes(tok))) {
      continue;
    }

    // Priorité : même niveau (M1/M2), puis correspondance exacte d'acronyme ou de code UE
    let rank = ue.sourceParcours.startsWith(levelPrefix) ? 0 : 10;
    if (ue.nameNorm === needle || ue.codeNorm.split(" ").includes(needle)) {
      rank -= 4;
    } else if (ue.nameNorm.startsWith(tokens[0]) || ue.codeNorm.includes(tokens[0])) {
      rank -= 2;
    }
    scored.push({ ue, rank });
  }

  scored.sort((a, b) => a.rank - b.rank || a.ue.name.localeCompare(b.ue.name, "fr"));
  return scored.slice(0, MAX_SEARCH_RESULTS).map((entry) => entry.ue);
}

function renderOptionResults() {
  const query = el.ueSearch.value.trim();

  // Mode 1 : recherche texte active
  if (query) {
    const matches = findOptionSearchMatches(query);
    el.optionHint.hidden = true;
    el.optionResults.hidden = false;

    if (matches.length === 0) {
      const none = document.createElement("p");
      none.className = "muted";
      none.textContent = "Aucune option correspondante.";
      el.optionResults.replaceChildren(none);
      return;
    }

    const grid = document.createElement("div");
    grid.className = "ue-grid";
    for (const ue of matches) {
      grid.appendChild(createCourseCard(ue, ue.sourceParcours, true));
    }
    el.optionResults.replaceChildren(grid);
    return;
  }

  // Mode 2a : onglet "Tous" -> toutes les options du niveau triées de A à Z avec leur parcours d'origine
  if (state.optionParcoursTab === "ALL") {
    const allExternal = getAllExternalUesForCurrentLevel();
    el.optionHint.hidden = true;
    el.optionResults.hidden = false;

    if (allExternal.length === 0) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "Aucune option externe disponible pour ce semestre.";
      el.optionResults.replaceChildren(empty);
      return;
    }

    const grid = document.createElement("div");
    grid.className = "ue-grid";
    for (const { ue, sourceParcours } of allExternal) {
      grid.appendChild(createCourseCard(ue, sourceParcours, true));
    }
    el.optionResults.replaceChildren(grid);
    return;
  }

  // Mode 2b : navigation directe par onglet de spécialité
  if (state.optionParcoursTab) {
    const tabKey = `${state.level}_${state.optionParcoursTab}`;
    const ues = getParcoursUes(state.level, state.optionParcoursTab, true).filter(
      (u) => u.code !== "ANGLAIS" && u.code !== "OIP"
    );
    el.optionHint.hidden = true;
    el.optionResults.hidden = false;

    if (ues.length === 0) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "Aucun cours disponible sur ce parcours pour ce semestre.";
      el.optionResults.replaceChildren(empty);
      return;
    }

    const grid = document.createElement("div");
    grid.className = "ue-grid";
    for (const ue of ues) {
      grid.appendChild(createCourseCard(ue, tabKey, false));
    }
    el.optionResults.replaceChildren(grid);
    return;
  }

  // Aucun filtre ni onglet ouvert -> invite discrète
  el.optionHint.hidden = false;
  el.optionResults.hidden = true;
  el.optionResults.replaceChildren();
}

/* ---- Étape 04 : Sélection directe des groupes en un clic ---- */

function renderGroups() {
  if (state.selected.size === 0) {
    const msg = document.createElement("p");
    msg.className = "muted";
    msg.textContent = "Sélectionnez au moins un cours aux étapes 02 ou 03.";
    el.groupsContainer.replaceChildren(msg);
    return;
  }

  const currentKey = `${state.level}_${state.specialty}`;
  const frag = document.createDocumentFragment();

  for (const item of state.selected.values()) {
    const row = document.createElement("div");
    row.className = "group-row";

    const left = document.createElement("div");
    left.className = "group-row-label";

    const name = document.createElement("span");
    name.className = "course-name";
    name.textContent = getCourseDisplayName(item);
    left.appendChild(name);

    if (shouldShowCode(item)) {
      const code = document.createElement("span");
      code.className = "course-code";
      code.textContent = item.code;
      left.appendChild(code);
    }

    if (item.sourceParcours && item.sourceParcours !== currentKey) {
      const origin = document.createElement("span");
      origin.className = "muted mono";
      origin.textContent = `(${item.sourceParcours.replace("_", " ")})`;
      left.appendChild(origin);
    }

    const controls = document.createElement("div");
    controls.className = "group-row-controls";

    const groups = item.groups || [];
    if (groups.length > 0 && groups.length <= 6) {
      // Boutons directs [Tous] [1] [2] [3] [4] -> sélection en 1 clic
      const pills = document.createElement("div");
      pills.className = "group-pills";
      pills.setAttribute("role", "group");
      pills.setAttribute("aria-label", `Groupe pour ${getCourseDisplayName(item)}`);

      const choices = [{ value: "", label: "Tous" }].concat(
        groups.map((g) => ({ value: String(g), label: String(g) }))
      );

      for (const choice of choices) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "group-pill";
        btn.textContent = choice.label;
        btn.setAttribute("aria-pressed", String(choice.value === item.group));
        btn.addEventListener("click", () => {
          item.group = choice.value;
          for (const sibling of pills.children) {
            sibling.setAttribute("aria-pressed", String(sibling === btn));
          }
          updateGeneratedUrl();
          saveSelection();
          scheduleConflictCheck();
        });
        pills.appendChild(btn);
      }
      controls.appendChild(pills);
    } else if (groups.length > 6) {
      const select = document.createElement("select");
      select.setAttribute("aria-label", `Groupe pour ${getCourseDisplayName(item)}`);

      const allOpt = document.createElement("option");
      allOpt.value = "";
      allOpt.textContent = "Tous les groupes";
      select.appendChild(allOpt);

      for (const g of groups) {
        const opt = document.createElement("option");
        opt.value = String(g);
        opt.textContent = `Groupe ${g}`;
        opt.selected = String(g) === item.group;
        select.appendChild(opt);
      }

      select.addEventListener("change", () => {
        item.group = select.value;
        updateGeneratedUrl();
        saveSelection();
        scheduleConflictCheck();
      });
      controls.appendChild(select);
    } else if (item.code === "ANGLAIS") {
      const roomInput = document.createElement("input");
      roomInput.type = "text";
      roomInput.className = "room-input";
      roomInput.maxLength = MAX_ROOM_CHARS;
      roomInput.placeholder = "Salle / groupe (optionnel)";
      roomInput.value = state.anglaisRoom;
      roomInput.setAttribute("aria-label", "Salle ou groupe d'Anglais (optionnel)");
      roomInput.addEventListener("input", () => {
        state.anglaisRoom = sanitizeRoomValue(roomInput.value);
        if (roomInput.value !== state.anglaisRoom) {
          roomInput.value = state.anglaisRoom;
        }
        updateGeneratedUrl();
        saveSelection();
      });
      controls.appendChild(roomInput);
    } else {
      const fixed = document.createElement("span");
      fixed.className = "muted";
      fixed.textContent = "Groupe unique";
      controls.appendChild(fixed);
    }

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "text-btn";
    removeBtn.textContent = "Retirer";
    removeBtn.addEventListener("click", () => toggleUe(item, item.sourceParcours, false));
    controls.appendChild(removeBtn);

    row.append(left, controls);
    frag.appendChild(row);
  }
  el.groupsContainer.replaceChildren(frag);
}

/* ---- Détection des conflits d'horaires et repérage des salles ---- */

function createAlertIcon() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width", "15");
  svg.setAttribute("height", "15");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");

  const poly = document.createElementNS(ns, "path");
  poly.setAttribute(
    "d",
    "M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
  );
  const line1 = document.createElementNS(ns, "line");
  line1.setAttribute("x1", "12");
  line1.setAttribute("y1", "9");
  line1.setAttribute("x2", "12");
  line1.setAttribute("y2", "13");
  const line2 = document.createElementNS(ns, "line");
  line2.setAttribute("x1", "12");
  line2.setAttribute("y1", "17");
  line2.setAttribute("x2", "12.01");
  line2.setAttribute("y2", "17");
  svg.append(poly, line1, line2);
  return svg;
}

function renderConflicts(conflicts) {
  if (!Array.isArray(conflicts) || conflicts.length === 0) {
    el.conflictsBox.hidden = true;
    el.conflictsBox.replaceChildren();
    el.conflictStatus.removeAttribute("data-has-conflict");
    el.conflictStatus.textContent =
      state.selected.size >= 2 ? "Aucun conflit d'horaires" : "Sélection en un clic par cours";
    return;
  }

  el.conflictStatus.setAttribute("data-has-conflict", "true");
  el.conflictStatus.textContent =
    conflicts.length === 1
      ? "1 conflit d'horaires"
      : `${conflicts.length} conflits d'horaires`;

  const head = document.createElement("div");
  head.className = "conflicts-head";
  const title = document.createElement("span");
  title.textContent =
    conflicts.length === 1
      ? "Chevauchement d'horaires détecté — vérifiez vos groupes"
      : `${conflicts.length} chevauchements d'horaires détectés — vérifiez vos groupes`;
  head.append(createAlertIcon(), title);

  const ul = document.createElement("ul");
  ul.className = "conflicts-list";

  for (const c of conflicts) {
    const li = document.createElement("li");

    const slot = document.createElement("span");
    slot.className = "conflict-slot";
    slot.textContent = `${c.day} ${c.slot}`;

    const sep = document.createTextNode(" — ");

    const bA = document.createElement("strong");
    bA.textContent = c.course_a;
    const sA = document.createTextNode(` (${c.session_a}) et `);
    const bB = document.createElement("strong");
    bB.textContent = c.course_b;
    const sB = document.createTextNode(` (${c.session_b}) `);

    const meta = document.createElement("span");
    meta.className = "conflict-meta";
    meta.textContent =
      c.count > 1
        ? `· ${c.count} séances (dès le ${c.first_date})`
        : `· le ${c.first_date}`;

    li.append(slot, sep, bA, sA, bB, sB, meta);
    ul.appendChild(li);
  }

  el.conflictsBox.replaceChildren(head, ul);
  el.conflictsBox.hidden = false;
}

function scheduleConflictCheck() {
  if (conflictTimer) {
    clearTimeout(conflictTimer);
    conflictTimer = null;
  }
  if (conflictAbortController) {
    conflictAbortController.abort();
    conflictAbortController = null;
  }

  if (state.selected.size < 2 || !state.apiBase) {
    el.conflictsBox.hidden = true;
    el.conflictsBox.replaceChildren();
    el.conflictStatus.removeAttribute("data-has-conflict");
    el.conflictStatus.textContent = "Sélection en un clic par cours";
    return;
  }

  el.conflictStatus.removeAttribute("data-has-conflict");
  el.conflictStatus.textContent = "Vérification des horaires…";

  conflictTimer = setTimeout(async () => {
    const params = new URLSearchParams();
    params.set("level", state.level);
    params.set("parcours", state.specialty);
    const ueTokens = Array.from(state.selected.values()).map((item) =>
      item.group ? `${item.code}:${item.group}` : item.code
    );
    params.set("ue", ueTokens.join(","));

    const controller = new AbortController();
    conflictAbortController = controller;
    try {
      const resp = await fetch(`${state.apiBase}/api/conflicts?${params.toString()}`, {
        signal: controller.signal,
      });
      if (!resp.ok) throw new Error("conflicts check failed");
      const data = await resp.json();
      if (conflictAbortController === controller) {
        renderConflicts(data.conflicts || []);
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      el.conflictStatus.removeAttribute("data-has-conflict");
      el.conflictStatus.textContent = "Sélection en un clic par cours";
    }
  }, 220);
}

function describeTowerZone(towerStr) {
  // Sur le Gril d'Albert : 1er chiffre = colonne Ouest->Est (1..6), 2e chiffre = ligne Nord->Sud (1..6)
  const col = Number(towerStr[0]);
  const row = Number(towerStr[1]);
  const ew =
    col <= 2
      ? "Ouest, côté rue des Fossés-Saint-Bernard"
      : col <= 4
        ? "Centre"
        : "Est, côté Atrium / rue Cuvier";
  const ns =
    row <= 2
      ? "Nord, côté Quai Saint-Bernard"
      : row <= 4
        ? "au Nord du parvis Zamansky"
        : "Sud, proche de l'entrée Métro Jussieu";
  return `secteur ${ew} · ${ns}`;
}

function formatFloorFR(roomToken) {
  if (!roomToken || !/^\d/.test(roomToken)) return "";
  const d = Number(roomToken[0]);
  if (d === 0) return "Rez-de-chaussée / Dalle";
  if (d === 1) return "1er étage";
  return `${d}e étage`;
}

function explainJussieuRoom(rawInput) {
  const cleaned = String(rawInput || "")
    .replace(/\(?\b(?:r[eé]servation|r[eé]sa)\s*(?:n[°o]?\s*:?\s*|:)\s*\d+\)?/gi, "")
    .trim();
  if (!cleaned) return null;

  const mTower = cleaned.match(
    /^(?:salle\s*(?:[a-z0-9_-]+\s*)?:?\s*)?([1-6][1-6])\s*[._/\-\s]\s*([1-6][1-6])(?:\s*[._/\-\s]\s*([0-9][0-9a-z]*(?:\s*(?:et|&|\/)\s*\d+[a-z]*)?))?/i
  );
  if (mTower) {
    const [, t1, t2, roomRaw] = mTower;
    const zone = describeTowerZone(t1);
    if (!roomRaw) {
      return {
        title: `Couloir Tours ${t1}-${t2}`,
        hint: `Barre reliant la Tour ${t1} et la Tour ${t2} — ${zone}.`,
      };
    }
    const normRoom = roomRaw.replace(/\s*(?:et|&|\/)\s*/gi, " & ").toUpperCase();
    const floor = formatFloorFR(normRoom);
    const label = normRoom.includes("&") ? `Salles ${normRoom}` : `Salle ${normRoom}`;
    return {
      title: floor ? `Tours ${t1}-${t2} · ${floor} · ${label}` : `Tours ${t1}-${t2} · ${label}`,
      hint: `Montez par la Tour ${t1} ou la Tour ${t2} (${zone}), puis suivez le couloir ${t1}-${t2}.`,
    };
  }

  const mSingleTower = cleaned.match(/^(?:tour\s*)?([1-6][1-6])$/i);
  if (mSingleTower) {
    const t = mSingleTower[1];
    return {
      title: `Tour ${t}`,
      hint: `Située en ${describeTowerZone(t)} sur le Gril d'Albert.`,
    };
  }

  const mAmphiNum = cleaned.match(
    /^(?:salle\s*:?\s*)?(?:amphi(?:th[eé][aâ]tre)?[.\s\-]*)?([1-6][2-6][a-z]?)$/i
  );
  if (mAmphiNum && (/amphi/i.test(cleaned) || /[a-z]$/i.test(mAmphiNum[1]))) {
    const code = mAmphiNum[1].toUpperCase();
    const tw = code.slice(0, 2);
    return {
      title: `Amphithéâtre ${code} (accès pied de la Tour ${tw})`,
      hint: `Accès depuis la dalle Jussieu au pied de la Tour ${tw} — ${describeTowerZone(tw)}.`,
    };
  }

  const mCassan = cleaned.match(/^(?:amphi(?:th[eé][aâ]tre)?[.\s\-]*)?([ab][1-3])$/i);
  if (mCassan) {
    const code = mCassan[1].toUpperCase();
    const wing = code.startsWith("A") ? "A" : "B";
    return {
      title: `Amphithéâtre ${code} — Barre Cassan (Aile ${wing})`,
      hint: `Situé tout au Nord du campus dans la Barre Cassan (aile ${wing}, le long du Quai Saint-Bernard).`,
    };
  }

  const mEscAmphi = cleaned.match(/^(?:amphi(?:th[eé][aâ]tre)?[.\s\-]*)?(astier|durand|herpin)$/i);
  if (mEscAmphi) {
    const name = mEscAmphi[1].charAt(0).toUpperCase() + mEscAmphi[1].slice(1).toLowerCase();
    return {
      title: `Amphithéâtre ${name} — Bâtiment Esclangon`,
      hint: "Situé dans le bâtiment Esclangon (angle Sud-Est du campus, à droite de la Tour 66 vers la rue Cuvier).",
    };
  }

  const mAtrium = cleaned.match(/^atrium(?:[.\s,\-]+(?:salle\s*)?([0-9][0-9a-z]*))?$/i);
  if (mAtrium) {
    const room = (mAtrium[1] || "").toUpperCase();
    const floor = formatFloorFR(room);
    return {
      title: room
        ? `Bâtiment Atrium · ${floor ? `${floor} · ` : ""}Salle ${room}`
        : "Bâtiment Atrium",
      hint: "Grand bâtiment situé à l'Est des Tours 53 et 54 (côté rue Cuvier).",
    };
  }

  const mEscRoom = cleaned.match(
    /^(?:b[aâ]t(?:iment)?\.?\s*)?esclangon(?:[\s,.\-]+(?:salle\s*)?([0-9][0-9a-z]*))?$/i
  );
  if (mEscRoom) {
    const room = (mEscRoom[1] || "").toUpperCase();
    const floor = formatFloorFR(room);
    return {
      title: room
        ? `Bâtiment Esclangon · ${floor ? `${floor} · ` : ""}Salle ${room}`
        : "Bâtiment Esclangon",
      hint: "Situé à l'angle Sud-Est du campus (prolongement Est de la Tour 66, accès rue Jussieu / rue Cuvier).",
    };
  }

  return null;
}

function renderRoomLookup() {
  const raw = el.roomLookupInput.value.trim();
  if (!raw) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent =
      "Lecture rapide : 24.34.105 = couloir entre les Tours 24 et 34, 1er étage, salle 105 (1er chiffre 1→6 d'Ouest en Est ; 2e chiffre 1→6 du Quai Saint-Bernard vers le métro Jussieu).";
    el.roomLookupResult.replaceChildren(p);
    return;
  }

  const decoded = explainJussieuRoom(raw);
  if (!decoded) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent =
      "Format non reconnu. Essayez par ex. 24.34.105, 14/15/406, Amphi 25, Amphi 56A, Amphi A1, Atrium 251 ou Astier.";
    el.roomLookupResult.replaceChildren(p);
    return;
  }

  const title = document.createElement("p");
  title.className = "room-lookup-title";
  title.textContent = decoded.title;

  const hint = document.createElement("p");
  hint.className = "room-lookup-hint";
  hint.textContent = decoded.hint;

  el.roomLookupResult.replaceChildren(title, hint);
}

/* ---- Construction URL, Google Agenda, webcal:// et permalien ---- */

function buildQueryParams() {
  const params = new URLSearchParams();
  params.set("level", state.level);
  params.set("parcours", state.specialty);

  const ueTokens = Array.from(state.selected.values()).map((item) =>
    item.group ? `${item.code}:${item.group}` : item.code
  );
  params.set("ue", ueTokens.join(","));

  if (!el.optGeneral.checked) params.set("general", "0");
  if (el.optRooms.checked) params.set("rooms", "1");
  if (el.optHideCancelled.checked) params.set("cancelled", "hide");
  if (el.optClean.checked) params.set("clean", "1");
  const cleanRoom = sanitizeRoomValue(state.anglaisRoom).trim();
  if (state.selected.has("ANGLAIS") && cleanRoom) {
    params.set("anglais_room", cleanRoom);
  }
  return params;
}

function buildSubscriptionUrl() {
  if (state.selected.size === 0) return "";
  const path = `/api/ics?${buildQueryParams().toString()}`;
  return state.apiBase ? `${state.apiBase}${path}` : path;
}

function updateGeneratedUrl() {
  const url = buildSubscriptionUrl();
  el.resultUrl.value = url;
  el.copyStatus.textContent = "";

  const hasSelection = Boolean(url);
  const hasAbsoluteApi = /^https?:\/\//i.test(url);

  el.copyBtn.disabled = !hasSelection;
  el.shareBtn.disabled = !hasSelection;

  if (hasSelection && hasAbsoluteApi) {
    const webcalUrl = url.replace(/^https?:\/\//i, "webcal://");
    el.gcalLink.href = `https://calendar.google.com/calendar/r?cid=${encodeURIComponent(webcalUrl)}`;
    el.gcalLink.setAttribute("aria-disabled", "false");
    el.webcalLink.href = webcalUrl;
    el.webcalLink.setAttribute("aria-disabled", "false");
    el.downloadLink.href = `${url}&download=1`;
    el.downloadLink.setAttribute(
      "download",
      `edt-${state.level.toLowerCase()}-${state.specialty.toLowerCase()}.ics`
    );
    el.downloadLink.setAttribute("aria-disabled", "false");
  } else {
    el.gcalLink.href = "#";
    el.gcalLink.setAttribute("aria-disabled", "true");
    el.webcalLink.href = "#";
    el.webcalLink.setAttribute("aria-disabled", "true");
    el.downloadLink.href = "#";
    el.downloadLink.removeAttribute("download");
    el.downloadLink.setAttribute("aria-disabled", "true");
  }
}

async function copyTextToClipboard(text, statusEl, message) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (_err) {
    const tmp = document.createElement("textarea");
    tmp.value = text;
    document.body.appendChild(tmp);
    tmp.select();
    document.execCommand("copy");
    tmp.remove();
  }
  statusEl.textContent = message;
}

/* ---- Événements ---- */

function bindEvents() {
  el.themeToggle.addEventListener("click", toggleTheme);

  for (const radio of el.levelRadios) {
    radio.addEventListener("change", () => {
      if (radio.checked) {
        state.level = radio.value;
        state.optionParcoursTab = "";
        refreshSelectionViews();
      }
    });
  }

  for (const radio of el.semesterRadios) {
    radio.addEventListener("change", () => {
      if (radio.checked) {
        state.semesterFilter = radio.value;
        updateParcoursHeader();
        renderUeList();
        renderOptionParcoursTabs();
        renderOptionResults();
      }
    });
  }

  el.specialty.addEventListener("change", () => {
    state.specialty = el.specialty.value;
    if (state.optionParcoursTab === state.specialty) {
      state.optionParcoursTab = "";
    }
    refreshSelectionViews();
  });

  el.selectAllBtn.addEventListener("click", () => {
    const parcoursKey = `${state.level}_${state.specialty}`;
    for (const ue of getCurrentParcoursUes(true)) {
      if (!state.selected.has(ue.code)) {
        state.selected.set(ue.code, {
          code: ue.code,
          name: getCourseDisplayName(ue),
          groups: ue.groups || [],
          group: ue.groups && ue.groups.length > 0 ? String(ue.groups[0]) : "",
          sourceParcours: parcoursKey,
          semester: ue.semester || "",
        });
      }
    }
    refreshSelectionViews();
  });

  el.clearParcoursBtn.addEventListener("click", () => {
    for (const ue of getCurrentParcoursUes(true)) {
      state.selected.delete(ue.code);
    }
    refreshSelectionViews();
  });

  el.clearExtrasBtn.addEventListener("click", () => {
    const currentCodes = new Set(getCurrentParcoursUes(false).map((u) => u.code));
    for (const code of Array.from(state.selected.keys())) {
      if (!currentCodes.has(code)) {
        state.selected.delete(code);
      }
    }
    refreshSelectionViews();
  });

  el.resetBtn.addEventListener("click", () => {
    state.selected.clear();
    state.optionParcoursTab = "";
    state.anglaisRoom = "";
    el.ueSearch.value = "";
    el.optGeneral.checked = true;
    el.optRooms.checked = true;
    el.optHideCancelled.checked = false;
    el.optClean.checked = false;
    localStorage.removeItem(STORAGE_STATE_KEY);
    if (window.location.search) {
      window.history.replaceState(null, "", window.location.pathname);
    }
    refreshSelectionViews();
  });

  el.ueSearch.addEventListener("input", () => {
    if (el.ueSearch.value.trim()) {
      state.optionParcoursTab = "";
      renderOptionParcoursTabs();
    }
    renderOptionResults();
  });

  el.ueSearch.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      el.ueSearch.value = "";
      renderOptionResults();
      el.ueSearch.blur();
    } else if (event.key === "Enter") {
      const firstUnchecked = findOptionSearchMatches(el.ueSearch.value).find(
        (u) => !state.selected.has(u.code)
      );
      if (firstUnchecked) {
        event.preventDefault();
        toggleUe(firstUnchecked, firstUnchecked.sourceParcours, true);
      }
    }
  });

  // Raccourci clavier "/" pour focaliser la recherche d'options
  document.addEventListener("keydown", (event) => {
    if (
      event.key === "/" &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey &&
      !/^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName)
    ) {
      event.preventDefault();
      el.ueSearch.focus();
    }
  });

  for (const opt of [el.optGeneral, el.optRooms, el.optHideCancelled, el.optClean]) {
    opt.addEventListener("change", () => {
      updateGeneratedUrl();
      saveSelection();
    });
  }

  el.roomLookupInput.addEventListener("input", renderRoomLookup);

  el.copyBtn.addEventListener("click", () => {
    if (el.resultUrl.value) {
      copyTextToClipboard(el.resultUrl.value, el.copyStatus, "URL copiée.");
    }
  });

  el.shareBtn.addEventListener("click", () => {
    if (state.selected.size === 0) return;
    const shareUrl = `${window.location.origin}${window.location.pathname}?${buildQueryParams().toString()}`;
    copyTextToClipboard(shareUrl, el.copyStatus, "Lien de partage copié.");
  });

  el.resultUrl.addEventListener("click", () => el.resultUrl.select());
}

function applyCatalog(catalog, isInitialRender) {
  state.catalog = catalog;
  buildSearchIndex();
  if (isInitialRender) {
    if (!restoreFromUrlParams()) {
      restoreFromStorage();
    }
  } else {
    for (const [code, item] of state.selected.entries()) {
      const fresh = state.ueByCode.get(code);
      if (fresh) {
        state.selected.set(code, {
          ...item,
          name: getCourseDisplayName(fresh),
          groups: fresh.groups || [],
          semester: fresh.semester || "",
        });
      }
    }
  }
  syncLevelRadios();
  syncSemesterRadios();
  renderSpecialties();
  refreshSelectionViews();

  const dateFR = formatDateFR(state.catalog.generated_at);
  if (dateFR) {
    el.catalogMeta.textContent = `Catalogue du ${dateFR}`;
  }
}

async function init() {
  syncThemeButton();
  state.apiBase = resolveInitialApiBase();
  bindEvents();

  // 1. Rendu instantané (0 ms) depuis le cache local si déjà visité
  let rendered = false;
  const cached = readCachedCatalog();
  if (cached) {
    applyCatalog(cached, true);
    rendered = true;
  }

  // 2. Chargement rapide de ./catalog.json (< 5 ms)
  try {
    const fresh = await loadFastCatalog();
    writeCachedCatalog(fresh);
    if (!rendered || fresh.generated_at !== (state.catalog && state.catalog.generated_at)) {
      applyCatalog(fresh, !rendered);
      rendered = true;
    }
  } catch (err) {
    if (!rendered) {
      const p = document.createElement("p");
      p.className = "muted";
      p.textContent = err.message;
      el.ueList.replaceChildren(p);
      return;
    }
  }

  // 3. Revalidation silencieuse depuis /api/catalog en arrière-plan
  const fromApi = await revalidateCatalogFromApi();
  if (fromApi && fromApi.generated_at !== (state.catalog && state.catalog.generated_at)) {
    writeCachedCatalog(fromApi);
    applyCatalog(fromApi, false);
  }
}

init();
