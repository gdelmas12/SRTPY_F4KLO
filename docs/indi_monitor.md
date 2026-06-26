## Small Radio Telescope Docs
#### Moniteur INDI (`scripts/indi_monitor.py`)

Processus de surveillance du **serveur INDI** utilisé par srt-py lorsque
`MOTOR_TYPE: INDI`. Lance un **processus indépendant** qui ouvre sa propre
connexion INDI, interroge périodiquement le device et affiche en console l'état
de la liaison **avec une couleur par état INDI**. Utile pour diagnostiquer la
connexion au serveur, le suivi (slew) et la position de l'antenne sans dépendre
du daemon.

Le moniteur lit ses paramètres de connexion dans le **répertoire de
configuration** (`indi_config.yaml`), donc exactement la même source que le
daemon. Il fait de la **lecture seule** : aucune commande de pointage n'est
envoyée, plusieurs clients INDI peuvent lire le même serveur — on peut donc le
lancer pendant que le daemon tourne.

Voir aussi : le driver [`indi_motor.py`](../srt/daemon/rotor_control/indi_motor.py)
(même API `indiclient` et même conversion de coordonnées), et la section
« Moteur INDI » du `CLAUDE.md`.

### Source des paramètres

Lus dans `<config_dir>/indi_config.yaml` :

| Clé                 | Rôle                                                          |
|---------------------|--------------------------------------------------------------|
| `host` / `port`     | Adresse du serveur INDI.                                      |
| `device`            | Nom du device INDI à interroger.                              |
| `az_property` / `az_element` | Propriété/élément lus pour l'axe « azimut » (ou RA).  |
| `el_property` / `el_element` | Propriété/élément lus pour l'axe « élévation » (ou Dec).|
| `poll_interval`     | Intervalle d'interrogation (s), défaut `1.0`.                 |
| `coordinate_system` | `equatorial` ou `horizontal`.                                |
| `latitude` / `longitude` | Site d'observation, requis en `equatorial`.             |

Si `host`/`port` sont absents de `indi_config.yaml`, le moniteur retombe sur
`MOTOR_PORT` (`"host:port"`) de `config.yaml` dans le même répertoire.

### Format d'affichage

Deux types de lignes :

```
HH:MM:SS.mmm  [INDI-STAT]  état=<État>  <valeurs brutes>  -> Az=…° El=…°
HH:MM:SS.mmm  [ INDI-EVT]  <événement (connexion, changement d'état, erreur)>
```

- **`INDI-STAT`** — état INDI de la propriété de coordonnées
  (`Idle` / `Ok` / `Busy` / `Alert` / `Unknown`, coloré), valeurs brutes
  (`RA=…h Dec=…°` en équatorial, sinon `Az=…° El=…°`) et, en système
  équatorial, la **conversion Az/El** calculée comme `INDIMotor`
  (`FK5(equinox=now)` → `AltAz`).
- **`INDI-EVT`** — événements ponctuels : (re)connexion, **transition d'état**
  (ex. `Idle -> Busy` pendant un slew, affichée même hors mode verbeux), perte
  de connexion, erreurs de lecture.
- **`INDI-RAW`** (option `--raw`, magenta) — les **trames XML INDI brutes**
  telles que reçues du serveur (`defNumberVector`, `setNumberVector`, etc.),
  utiles pour déboguer le protocole. Voir ci-dessous.

### Trames brutes (`--raw`)

`indiclient` ne fournit pas de hook public sur les octets reçus, mais son thread
récepteur fait `log.debug(data)` sur le **logger racine** quand son attribut
`verbose` est actif. L'option `--raw` active ce `verbose` et branche un handler
de logging **filtré sur la fonction `_receive`** : seules les trames INDI sont
affichées (tag `[ INDI-RAW]`), pas les éventuels logs debug d'autres
bibliothèques. Les trames provenant du thread récepteur, l'affichage est
sérialisé par un verrou pour ne pas s'entremêler avec les lignes `STAT`/`EVT`.
Le découpage suit les `recv()` du socket : une ligne brute peut contenir
plusieurs trames ou une trame partielle.

Couleurs d'état : `Idle` blanc, `Ok` vert, `Busy` jaune, `Alert`/`Unknown`
rouge.

### Connexion et robustesse

En cas de perte de connexion (serveur arrêté, réseau coupé, échecs de lecture
consécutifs), le moniteur le signale puis **se reconnecte automatiquement** avec
un back-off exponentiel (de `poll_interval` jusqu'à 30 s). Une valeur de
position absente (`get_float` renvoie `None` : propriété inconnue ou pas encore
reçue) est signalée sans planter le moniteur.

### Options

| Option              | Effet                                                                      |
|---------------------|----------------------------------------------------------------------------|
| `--config_dir DIR`  | Répertoire contenant `indi_config.yaml` (défaut : `/home/gdelmas/Observatoire/config`). |
| `--interval SEC`    | Intervalle d'interrogation, override du `poll_interval` du YAML.            |
| `--once`            | Effectue une seule mesure puis sort (code retour `0` si OK, `1` sinon).     |
| `--verbose` / `-v`  | Affiche une ligne de statut à chaque cycle, même sans changement d'état.    |
| `--raw`             | Affiche aussi les trames XML INDI brutes reçues du serveur (tag `[ INDI-RAW]`). |

### Exemples

```bash
# Surveillance avec la config locale de l'observatoire (défaut)
python scripts/indi_monitor.py

# Autre répertoire de config
python scripts/indi_monitor.py --config_dir /chemin/vers/config

# Forcer l'intervalle d'interrogation
python scripts/indi_monitor.py --interval 2

# Check ponctuel (cron / script), code retour exploitable
python scripts/indi_monitor.py --once

# Tout afficher à chaque cycle
python scripts/indi_monitor.py --verbose

# Afficher aussi les trames XML INDI brutes (debug protocole)
python scripts/indi_monitor.py --raw
```

### Notes d'implémentation

- **Aucune dépendance nouvelle** : `indiclient` est déjà requis par le moteur
  INDI, `astropy` et `yaml` sont déjà des dépendances du projet ; `colorama`
  est utilisé s'il est présent (sinon les codes ANSI suffisent sous Linux).
- **Cohérence avec le daemon** : mêmes appels `indiclient`
  (`get_float`, `_get_vector().get_light()._value`) et même conversion
  RA/Dec → Az/El que `INDIMotor`, pour refléter ce que voit réellement le
  daemon.
- **Validé contre un serveur réel** : connexion à `simulator.f4klo.ampr.org:7624`,
  lecture RA/Dec, conversion Az/El et détection de la transition d'état
  (`Unknown -> Busy`) confirmées.
```
