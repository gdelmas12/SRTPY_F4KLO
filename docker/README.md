# Déploiement srt-py en conteneur Docker

Image **autonome** embarquant toute la pile conda (GNU Radio, SoapySDR, digital_rf…)
+ `indiclient`. Cible : **full hardware** — SDR RTL-SDR par USB, moteur **INDI en réseau**.

Build **multi-stage avec `conda-pack`** : l'étape 1 (base micromamba) construit l'env
conda puis le "packe" ; l'étape 2 est une image **Ubuntu 22.04 slim sans conda ni
micromamba**, ne contenant que l'environnement relogé sous `/venv`. Résultat : image
sensiblement plus légère qu'une image conda complète.

Rien à installer sur le serveur cible hormis Docker : tout est dans l'image.

---

## 0. Déploiement automatisé

Pour un déploiement complet en une commande — contrôles hôte, cohérence de la config,
build, démarrage, puis validation fonctionnelle :

```bash
./docker/deploy.sh --config-dir /chemin/vers/observatoire
```

Un compte `admin` est créé au passage (uniquement si aucun compte n'existe), avec un mot
de passe **généré aléatoirement et affiché une seule fois** en fin de déploiement — il n'y
a pas de mot de passe par défaut connu d'avance. Pour en imposer un :
`SRT_ADMIN_PASSWORD='…' ./docker/deploy.sh …` ; pour ne rien créer : `--no-admin`.

Voir `docker/INSTALL.md` pour les options (`--dry-run`, `--fix`, `--dash-only`,
`--load-image`…) et le détail de chaque contrôle. Les sections ci-dessous décrivent le
fonctionnement manuel, utile pour comprendre et dépanner.

---

## 1. Prérequis sur l'hôte

- **Docker Engine** + plugin **Compose v2** (`docker compose version`).
- **RTL-SDR** : blacklister le module noyau DVB qui capte sinon le dongle :
  ```bash
  echo 'blacklist dvb_usb_rtl28xxu' | sudo tee /etc/modprobe.d/blacklist-rtl.conf
  sudo modprobe -r dvb_usb_rtl28xxu   # ou rebooter
  ```
- **Serveur INDI** joignable depuis l'hôte (le conteneur est en `network_mode: host`,
  donc `MOTOR_PORT: "localhost:7624"` fonctionne si indiserver tourne sur l'hôte,
  ou `"autre-hote:7624"` s'il est distant).

## 2. Préparer la configuration

Le conteneur ne contient **aucune** config : tu montes ton répertoire d'observatoire.
Il doit contenir : `config.yaml`, `schema.yaml`, `sky_coords.csv`, `indi_config.yaml`.

Dans `config.yaml`, pour ce déploiement :

```yaml
MOTOR_TYPE: INDI
MOTOR_PORT: "localhost:7624"     # host:port du serveur INDI
RADIO_AUTOSTART: Yes
DASHBOARD_HOST: 0.0.0.0
DASHBOARD_PORT: 8080
SAVE_DIRECTORY: /data            # <-- chemin ABSOLU vers le volume monté (pas ~/...)
```

> ⚠️ `SAVE_DIRECTORY` doit pointer sur `/data` (volume Docker), sinon les
> sauvegardes atterrissent dans le conteneur et sont perdues à l'arrêt.

## 3. Paramétrer les chemins hôte

Créer un fichier `docker/.env` (non versionné) :

```dotenv
SRT_CONFIG_DIR=/chemin/vers/mon/observatoire
SRT_DATA_DIR=/chemin/vers/mes/sauvegardes
```

À défaut, le compose utilise `./config-example` pour la config et un volume Docker
nommé `srt-data` pour les sauvegardes.

## 4. Build & lancement

```bash
# depuis la racine du dépôt
docker compose -f docker/docker-compose.yml up -d --build

# suivre les logs
docker compose -f docker/docker-compose.yml logs -f

# arrêt
docker compose -f docker/docker-compose.yml down
```

Dashboard : http://<hôte>:8080 (port de `DASHBOARD_PORT`).

## 5. Modes de validation

| Objectif | Comment |
|---|---|
| **Full** (défaut) | tel quel : daemon + dashboard + GNU Radio + moteur INDI |
| **UI seule** (sans SDR) | ajouter `SRT_DASH_ONLY: "1"` dans `environment:` du compose |
| **Sans moteur** | `MOTOR_TYPE: NONE` dans `config.yaml` |
| **Sans SDR** | `RADIO_AUTOSTART: No` dans `config.yaml` |

## 6. Vérifications utiles

Le plus simple est de rejouer la batterie complète (conteneur, config, dashboard, daemon
ZMQ, INDI, RTL-SDR, persistance) :

```bash
./docker/smoke-test.sh
```

À la main, ponctuellement :

```bash
# Le conteneur voit-il le dongle RTL-SDR ?
docker compose -f docker/docker-compose.yml exec srt SoapySDRUtil --find

# Le serveur INDI est-il joignable ?
docker compose -f docker/docker-compose.yml exec srt python -c \
  "import socket; socket.create_connection(('localhost',7624),3); print('INDI OK')"

# Santé du conteneur (healthcheck embarqué)
docker compose -f docker/docker-compose.yml ps
```

## 7. Notes techniques

- **Base conda obligatoire au build** : `gnuradio`, `soapysdr`, `digital_rf`, `rtl-sdr`
  ne sont pas sur PyPI. L'étape 1 part donc de micromamba, pas de `python:3.x`.
- **conda-pack / `/venv`** : l'env est relogé sous `/venv` (chemin identique build↔runtime,
  requis par `conda-unpack`). L'entrypoint fait `source /venv/bin/activate`. Le runtime
  Ubuntu 22.04 partage la glibc de la base jammy → binaires compatibles.
- **`network_mode: host`** : choisi pour que le moteur INDI (réseau) et les 6 ports ZMQ
  internes (5555–5563, loopback) fonctionnent sans mapping. En contrepartie les
  directives `ports:` sont ignorées (le dashboard écoute directement sur l'hôte).
- **`privileged: true`** : simplifie l'accès aux nœuds `/dev/bus/usb` du RTL-SDR.
  Pour durcir, remplacer par un mapping `devices:` explicite + `group_add: [plugdev]`.
- **`.dockerignore`** : le fichier `docker/Dockerfile.dockerignore` (lu par BuildKit)
  exclut `.git`, caches et sauvegardes du contexte de build.
- **Daemon + dashboard dans un seul conteneur** : ils sont couplés par ZMQ sur loopback
  avec des ports codés en dur ; les séparer n'apporterait rien pour de la validation.
