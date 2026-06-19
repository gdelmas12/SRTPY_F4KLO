# Architecture fonctionnelle de srt-py

Port Python du logiciel SRT (Small Radio Telescope) de Haystack Observatory / MIT.
Contrôle une antenne radio motorisée et acquiert des spectres via GNU Radio.

---

## Vue d'ensemble

```
                    ┌──────────────────────────────────────────────────────┐
                    │                   srt_runner.py                      │
                    │        (orchestrateur multiprocessing)               │
                    └───────────────┬──────────────────┬───────────────────┘
                                    │                  │
                    ┌───────────────▼──┐    ┌──────────▼────────────────────┐
                    │   SRT Daemon     │    │    SRT Dashboard              │
                    │  (daemon.py)     │    │  (Dash/Flask via waitress)    │
                    └──────┬───────────┘    └───────────┬───────────────────┘
                           │   ZMQ PUB :5555 (status)   │
                           │◄──────────────────────────►│
                           │   ZMQ PULL :5556 (cmds)    │
                           │                            │
                    ┌──────▼───────────┐                │
                    │  GNU Radio       │                 │
                    │  (subprocess)    │                 │
                    │  XMLRPC :5557    │                 │
                    │  ZMQ :5558/61/63 │◄────────────────┘
                    └──────────────────┘
```

---

## Bloc 1 — Point d'entrée et configuration

### `bin/srt_runner.py`
Lance les deux processus (daemon + dashboard) en `multiprocessing.Process`.
Modes d'exécution :
- **Normal** : daemon + dashboard
- **`--dash_only`** : dashboard seul (sans GNU Radio, pour debug UI)
- **`RUN_HEADLESS: Yes`** (config) : daemon seul sans interface web

Validation de la configuration avant tout lancement :
- Existence du `config_dir`, de `sky_coords.csv`, `schema.yaml`, `config.yaml`
- Validation yamale de `config.yaml` contre `schema.yaml`

### `srt/config_loader.py`
- `validate_yaml_schema()` — valide un YAML contre son schéma yamale
- `load_yaml()` — parse un fichier YAML en dict Python
- `load_indi_config()` — charge et valide `indi_config.yaml` (optionnel, uniquement si `MOTOR_TYPE: INDI`)

### Fichiers de configuration

| Fichier | Rôle |
|---------|------|
| `config.yaml` | Configuration principale (moteur, radio, dashboard, limites Az/El) |
| `schema.yaml` | Schéma de validation yamale pour `config.yaml` |
| `sky_coords.csv` | Liste des objets célestes à suivre (nom, système de coordonnées, RA/Dec ou L/B) |
| `indi_config.yaml` | Paramètres INDI (device, propriétés Az/El) — optionnel |
| `indi_schema.yaml` | Schéma de validation pour `indi_config.yaml` |
| `calibration.json` | Valeurs de calibration persistées entre sessions (auto-généré) |

Paramètres clés de `config.yaml` :
```yaml
MOTOR_TYPE: NONE | ALFASPID | H180MOUNT | PUSHROD | INDI
RADIO_CF: 1420000000      # Fréquence centrale (Hz) — raie HI 21cm
RADIO_SF: 2400000         # Taux d'échantillonnage SDR (Hz)
RADIO_NUM_BINS: 256       # Résolution spectrale (bins FFT)
RADIO_INTEG_CYCLES: 100000
RADIO_AUTOSTART: Yes      # Démarrer GNU Radio automatiquement
```

---

## Bloc 2 — Daemon principal

### `srt/daemon/daemon.py` — `SmallRadioTelescopeDaemon`

Cœur du système. Tourne dans son propre processus. Orchestre 5 threads internes
et une boucle principale de traitement de commandes.

#### Threads internes

| Thread | Méthode | Rôle |
|--------|---------|------|
| `ephemeris_tracker_thread` | `update_ephemeris_location()` | Recalcule Az/El de tous les objets toutes les 10 s, met à jour la destination du rotor si tracking actif |
| `rotor_pointing_thread` | `update_rotor_status()` | Envoie les commandes Az/El au moteur, lit sa position en retour, pousse les coords galactiques à GNU Radio |
| `command_queueing_thread` | `update_command_queue()` | Écoute ZMQ PULL :5556, place les commandes dans la Queue interne |
| `status_thread` | `update_status()` | Publie le statut JSON complet toutes les 0,5 s sur ZMQ PUB :5555 |
| `radio_thread` | `update_radio_settings()` | Consomme la `radio_queue` interne et envoie les paramètres à GNU Radio via XMLRPC :5557 |

#### Boucle principale de commandes

Parseur de commandes textuelles reçues via ZMQ. Syntaxe :

| Commande | Action |
|----------|--------|
| `<objet>` | Pointer vers l'objet et activer le tracking |
| `<objet> n` | N-point scan (grille 5×5) autour de l'objet |
| `<objet> b` | Beam-switch (oscillation ±beamwidth) autour de l'objet |
| `azel <az> <el>` | Pointer à des coordonnées Az/El fixes |
| `offset <daz> <del>` | Décalage angulaire depuis la destination courante |
| `stow` | Retour à la position de stockage |
| `cal` | Pointer vers la position de calibration |
| `calibrate` | Lancer la calibration radio |
| `record [<nom>]` | Démarrer l'enregistrement (`.rad`, `.fits`, ou I/Q brut) |
| `roff` | Arrêter l'enregistrement |
| `freq <MHz>` | Changer la fréquence centrale |
| `samp <MHz>` | Changer le taux d'échantillonnage |
| `<N>` | Sleep N secondes |
| `lst:<HH:MM:SS>` | Attendre jusqu'à l'heure UTC spécifiée |
| `quit` | Arrêt propre (stow + arrêt GNU Radio) |

#### Scans avancés

**N-point scan** (`n_point_scan`) :
Grille 5×5 de 25 points espacés de `BEAMWIDTH/2` autour de la source.
Collecte la puissance intégrée à chaque point via ZMQ :5561.
Résultat stocké dans `self.n_point_data` et affiché dans le dashboard.

**Beam-switch** (`beam_switch`) :
`3 × NUM_BEAMSWITCHES` positions oscillant entre −beamwidth, 0, +beamwidth en azimut.
Permet la soustraction de fond de ciel.

#### Calibration

`calibrate()` déclenche `RadioCalibrateTask` (sous-processus GNU Radio).
Résultat : `calibration.json` contenant `cal_values` (tableau par bin)
et `cal_power` (puissance de référence). Ces valeurs sont poussées à GNU Radio via XMLRPC.

---

## Bloc 3 — Contrôle moteur

### `srt/daemon/rotor_control/rotors.py` — `Rotor`

Façade unique pour tous les types de moteurs. Vérifie les limites Az/El avant chaque
commande. Interface : `get_azimuth_elevation()` / `set_azimuth_elevation(az, el)`.

### `srt/daemon/rotor_control/motors.py`

Hiérarchie de classes héritant de `Motor` (ABC) :

| Classe | `MOTOR_TYPE` | Transport | Notes |
|--------|-------------|-----------|-------|
| `NoMotor` | `NONE` | — | Simulation / antenne fixe |
| `Rot2Motor` | `ALFASPID` | Série (RS-232) | Protocole ROT2 (SPID MD-01/02). Résolution 1/2/4 pulses/deg. |
| `H180Motor` | `H180MOUNT` | Série 2400 baud | Port C du SRT original Haystack. Comptage d'impulsions. |
| `PushRodMotor` | `PUSHROD` | Série 2000 baud | Anciens montures SRT à tiges de poussée. Cinématique non-linéaire. |

### `srt/daemon/rotor_control/indi_motor.py` — `INDIMotor`

| `MOTOR_TYPE` | `INDI` |
|-------------|--------|
| Transport | TCP via `indiclient` |
| Adresse | `MOTOR_PORT: "host:port"` |
| Config | `indi_config.yaml` (device, propriétés Az/El) |

Envoie `set_and_send_float()` pour pointer, lit `get_float()` pour le statut.
Fallback sur la dernière position connue si la lecture échoue.

---

## Bloc 4 — Calcul des éphémérides

### `srt/daemon/utilities/object_tracker.py` — `EphemerisTracker`

Calcule et met en cache les coordonnées Az/El de tous les objets de `sky_coords.csv`,
plus le Soleil et la Lune (cas spéciaux via `get_sun()` / `get_moon()` AstroPy).

**Cycle de vie du cache** : mise à jour toutes les 10 s, propagation sur 60 s
(dictionnaire `time_interval_dict` par pas de 5 s) pour l'affichage prévisionnel
dans le dashboard.

Fonctions clés :
- `update_all_az_el()` — recalcule les Az/El + VLSR de tous les objets
- `convert_to_gal_coord(az_el)` — conversion AltAz → coordonnées galactiques (l, b)
- `calculate_vlsr_azel(az_el)` — vitesse dans le référentiel LSR pour une direction
- `get_all_azimuth_elevation()` — retourne le dictionnaire `{nom: (az, el)}`

Systèmes de coordonnées supportés dans `sky_coords.csv` : `galactic`, `icrs`, `fk4`, CIRS (interne).

### `srt/daemon/utilities/functions.py`

- `azel_within_range(actual, desired, bounds=(0.5, 0.5))` — teste si l'antenne est pointée (tolérance 0,5° par défaut)
- `get_spectrum(port)` — snapshot rapide d'un spectre depuis un socket ZMQ SUB (utilisé par les scans)
- `sinc_interp2d()` — interpolation sinc 2D (utilisée dans les scans N-point)

---

## Bloc 5 — Traitement radio (GNU Radio)

Tous les sous-processus radio héritent de `RadioTask` (lui-même `multiprocessing.Process`).
GNU Radio est lancé comme sous-processus indépendant ; le daemon le pilote via XMLRPC :5557.

### `srt/daemon/radio_control/radio_task_starter.py`

| Classe | GNU Radio script | Déclencheur daemon |
|--------|----------------|--------------------|
| `RadioProcessTask` | `radio_process.py` | `RADIO_AUTOSTART: Yes` au démarrage |
| `RadioCalibrateTask` | `radio_calibrate.py` | Commande `calibrate` |
| `RadioSaveRawTask` | `radio_save_raw.py` | `record` (sans extension ou sans `.rad`/`.fits`) |
| `RadioSaveSpecRadTask` | `radio_save_spec.py` | `record <nom>.rad` |
| `RadioSaveSpecFitsTask` | `radio_save_spec_fits.py` | `record <nom>.fits` |

### Paramètres XMLRPC envoyés à GNU Radio

| Paramètre | Description |
|-----------|-------------|
| `freq` | Fréquence centrale + correction (Hz) |
| `samp_rate` | Taux d'échantillonnage (Hz) |
| `motor_az`, `motor_el` | Position antenne courante |
| `glat`, `glon` | Coordonnées galactiques courantes |
| `soutrack` | Nom de la source suivie (ou `at_stow`, `azel_X_Y`) |
| `vlsr` | Vitesse LSR (km/s) pour correction Doppler |
| `tsys`, `tcal` | Températures système et calibration (K) |
| `cal_pwr`, `cal_values` | Coefficients de calibration |
| `beam_switch` | Indice de position beam-switch (0 = désactivé) |
| `is_running` | Bool — arrêt propre du processus GNU Radio |

### Ports ZMQ GNU Radio → extérieur

| Port | Contenu | Consommateurs |
|------|---------|---------------|
| 5557 | XMLRPC (contrôle) | Daemon (`update_radio_settings`) |
| 5558 | I/Q avec tags métadonnées | Daemon |
| 5559 | I/Q brut (complex64) | Dashboard (`RadioThread`) |
| 5561 | Spectre brut (float32) | Dashboard + daemon (scans) |
| 5563 | Spectre calibré (float32) | Dashboard |

### Formats de sauvegarde

| Format | Extension | Librairie | Contenu |
|--------|-----------|-----------|---------|
| I/Q brut | dossier | `digital_rf` | Échantillons complex64 horodatés |
| Spectre .rad | `.rad` | texte | Format Haystack SRT historique |
| Spectre FITS | `.fits` | `astropy.io.fits` | Spectres + métadonnées JSON dans le header |

---

## Bloc 6 — Dashboard web

### `srt/dashboard/app.py` — `generate_app()`

Construit l'application Flask + Dash servie par **waitress**.
Lance 4 threads de réception de données au démarrage :

| Thread | Classe | Source | Port |
|--------|--------|--------|------|
| `status_thread` | `StatusThread` | ZMQ SUB ← daemon | 5555 |
| `command_thread` | `CommandThread` | ZMQ PUSH → daemon | 5556 |
| `raw_spectrum_thread` | `SpectrumThread` | ZMQ SUB ← GNU Radio | 5561 |
| `cal_spectrum_thread` | `SpectrumThread` | ZMQ SUB ← GNU Radio | 5563 |

Interval de rafraîchissement configurable : `DASHBOARD_REFRESH_MS` (défaut 1000 ms).

### `srt/dashboard/messaging/`

| Module | Classe | Pattern ZMQ | Description |
|--------|--------|-------------|-------------|
| `status_fetcher.py` | `StatusThread` | SUB | Stocke le dernier JSON de statut daemon |
| `command_dispatcher.py` | `CommandThread` | PUSH | Queue interne → envoi string au daemon |
| `spectrum_fetcher.py` | `SpectrumThread` | SUB | Stocke dernier spectre + historique horodaté |
| `raw_radio_fetcher.py` | `RadioThread` | SUB | Buffer circulaire de 4M échantillons I/Q |

### Pages

**Monitor Page** (`layouts/monitor_page.py`) — page principale de surveillance :
- Graphique Az/El polaire (position courante + objets célestes + horizon)
- Zoom galactique
- Spectre brut et calibré (histogrammes temps réel)
- Puissance intégrée (historique)
- Graphique N-point scan
- Interface de commande manuelle (boutons + champ texte)
- Sélecteur d'objets, boutons stow/cal/record

**System Page** (`layouts/system_page.py`) — informations système :
- Contact d'urgence
- Queue de commandes et commande en cours
- Liste des fichiers enregistrés (avec téléchargement si `DASHBOARD_DOWNLOADS: Yes`)
- Journal des messages d'erreur du daemon

### `srt/dashboard/layouts/graphs.py`

Générateurs de figures Plotly : `generate_az_el_graph`, `generate_spectrum_graph`,
`generate_power_history_graph`, `generate_npoint`, `generate_zoom_graph`, etc.

---

## Bloc 7 — Interface CLI

### `bin/srt_controller.py`

Interface en ligne de commande pour interagir avec un daemon en cours d'exécution.

| Sous-commande | Action |
|---------------|--------|
| `status [--status_parameter <clé>]` | Affiche le JSON de statut (ou une sous-clé) depuis ZMQ :5555 |
| `command <cmd>` | Envoie une commande texte au daemon via ZMQ :5556 |
| `command_file <fichier>` | Lit un fichier ligne par ligne et envoie chaque ligne comme commande |

Options `--host` et `--port` permettent un contrôle à distance.

---

## Bloc 8 — Post-traitement

### `srt/postprocessing/readrad.py`

- `read_radfile(filename)` — parse un fichier `.rad` Haystack en dict Python.
  Retourne `{timestamp: {DATE, Fstart, spectrum, integrations, ...}}`.

### `examples/galactic_rotation_curve.py`

Script d'exemple : charge des fichiers FITS (`g00.fits` … `g90.fits`) pour
des pointages galactiques G0°→G90°, moyenne les spectres, et trace la courbe
de rotation galactique.

---

## Flux de données complet

```
SDR (RTL-SDR / SoapySDR)
        │ (I/Q)
        ▼
  GNU Radio (radio_process.py)
        │ XMLRPC :5557 ◄─────────── Daemon (update_radio_settings)
        │ ZMQ PUB :5561 (spectre brut) ──────► Daemon (scans) + Dashboard
        │ ZMQ PUB :5563 (spectre calibré) ──► Dashboard
        │ ZMQ PUB :5559 (I/Q brut) ──────────► Dashboard
        │ ZMQ PUB :5558 (I/Q+tags) ──────────► RadioSaveRaw

  Moteur (série / INDI)
        │ Az/El mesuré
        ▼
  Daemon (update_rotor_status)
        │ → coordonnées galactiques → radio_queue → XMLRPC → GNU Radio
        │ → statut JSON → ZMQ PUB :5555 → Dashboard / srt_controller
        ▲
  ZMQ PULL :5556 ◄── Dashboard (CommandThread) ◄── Utilisateur web
                 ◄── srt_controller CLI ◄─────────── Terminal

  EphemerisTracker (AstroPy)
        │ → az_el_dict → rotor_destination (tracking)
        │ → time_interval_dict → Dashboard (graphique Az/El prévisionnel)
```

---

## Dépendances système clés

| Dépendance | Rôle | Source |
|-----------|------|--------|
| `gnuradio` | Traitement SDR temps réel | conda-forge uniquement |
| `digital_rf` | Sauvegarde I/Q brut HDF5 | conda-forge uniquement |
| `soapysdr` / `rtl-sdr` | Drivers SDR | conda-forge uniquement |
| `astropy` | Éphémérides, coordonnées célestes | conda / pip |
| `zmq` (pyzmq) | Communications inter-processus | pip / conda |
| `dash` + `flask` + `waitress` | Interface web | pip / conda |
| `plotly` | Graphiques interactifs | pip / conda |
| `yamale` | Validation YAML | pip |
| `indiclient` | Contrôle INDI (optionnel) | pip |
