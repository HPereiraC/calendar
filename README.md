# MasterCal

![Python](https://img.shields.io/badge/Python_3-3776AB?style=flat-square&logo=python&logoColor=white)
![HTML5](https://img.shields.io/badge/HTML5-E34F26?style=flat-square&logo=html5&logoColor=white)
![CSS](https://img.shields.io/badge/CSS-663399?style=flat-square&logo=css&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?style=flat-square&logo=javascript&logoColor=111111)
![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-2088FF?style=flat-square&logo=githubactions&logoColor=white)

Application web minimaliste qui génère un flux iCalendar (`.ics`) personnalisé pour le **Master Informatique de Sorbonne Université**, filtré par cours, options inter-parcours et groupe de TD/TME — sans framework frontend ni backend (stdlib Python + `requests`, HTML/CSS/JS Vanilla).

![Aperçu de MasterCal](img/preview.png)

## Logique métier

Le serveur CalDAV de l'UFR Informatique publie un seul agenda par parcours (ex. `M1_STL`, `M1_DAC`), mélangeant tous les groupes de TD/TME et embarquant l'historique depuis 2017. MasterCal transforme ces flux bruts en un lien d'abonnement `.ics` sans état, où toute la sélection est portée par l'URL.

### 1. Résolution automatique UE → CalDAV
- Les codes UE suivent une structure déterministe (`[UM|MU][45]IN<parcours>xx`) qui permet de résoudre automatiquement la collection CalDAV source sur les 20 parcours `M1`/`M2`, y compris pour les options suivies dans d'autres spécialités (avec gestion des alias historiques `MIND`/`AI2D`/`CCA`/`HPC`/`QI`).
- Normalisation automatique des variations `MU`/`UM` et des coquilles fréquentes du secrétariat (`U4MIN900`, `UMIN803`, `UM4LANV2`, `UM4BIN704`).

### 2. Filtrage des créneaux, groupes et semestres
- **Créneaux transverses conservés** : cours magistraux (`CM`/`Cours`/`CS`), examens (`Examen`, `ExamenR1`/`R2`, `ER1`/`ER2`), soutenances, réunions de parcours et séances `TD`/`TME` non numérotées.
- **Extraction robuste du groupe** : ciblage strict des motifs de groupe (`TD1`, `TME 2`, `Groupe 1`, `Gr 3`, etc.) en excluant les faux positifs (sessions `R1`/`R2`/`ER1`/`ER2`, chiffres dans les acronymes `ARCHI1`, `ANUM2`, `PC3R`, `IG3D` ou bandeaux `M1S1_Cours2_TD/TME1`).
- **Détection du semestre (`S1` / `S2`)** : déduite automatiquement des dates réelles de chaque UE (les examens de début janvier restant rattachés au `S1`).

### 3. Intégrité iCalendar (RFC 5545)
- **Récurrences cohérentes** : conservation des `RRULE`, des `EXDATE` (vacances/jours fériés) et du couplage `UID` / `RECURRENCE-ID` pour éviter toute fuite d'occurrence d'un groupe exclu.
- **Annulations propres** : en mode masquage, une séance annulée portant un `RECURRENCE-ID` est convertie en `EXDATE` sur l'événement récurrent parent afin que le créneau d'origine ne réapparaisse pas.
- **Compatibilité clients agenda** : conservation des `UID` d'origine (mises à jour sans doublons), `VTIMEZONE` `Europe/Paris` unique, suppression des `VALARM` parasites et repliage strict à 75 octets UTF-8 (`CRLF`).

## Architecture & performances

```text
CalDAV Sorbonne (20 parcours M1/M2)
        │  HTTP Keep-Alive + 304 (If-None-Match / If-Modified-Since)
        ▼
  Backend Python (server.py + src/)
  ├─ Filtrage précoce par année universitaire dès le parsing (~95 % d'historique ignoré)
  ├─ Cache mémoire TTL des flux parsés (15 min) + préchargement parallèle
  ├─ Stale-While-Revalidate sur /api/catalog (réponse immédiate + rafraîchissement async)
  └─ Compression gzip et validation conditionnelle ETag / 304 Not Modified
        │
        ▼
  Frontend statique (docs/ — 15,6 Ko gzippé, zéro dépendance)
  └─ Rendu instantané (cache local + catalogue pré-indexé des 156 cours)
```

| Mesure | Résultat |
| :--- | :--- |
| `GET /api/catalog` (à froid, `gzip`) | **~0,3 ms** (`1,9 Ko`) |
| `GET /api/ics` (cache chaud) | **< 4 ms** |
| Frontend + catalogue complet (156 UEs) | **15,6 Ko** (`gzip`) |
| Suite de tests unitaires (`unittest`) | **21 tests** (`~17 ms`, CI/CD GitHub Actions) |

## Liens utiles

- **Portail EDT officiel (UFR Informatique)** : [cal.ufr-info-p6.jussieu.fr/master/](https://cal.ufr-info-p6.jussieu.fr/master/)
- **Master Informatique — Sorbonne Université** : [master.informatique.sorbonne-universite.fr](https://master.informatique.sorbonne-universite.fr/)
- **Spécification iCalendar** : [RFC 5545 (IETF)](https://datatracker.ietf.org/doc/html/rfc5545)
- **Inspiration initiale** : [Biskweet/MasterCal](https://github.com/Biskweet/MasterCal)
- **GitHub** : [@HPereiraC](https://github.com/HPereiraC)
