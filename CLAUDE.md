# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Projet

Port Python du logiciel SRT (Small Radio Telescope) de Haystack Observatory / MIT. Contrôle une antenne radio et acquiert des spectres via GNU Radio. Interface web (Dash/Flask) servie par waitress.

## Installation et build

**Toutes les dépendances clés sont sur conda uniquement** — `gnuradio`, `digital_rf`, `soapysdr`, `rtl-sdr` ne sont pas sur PyPI. L'installation via pip seul échoue.

```bash
# Build conda
conda build recipe/ -c conda-forge

# Installer localement après build
conda install -c file://${CONDA_PREFIX}/conda-bld/ -c conda-forge srt-py

# Développement sans installation (recommandé)
conda develop .
```

## Lancement

```bash
# Lancement complet (daemon + dashboard)
python bin/srt_runner.py --config_dir=PATH_TO_CONFIG_DIR

# Dashboard seul (sans GNU Radio, utile pour debug UI)
python bin/srt_runner.py --config_dir=PATH_TO_CONFIG_DIR --dash_only

# Contrôleur CLI (envoie des commandes au daemon via ZMQ)
python bin/srt_controller.py --config_dir=PATH_TO_CONFIG_DIR
```

Le `config_dir` doit contenir `config.yaml`, `schema.yaml` et `sky_coords.csv`.

## Architecture

Deux `multiprocessing.Process` lancés par `srt_runner.py` :
- **Daemon** (`srt/daemon/daemon.py`) : contrôle moteur + acquisition radio + traitement des commandes
- **Dashboard** (`srt/dashboard/`) : interface Flask+Dash servie par waitress

GNU Radio tourne comme sous-processus séparé du daemon (`RadioTask`).

### Ports ZMQ (codés en dur)

| Port | Flux |
|------|------|
| 5555 | Daemon → Dashboard (status, PUB/SUB) |
| 5556 | Dashboard → Daemon (commandes, PUSH/PULL) |
| 5558 | GNU Radio → Daemon (I/Q avec tags) |
| 5559 | GNU Radio → Dashboard (I/Q brut) |
| 5561 | GNU Radio → Dashboard (spectre brut) |
| 5563 | GNU Radio → Dashboard (spectre calibré) |

## Configuration

La config est validée par `yamale` contre `schema.yaml`. Pour valider manuellement :

```bash
python -c "import yamale; yamale.validate(yamale.make_schema('config/schema.yaml'), yamale.make_data('PATH/config.yaml'))"
```

### Moteur INDI (optionnel)

`MOTOR_TYPE: INDI` nécessite :
- Le package `indiclient` (pip, absent de la recette conda)
- Un fichier `indi_config.yaml` dans le `config_dir`
- `MOTOR_PORT` au format `"host:port"` (ex. `"localhost:7624"`)

## Tests

**Il n'y a pas de tests automatisés.** La validation se fait en lançant l'application. `scripts/` contient des scripts de test matériel individuels (éphémérides, moteur, YAML) — ce ne sont pas des tests pytest.

## Versionnement

La version est gérée par `versioneer` (depuis les tags git) mais aussi codée en dur dans `setup.py` et `srt/__init__.py`. Ces trois sources doivent être synchronisées lors d'une release. Voir le skill `/release-srt`.

## Gotchas

- Si GNU Radio n'est pas installé, ajouter `RADIO_AUTOSTART: No` dans `config.yaml`
- Les ports ZMQ 5555-5563 sont fixes dans le code — ne pas en démarrer deux instances simultanément
- `sky_coords.csv` doit être dans le `config_dir`, pas dans le répertoire du package (bug corrigé dans commit c2b2cd0)
- `conda develop .` est nécessaire pour que les imports fonctionnent sans installation ; `pip install -e .` seul ne suffit pas
