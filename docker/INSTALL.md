# Procédure d'installation et de validation — srt-py sur poste cible (Docker)

Procédure pas-à-pas pour déployer l'image `srt-py` **full hardware** (SDR RTL-SDR par
USB, moteur **INDI en réseau**) sur un serveur cible, avec la liste des points à
**vérifier** et **valider** à chaque étape.

> Convention : ✅ = point à valider (bloquant), ⚠️ = point d'attention.

---

## Voie automatisée (recommandée)

`docker/deploy.sh` déroule l'intégralité de cette procédure, valide chaque prérequis
**avant** d'agir et exécute la checklist du §8 en fin de course. Chaque échec est
accompagné du remède correspondant.

```bash
# déploiement complet : contrôles hôte → config → build → démarrage → compte → validation
./docker/deploy.sh --config-dir /chemin/vers/observatoire

# variantes utiles
./docker/deploy.sh preflight                  # contrôles hôte seuls
./docker/deploy.sh --dry-run                  # affiche sans rien exécuter
./docker/deploy.sh --fix                      # applique aussi les remèdes sudo (§2)
./docker/deploy.sh --dash-only --no-hardware  # station sans SDR ni moteur
./docker/deploy.sh --load-image srt-py.tar.gz # site hors ligne (cf. §4B)

# revalider un déploiement existant, à tout moment (après reboot, incident…)
./docker/smoke-test.sh
```

### Compte administrateur initial

La phase `admin` crée automatiquement un compte `admin` (rôle *admin*) **si la base ne
contient encore aucun compte** — le dashboard est donc utilisable immédiatement, sans
passer par `scripts/srt_user.py`. Le mot de passe est **généré aléatoirement et affiché
une seule fois** en fin de déploiement :

```
┌─ Compte administrateur initial ────────────────────────────
│  identifiant  : admin
│  mot de passe : Of-LAiFVNrvoCXWA
│
│  Généré aléatoirement, affiché UNE SEULE FOIS : le noter
│  maintenant, puis le changer depuis le dashboard.
└────────────────────────────────────────────────────────────
```

⚠️ Il n'y a **volontairement pas** de mot de passe par défaut connu d'avance : le
dashboard pilote une antenne et, avec `network_mode: host` + `DASHBOARD_HOST: 0.0.0.0`,
il est exposé à tout le réseau local.

```bash
# imposer un identifiant / un mot de passe (variable préférée à l'argument :
# un mot de passe passé en argument est visible dans « ps »)
SRT_ADMIN_PASSWORD='…' ./docker/deploy.sh --admin-user gdelmas

# ne créer aucun compte (provisionnement manuel)
./docker/deploy.sh --no-admin

# rejouer seulement cette phase (sans effet si un compte existe déjà)
./docker/deploy.sh admin
```

La phase est ignorée si `DASHBOARD_AUTH: No`.

⚠️ **Comptes suivants — `srt_user.py` ne fonctionne pas directement sur l'hôte.** Le
conteneur tourne en `root` : `srt_auth.db` et `.srt_secret_key` sont donc créés dans le
config_dir en `root:root`, mode `0600`. Un `scripts/srt_user.py` lancé sous ton compte
échoue en *permission denied*. Trois voies possibles :

**1. Depuis le conteneur** (recommandé — aucune dépendance sur l'hôte). Le script passe en
argument et le mot de passe par stdin, pour qu'il n'apparaisse pas dans `ps` :

```bash
read -rsp "Mot de passe : " PW && echo
printf '%s' "$PW" | docker compose -f docker/docker-compose.yml exec -T srt \
  /venv/bin/python -c 'import os, sys
from pathlib import Path
from srt.dashboard.auth.store import UserStore
store = UserStore(Path(os.environ.get("CONFIG_DIR", "/config")) / "srt_auth.db")
store.add_user("bob", sys.stdin.read().strip(), role="operator")
print("compte cree")'
unset PW
```

**2. Depuis l'hôte, en root** (nécessite l'environnement conda du projet) :

```bash
sudo python scripts/srt_user.py --config_dir <DIR> add bob --role operator
```

**3. Via l'interface d'administration web**, connecté avec le compte admin.

`scripts/` n'est volontairement pas embarqué dans l'image (`Dockerfile.dockerignore`),
d'où l'appel direct à `UserStore` dans la voie 1. Rôles disponibles : `viewer`,
`operator`, `admin`.

Codes de sortie : `0` OK · `1` contrôles en échec · `2` usage · `3` prérequis manquant ·
`4` délai dépassé. Par défaut le script ne modifie que le projet (`docker/.env`, création
du répertoire de données) ; les actions privilégiées demandent `--fix`, et Docker n'est
jamais installé automatiquement.

La suite de ce document reste la **référence** : elle explique chaque contrôle, et sert
de procédure de repli pour le dépannage. Deux points du §8 ne sont pas automatisables
(affichage du spectre, mouvement réel de l'antenne) et restent à valider à l'œil.

---

## 0. Prérequis matériel et réseau

| Élément | Attendu |
|---|---|
| OS hôte | Linux x86_64 (Ubuntu/Debian recommandé) |
| Dongle RTL-SDR | branché sur un port USB du serveur cible |
| Serveur INDI | joignable depuis l'hôte (local `localhost:7624` ou distant `ip:7624`) |
| Antenne / moteur | piloté par le serveur INDI |
| Accès | `sudo` sur l'hôte, port 8080 libre |

✅ Vérifier avant tout que le dongle est détecté par l'hôte :
```bash
lsusb | grep -i -E "realtek|rtl|2838|2832"
```
Doit lister le dongle (ex. `Realtek Semiconductor RTL2838 DVB-T`).

---

## 1. Installer Docker sur le poste cible

Si Docker n'est pas déjà présent :
```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"    # puis se déconnecter/reconnecter
```

✅ Valider :
```bash
docker version                 # client + serveur répondent
docker compose version         # Compose v2 présent
docker run --rm hello-world    # le daemon exécute bien un conteneur
```

---

## 2. Préparer l'hôte pour le RTL-SDR

Le module noyau DVB capte le dongle par défaut et empêche SoapySDR/osmosdr d'y accéder.

```bash
echo 'blacklist dvb_usb_rtl28xxu' | sudo tee /etc/modprobe.d/blacklist-rtl.conf
sudo modprobe -r dvb_usb_rtl28xxu    # décharge immédiatement ; sinon rebooter
```

✅ Valider que le module n'est plus chargé :
```bash
lsmod | grep dvb_usb_rtl28xxu        # ne doit RIEN renvoyer
```

⚠️ Après un changement de port USB ou un reboot noyau, revérifier ce point.

---

## 3. Vérifier l'accessibilité du serveur INDI

Le conteneur est en `network_mode: host` : il voit le réseau de l'hôte tel quel.

✅ Depuis l'hôte, tester la connexion TCP au serveur INDI :
```bash
# adapter host:port (localhost:7624 si indiserver tourne sur l'hôte)
timeout 3 bash -c 'cat < /dev/null > /dev/tcp/localhost/7624' && echo "INDI joignable"
```

⚠️ Si le serveur INDI tourne **sur l'hôte**, `MOTOR_PORT: "localhost:7624"`.
Si **distant**, mettre son IP/host et vérifier qu'aucun firewall ne bloque le 7624.

---

## 4. Récupérer le code / l'image

Deux options :

**A. Build sur le poste cible** (recommandé si le serveur a accès à Internet) :
```bash
git clone <url-du-depot> srt-py && cd srt-py
# ou copier le dépôt par scp/rsync
docker compose -f docker/docker-compose.yml build
```

**B. Build ailleurs puis transfert de l'image** (serveur cible sans Internet) :
```bash
# sur le poste de build
docker build -f docker/Dockerfile -t srt-py:latest .
docker save srt-py:latest | gzip > srt-py.tar.gz
# transfert (scp/clé USB), puis sur le poste cible :
gunzip -c srt-py.tar.gz | docker load
```

✅ Valider la présence de l'image et sa taille :
```bash
docker images srt-py
```

---

## 5. Déposer la configuration de l'observatoire

Créer sur l'hôte un répertoire de config contenant **tous** ces fichiers :

| Fichier | Rôle |
|---|---|
| `config.yaml` | config principale (voir réglages ci-dessous) |
| `schema.yaml` | schéma de validation yamale |
| `sky_coords.csv` | catalogue d'objets |
| `indi_config.yaml` | host/port/device INDI + mapping az/el |

Réglages **obligatoires** dans `config.yaml` pour ce déploiement :
```yaml
MOTOR_TYPE: INDI
MOTOR_PORT: "localhost:7624"     # host:port du serveur INDI
RADIO_AUTOSTART: Yes
DASHBOARD_HOST: 0.0.0.0
DASHBOARD_PORT: 8080
SAVE_DIRECTORY: /data            # chemin ABSOLU du volume (pas ~/...)
```

✅ Valider la config **avant** de lancer le conteneur :
```bash
# depuis la racine du dépôt, avec l'env conda local si dispo
python -c "import yamale; yamale.validate(yamale.make_schema('CONFIG_DIR/schema.yaml'), \
  yamale.make_data('CONFIG_DIR/config.yaml')); print('config OK')"
```

⚠️ `SAVE_DIRECTORY` doit être `/data` : sinon les acquisitions sont écrites dans le
conteneur et **perdues à l'arrêt**.

---

## 6. Paramétrer les chemins hôte (fichier .env)

Créer `docker/.env` (non versionné) :
```dotenv
SRT_CONFIG_DIR=/chemin/absolu/vers/observatoire
SRT_DATA_DIR=/chemin/absolu/vers/sauvegardes
```

Le `SRT_DATA_DIR` doit exister et être accessible en écriture :
```bash
mkdir -p /chemin/absolu/vers/sauvegardes
```

✅ Valider que Compose résout bien la config (variables, volumes, montages) :
```bash
docker compose -f docker/docker-compose.yml config
```
Vérifier dans la sortie : le montage `SRT_CONFIG_DIR:/config`, `SRT_DATA_DIR:/data`,
`network_mode: host`, `privileged: true`, `/dev/bus/usb`.

---

## 7. Lancer

```bash
docker compose -f docker/docker-compose.yml up -d
docker compose -f docker/docker-compose.yml logs -f
```

✅ Dans les logs, valider l'absence d'erreur au démarrage :
- pas de `FileNotFoundError` sur la config,
- pas d'erreur `MOTOR_TYPE is INDI but no indi_config.yaml`,
- message de démarrage du dashboard (waitress) et du daemon.

---

## 8. Checklist de validation fonctionnelle

À exécuter conteneur démarré. `SRV` = nom du service Compose (`srt`).

### 8.1 ✅ Le conteneur voit le RTL-SDR
```bash
docker compose -f docker/docker-compose.yml exec srt \
  bash -lc 'source /venv/bin/activate && SoapySDRUtil --find'
```
Doit lister un device `driver=rtlsdr`. Sinon → revoir §2 (blacklist) et le montage USB.

### 8.2 ✅ Le conteneur joint le serveur INDI
```bash
docker compose -f docker/docker-compose.yml exec srt \
  bash -lc 'source /venv/bin/activate && python -c \
  "import socket; socket.create_connection((\"localhost\",7624),3); print(\"INDI OK\")"'
```

### 8.3 ✅ Le dashboard répond
```bash
curl -sSI http://localhost:8080/ | head -n1        # attendu : HTTP 200 ou 302 (login)
```
Puis ouvrir `http://<hôte>:8080` dans un navigateur → page de login/dashboard.

### 8.4 ✅ Communication ZMQ daemon ↔ dashboard
Dans le dashboard, les cadrans de statut (position, spectre) doivent se rafraîchir
(intervalle `DASHBOARD_REFRESH_MS`). Un dashboard figé = daemon KO ou ZMQ muet
→ voir le skill `/debug-zmq`.

### 8.5 ✅ Acquisition radio (GNU Radio)
Avec `RADIO_AUTOSTART: Yes`, un spectre calibré doit apparaître dans l'UI. Vérifier
aussi les logs : pas d'exception osmosdr/soapy au lancement du flowgraph.

### 8.6 ✅ Pilotage moteur INDI
Depuis l'UI, envoyer une commande de pointage vers un objet visible, puis vérifier
que la position de l'antenne évolue (retour INDI) sans dépasser `AZLIMITS`/`ELLIMITS`.
⚠️ Au démarrage, aucun ordre ne doit être émis (la cible interne est alignée sur la
position réelle lue via INDI — comportement voulu).

### 8.7 ✅ Persistance des sauvegardes
Lancer une acquisition/enregistrement depuis l'UI, puis vérifier côté hôte :
```bash
ls -l /chemin/absolu/vers/sauvegardes
```
Les fichiers `.rad`/`.fits`/raw doivent y apparaître (montés depuis `/data`).

### 8.8 ✅ Persistance de l'authentification
Un utilisateur créé dans l'admin doit survivre à un redémarrage du conteneur
(`docker compose ... restart`). Vérifier la présence côté hôte, dans le config_dir :
```bash
ls -l /chemin/absolu/vers/observatoire/srt_auth.db \
      /chemin/absolu/vers/observatoire/.srt_secret_key
```
Sortie attendue : deux fichiers **`root:root` en `-rw-------`**. C'est normal — le
conteneur tourne en `root` et c'est lui qui les crée au premier démarrage. Conséquences
pratiques :

- les lire ou les modifier depuis l'hôte demande `sudo` (voir la note sur `srt_user.py`
  dans la section « Voie automatisée ») ;
- le config_dir lui-même doit rester **inscriptible** et ne jamais être monté en `:ro`,
  sinon l'auth ne peut pas créer ces fichiers et le login est réinitialisé à chaque
  démarrage (cf. §10) ;
- pour repartir de zéro sur les comptes (mot de passe admin perdu, par exemple) :

  ```bash
  # suppression depuis le conteneur : il y est root, donc pas de sudo à donner
  docker compose -f docker/docker-compose.yml exec -T srt rm -f /config/srt_auth.db
  ./docker/deploy.sh admin        # recrée « admin » avec un nouveau mot de passe
  ```

  ⚠️ Cela supprime **tous** les comptes, pas seulement l'admin. Depuis l'hôte,
  l'équivalent est `sudo rm <config_dir>/srt_auth.db`.
- ⚠️ Ne pas supprimer `.srt_secret_key` sans raison : il signe les cookies de session,
  le régénérer déconnecte tout le monde.

---

## 9. Exploitation

```bash
# état
docker compose -f docker/docker-compose.yml ps
# logs
docker compose -f docker/docker-compose.yml logs -f srt
# redémarrer / arrêter
docker compose -f docker/docker-compose.yml restart
docker compose -f docker/docker-compose.yml down
# après une nouvelle version du code
docker compose -f docker/docker-compose.yml up -d --build
```

Le conteneur a `restart: unless-stopped` → redémarre automatiquement après reboot
de l'hôte (si le daemon Docker démarre au boot : `sudo systemctl enable docker`).

---

## 10. Dépannage rapide

| Symptôme | Piste |
|---|---|
| `SoapySDRUtil --find` ne voit rien | module `dvb_usb_rtl28xxu` encore chargé (§2), dongle non monté, `/dev/bus/usb` absent du compose |
| Erreur d'accès USB / permission | remplacer `privileged` par un mapping `devices:` + `group_add: [plugdev]`, ou garder `privileged` |
| `MOTOR_TYPE is INDI but no indi_config.yaml` | `indi_config.yaml` absent du config_dir monté |
| Dashboard inaccessible sur :8080 | port déjà pris, `DASHBOARD_PORT`≠8080, firewall hôte |
| Dashboard figé (pas de rafraîchissement) | daemon planté ou ZMQ muet → `/debug-zmq` |
| Sauvegardes perdues au redémarrage | `SAVE_DIRECTORY` ≠ `/data`, ou `/data` non monté (§6) |
| Login réinitialisé à chaque run | config_dir monté en `:ro` ou non persistant (l'auth doit pouvoir écrire) |
| `srt_user.py` : *permission denied* sur `srt_auth.db` | fichier créé `root:root` par le conteneur → passer par la voie 1 (dans le conteneur) ou `sudo`, cf. §8.8 |
| Mot de passe admin perdu | supprimer la base puis `./docker/deploy.sh admin` → nouveau compte `admin`, mot de passe affiché (supprime **tous** les comptes), cf. §8.8 |
| Image très volumineuse | attendu (gnuradio) ; le multi-stage conda-pack a déjà retiré conda/micromamba |

---

## Récapitulatif des points bloquants (✅)

1. Docker + Compose opérationnels (§1)
2. `dvb_usb_rtl28xxu` blacklisté et déchargé (§2)
3. Serveur INDI joignable depuis l'hôte (§3)
4. Image présente sur le poste cible (§4)
5. `config.yaml` valide + `SAVE_DIRECTORY: /data` (§5)
6. `.env` + `docker compose config` cohérent (§6)
7. Démarrage sans erreur dans les logs (§7)
8. RTL-SDR vu, INDI joint, dashboard répond, ZMQ vivant, spectre affiché,
   moteur pilotable, sauvegardes et auth persistantes (§8)
