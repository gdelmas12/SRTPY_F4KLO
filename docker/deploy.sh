#!/usr/bin/env bash
# Déploiement automatisé de srt-py en conteneur Docker.
#
# Déroule la procédure de docker/INSTALL.md en six phases, en validant chaque
# prérequis AVANT d'agir et en donnant, pour chaque échec, le remède associé.
# La procédure manuelle d'INSTALL.md reste la référence de dépannage.
#
#   ./docker/deploy.sh --config-dir ~/Observatoire/config
#   ./docker/deploy.sh preflight            # contrôles hôte uniquement
#   ./docker/deploy.sh --dry-run            # affiche sans exécuter
#
# Par défaut, ne modifie que le projet (docker/.env, création du répertoire de
# données). Les remèdes privilégiés (blacklist du module DVB) ne sont appliqués
# qu'avec --fix ; Docker n'est jamais installé automatiquement.
set -Eeuo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"
trap 'on_error $? $LINENO "$BASH_COMMAND"' ERR

MIN_DISK_GB=10
ALL_PHASES=(preflight config build up admin smoke)

# Charge utile exécutée dans le conteneur pour provisionner le compte initial.
# Idempotente : ne crée rien si la base contient déjà un compte (count_users),
# ce qui rend la phase re-jouable sans risque d'écraser des comptes existants.
# Le mot de passe transite par stdin — jamais par argv ni par l'environnement,
# pour qu'il n'apparaisse pas dans la table des processus du conteneur. S'il est
# vide, il est généré ici (secrets) et renvoyé sur stdout pour affichage unique.
ADMIN_PY='
import os
import secrets
import sys
from pathlib import Path

from srt.dashboard.auth.store import UserStore

login = os.environ["SRT_ADMIN_LOGIN"]
store = UserStore(Path(os.environ.get("CONFIG_DIR", "/config")) / "srt_auth.db")

if store.count_users() > 0:
    print("STATUS=EXISTS")
    raise SystemExit(0)

password = sys.stdin.read().strip()
generated = not password
if generated:
    password = secrets.token_urlsafe(12)

store.add_user(login, password, role="admin")
store.log(login, "user_created", "role=admin (deploy.sh)")
print("STATUS=CREATED")
if generated:
    print("PASSWORD=" + password)
'

CONFIG_DIR_ARG=""
DATA_DIR_ARG=""
DASH_ONLY=0
NO_HARDWARE=0
LOAD_IMAGE=""
NO_BUILD=0
FIX=0
TIMEOUT=240
DRY_RUN=0
ASSUME_YES=0
ADMIN_USER="admin"
ADMIN_PASSWORD=""
NO_ADMIN=0
ADMIN_GENERATED_PASSWORD=""
PHASES=()
SMOKE_RC=0
STEP_NUM=0
STEP_TOTAL=0

usage() {
    cat <<'EOF'
Usage : docker/deploy.sh [OPTIONS] [PHASE…]

Phases (défaut : toutes, exécutées dans cet ordre) :
  preflight   prérequis hôte : Docker, module DVB, dongle, INDI joignable
  config      cohérence de la config, écriture de docker/.env
  build       construction (ou chargement) de l'image
  up          démarrage puis attente de l'état healthy
  admin       création du compte administrateur initial (si aucun compte)
  smoke       validation fonctionnelle (délègue à docker/smoke-test.sh)

Options :
  --config-dir DIR    répertoire d'observatoire (écrit dans docker/.env)
  --data-dir DIR      répertoire des sauvegardes (écrit dans docker/.env)
  --admin-user NOM    identifiant du compte initial (défaut : admin)
  --admin-password PW mot de passe imposé ; à défaut il est généré et affiché
                      une seule fois. Préférer la variable SRT_ADMIN_PASSWORD :
                      un mot de passe en argument est visible dans « ps »
  --no-admin          ne crée aucun compte (provisionnement manuel)
  --dash-only         dashboard seul, sans GNU Radio ni daemon
  --no-hardware       ignore les contrôles RTL-SDR (station sans dongle)
  --load-image FICHIER  docker load d'un .tar/.tar.gz au lieu de builder (site hors ligne)
  --no-build          réutilise l'image déjà présente
  --fix               applique les remèdes privilégiés (sudo) du preflight
  --timeout SEC       attente max de l'état healthy (défaut : 240)
  --dry-run           affiche les commandes sans les exécuter
  -y, --yes           non interactif
  -v, --verbose       affiche la sortie des contrôles réussis
  -h, --help          cette aide

Codes de sortie : 0 OK · 1 contrôles en échec · 2 usage · 3 prérequis · 4 timeout
EOF
}

# --- Analyse des arguments ---------------------------------------------------
parse_args() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --config-dir)  CONFIG_DIR_ARG=${2:?--config-dir attend un chemin}; shift 2 ;;
            --data-dir)    DATA_DIR_ARG=${2:?--data-dir attend un chemin}; shift 2 ;;
            --load-image)  LOAD_IMAGE=${2:?--load-image attend un fichier}; shift 2 ;;
            --timeout)     TIMEOUT=${2:?--timeout attend un nombre de secondes}; shift 2 ;;
            --admin-user)  ADMIN_USER=${2:?--admin-user attend un identifiant}; shift 2 ;;
            --admin-password)
                ADMIN_PASSWORD=${2:?--admin-password attend un mot de passe}; shift 2 ;;
            --no-admin)    NO_ADMIN=1; shift ;;
            --dash-only)   DASH_ONLY=1; shift ;;
            --no-hardware) NO_HARDWARE=1; shift ;;
            --no-build)    NO_BUILD=1; shift ;;
            --fix)         FIX=1; shift ;;
            --dry-run)     DRY_RUN=1; shift ;;
            -y|--yes)      ASSUME_YES=1; shift ;;
            -v|--verbose)  VERBOSE=1; shift ;;
            -h|--help)     usage; exit "$EX_OK" ;;
            preflight|config|build|up|admin|smoke) PHASES+=("$1"); shift ;;
            *) usage >&2; die "$EX_USAGE" "Option ou phase inconnue : $1" ;;
        esac
    done
    [ "${#PHASES[@]}" -eq 0 ] && PHASES=("${ALL_PHASES[@]}")
    STEP_TOTAL=${#PHASES[@]}
    case "$TIMEOUT" in
        ''|*[!0-9]*) die "$EX_USAGE" "--timeout attend un entier (reçu : $TIMEOUT)" ;;
    esac
}

phase_requested() {
    local wanted=$1 phase
    for phase in "${PHASES[@]}"; do
        [ "$phase" = "$wanted" ] && return 0
    done
    return 1
}

step_header() {
    STEP_NUM=$((STEP_NUM + 1))
    log_step "${STEP_NUM}/${STEP_TOTAL} · $*"
}

# --- Résolution des chemins (préalable à toute phase) -----------------------
# CONFIG_DIR : --config-dir, sinon docker/.env. Sa présence conditionne tout le
# reste (le preflight lit MOTOR_PORT et DASHBOARD_PORT dans config.yaml).
resolve_paths() {
    local candidate=$CONFIG_DIR_ARG
    if [ -z "$candidate" ]; then
        candidate=$(env_file_get SRT_CONFIG_DIR || true)
    fi
    if [ -z "$candidate" ]; then
        log_fail "Répertoire de config inconnu"
        log_remedy "passer --config-dir /chemin/vers/observatoire, ou renseigner SRT_CONFIG_DIR dans docker/.env (modèle : docker/.env.example)"
        exit "$EX_USAGE"
    fi
    CONFIG_DIR=$(abspath "$candidate")
    CONFIG_FILE="$CONFIG_DIR/config.yaml"

    candidate=$DATA_DIR_ARG
    if [ -z "$candidate" ]; then
        candidate=$(env_file_get SRT_DATA_DIR || true)
    fi
    [ -z "$candidate" ] && candidate="$HOME/srt-data"
    DATA_DIR=$(abspath "$candidate")

    require "config.yaml lisible : $CONFIG_FILE" \
        "vérifier --config-dir ; le répertoire doit contenir config.yaml, schema.yaml, sky_coords.csv" \
        test -r "$CONFIG_FILE"

    MOTOR_TYPE=$(yaml_get MOTOR_TYPE "$CONFIG_FILE" || echo NONE)
    DASHBOARD_PORT=$(yaml_get DASHBOARD_PORT "$CONFIG_FILE" || echo 8080)
    log_info "config : $CONFIG_DIR"
    log_info "données : $DATA_DIR"
    log_info "moteur : ${MOTOR_TYPE:-NONE} · dashboard : port ${DASHBOARD_PORT}"
}

# --- Prédicats de contrôle --------------------------------------------------
# Première adresse IP de l'hôte, pour afficher une URL cliquable en fin de course.
host_addr() {
    local addr
    addr=$(hostname -I 2>/dev/null | awk '{print $1}') || addr=""
    if [ -n "$addr" ]; then printf '%s\n' "$addr"; else printf 'localhost\n'; fi
}

docker_perms_ok() {
    [ "$(id -u)" -eq 0 ] && return 0
    id -nG | tr ' ' '\n' | grep -qx docker
}

disk_space_ok() {
    local root avail
    root=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null) || root=/var/lib/docker
    [ -d "$root" ] || root=/var/lib
    avail=$(df -BG --output=avail "$root" 2>/dev/null | tail -n1 | tr -dc '0-9') || avail=""
    # Indéterminable (df exotique) : ne pas bloquer sur un contrôle indicatif.
    [ -z "$avail" ] && return 0
    [ "$avail" -ge "$MIN_DISK_GB" ] && return 0
    echo "seulement ${avail} Go disponibles sur ${root} (${MIN_DISK_GB} Go recommandés)"
    return 1
}

dashboard_port_ok() {
    port_is_free "$DASHBOARD_PORT" && return 0
    # Notre propre conteneur déjà démarré : l'occupation est normale.
    [ "$(container_state)" = "running" ] && return 0
    echo "le port ${DASHBOARD_PORT} est déjà occupé par un autre processus"
    return 1
}

rtl_dongle_present() {
    command -v lsusb >/dev/null 2>&1 || {
        echo "lsusb absent (paquet usbutils) : contrôle non concluant"
        return 1
    }
    lsusb | grep -iqE "realtek|rtl2838|rtl2832"
}

dvb_module_unloaded() {
    lsmod 2>/dev/null | grep -q "^dvb_usb_rtl28xxu" || return 0
    echo "le module dvb_usb_rtl28xxu est chargé : il capte le dongle et empêche SoapySDR d'y accéder"
    return 1
}

fix_dvb_module() {
    log_info "application du remède privilégié (sudo) : blacklist puis déchargement"
    # Ajout idempotent : ne réécrit pas un fichier de blacklist existant.
    run sudo sh -c "grep -qs '^blacklist dvb_usb_rtl28xxu' /etc/modprobe.d/blacklist-rtl.conf \
        || echo 'blacklist dvb_usb_rtl28xxu' >> /etc/modprobe.d/blacklist-rtl.conf"
    run sudo modprobe -r dvb_usb_rtl28xxu
}

indi_reachable() {
    local hp host port
    hp=$(yaml_get MOTOR_PORT "$CONFIG_FILE") || {
        echo "MOTOR_PORT absent de config.yaml"
        return 1
    }
    read -r host port <<<"$(split_host_port "$hp")"
    tcp_probe "$host" "$port" 5 && return 0
    echo "connexion TCP impossible vers ${host}:${port}"
    return 1
}

save_dir_ok() {
    local value
    value=$(yaml_get SAVE_DIRECTORY "$CONFIG_FILE" || echo "")
    [ "$value" = "/data" ] && return 0
    echo "SAVE_DIRECTORY vaut « ${value} » au lieu de /data : les acquisitions resteraient dans le conteneur"
    return 1
}

dashboard_host_ok() {
    local value
    value=$(yaml_get DASHBOARD_HOST "$CONFIG_FILE" || echo "")
    [ "$value" = "0.0.0.0" ] && return 0
    echo "DASHBOARD_HOST vaut « ${value} » : le dashboard ne sera pas joignable depuis le réseau"
    return 1
}

# --- Phase 1 : preflight (INSTALL.md §0–3) ----------------------------------
phase_preflight() {
    CURRENT_PHASE=preflight
    step_header "preflight — prérequis hôte (INSTALL.md §0–3)"

    require "Docker joignable" \
        "démarrer le service (sudo systemctl start docker) ; si Docker est absent : curl -fsSL https://get.docker.com | sudo sh" \
        docker version --format '{{.Server.Version}}'

    require "Plugin Docker Compose v2" \
        "installer le paquet docker-compose-plugin" \
        docker compose version

    check "Droits d'accès à Docker" \
        "sudo usermod -aG docker \$USER puis se déconnecter/reconnecter" \
        docker_perms_ok

    check_warn "Espace disque suffisant (≥ ${MIN_DISK_GB} Go)" \
        "libérer de l'espace : docker system prune -af (image ≈ 3,2 Go, davantage pendant le build)" \
        disk_space_ok

    check "Port ${DASHBOARD_PORT} disponible" \
        "arrêter le processus qui l'occupe, ou changer DASHBOARD_PORT dans config.yaml" \
        dashboard_port_ok

    if [ "$NO_HARDWARE" = 1 ] || [ "$DASH_ONLY" = 1 ]; then
        check_skip "Contrôles RTL-SDR" "$([ "$DASH_ONLY" = 1 ] && echo --dash-only || echo --no-hardware)"
    else
        check_warn "Dongle RTL-SDR détecté par l'hôte" \
            "brancher le dongle et vérifier : lsusb | grep -i rtl" \
            rtl_dongle_present

        # Sortie muette ici : le diagnostic détaillé est produit par check/--fix.
        if dvb_module_unloaded >/dev/null 2>&1; then
            log_ok "Module dvb_usb_rtl28xxu non chargé"
            CHECK_OK=$((CHECK_OK + 1))
        elif [ "$FIX" = 1 ]; then
            fix_dvb_module
            check "Module dvb_usb_rtl28xxu déchargé après --fix" \
                "redémarrer l'hôte pour que la blacklist prenne effet" \
                dvb_module_unloaded
        else
            check "Module dvb_usb_rtl28xxu non chargé" \
                "relancer avec --fix, ou appliquer INSTALL.md §2 à la main" \
                dvb_module_unloaded
        fi
    fi

    if [ "$MOTOR_TYPE" = "INDI" ]; then
        check "Serveur INDI joignable depuis l'hôte" \
            "vérifier MOTOR_PORT dans config.yaml, que l'indiserver tourne, et le pare-feu sur le port 7624 (INSTALL.md §3)" \
            indi_reachable
    else
        check_skip "Contrôle du serveur INDI" "MOTOR_TYPE=${MOTOR_TYPE}"
    fi

    abort_if_failed "preflight"
}

# --- Phase 2 : config (INSTALL.md §5–6) -------------------------------------
phase_config() {
    CURRENT_PHASE=config
    step_header "config — cohérence de la configuration (INSTALL.md §5–6)"

    local file
    for file in schema.yaml sky_coords.csv; do
        require "${file} présent" \
            "copier le fichier depuis config/ du dépôt vers ${CONFIG_DIR}" \
            test -r "$CONFIG_DIR/$file"
    done

    # Les deux fichiers INDI sont résolus depuis le config_dir (et non depuis le
    # paquet installé) : cohérent avec srt/config_loader.py:load_indi_config().
    if [ "$MOTOR_TYPE" = "INDI" ]; then
        for file in indi_config.yaml indi_schema.yaml; do
            require "${file} présent (MOTOR_TYPE: INDI)" \
                "copier ${file} depuis config/ du dépôt vers ${CONFIG_DIR}" \
                test -r "$CONFIG_DIR/$file"
        done
    fi

    check "Répertoire de config inscriptible" \
        "l'auth y crée .srt_secret_key et srt_auth.db : chmod u+w ${CONFIG_DIR} (ne pas monter en lecture seule)" \
        test -w "$CONFIG_DIR"

    check "SAVE_DIRECTORY pointe sur /data" \
        "mettre « SAVE_DIRECTORY: /data » dans config.yaml, sinon les sauvegardes sont perdues à l'arrêt" \
        save_dir_ok

    check_warn "DASHBOARD_HOST à l'écoute sur 0.0.0.0" \
        "mettre « DASHBOARD_HOST: 0.0.0.0 » pour joindre le dashboard depuis le réseau" \
        dashboard_host_ok

    if [ ! -d "$DATA_DIR" ]; then
        log_info "création du répertoire de données : $DATA_DIR"
        run mkdir -p "$DATA_DIR"
    fi
    if [ "$DRY_RUN" = 1 ] && [ ! -d "$DATA_DIR" ]; then
        check_skip "Répertoire de données inscriptible" "--dry-run"
    else
        check "Répertoire de données inscriptible" \
            "chmod u+w ${DATA_DIR}" \
            test -w "$DATA_DIR"
    fi

    # docker/.env n'est écrit qu'une fois la config jugée saine : un échec ne doit
    # pas laisser le déploiement pointé sur un répertoire invalide.
    abort_if_failed "config"

    write_env_file

    require "Compose résout la configuration" \
        "vérifier docker/.env et docker/docker-compose.yml (docker compose config)" \
        compose config -q
}

# Écrit docker/.env en préservant les clés qu'on ne gère pas.
write_env_file() {
    if [ "$DRY_RUN" = 1 ]; then
        log_info "[dry-run] mise à jour de $ENV_FILE (SRT_CONFIG_DIR, SRT_DATA_DIR)"
        return 0
    fi
    local tmp
    tmp=$(mktemp)
    if [ -f "$ENV_FILE" ]; then
        grep -vE '^(SRT_CONFIG_DIR|SRT_DATA_DIR)=' "$ENV_FILE" > "$tmp" || true
    fi
    printf 'SRT_CONFIG_DIR=%s\nSRT_DATA_DIR=%s\n' "$CONFIG_DIR" "$DATA_DIR" >> "$tmp"
    mv "$tmp" "$ENV_FILE"
    log_ok "docker/.env à jour"
    CHECK_OK=$((CHECK_OK + 1))
}

# --- Phase 3 : build (INSTALL.md §4) ----------------------------------------
phase_build() {
    CURRENT_PHASE=build
    step_header "build — image srt-py"

    if [ -n "$LOAD_IMAGE" ]; then
        require "Archive d'image lisible : $LOAD_IMAGE" \
            "vérifier le chemin passé à --load-image" \
            test -r "$LOAD_IMAGE"
        log_info "chargement de l'image (docker load)…"
        case "$LOAD_IMAGE" in
            *.gz|*.tgz) run bash -c "gunzip -c \"\$1\" | docker load" _ "$LOAD_IMAGE" ;;
            *)          run docker load -i "$LOAD_IMAGE" ;;
        esac
    elif [ "$NO_BUILD" = 1 ]; then
        check_skip "Construction de l'image" "--no-build"
    else
        build_image
    fi

    if [ "$DRY_RUN" = 1 ]; then
        check_skip "Image srt-py:latest disponible" "--dry-run"
    else
        require "Image srt-py:latest disponible" \
            "relancer sans --no-build, ou charger une archive avec --load-image" \
            docker image inspect srt-py:latest
    fi
}

build_image() {
    if [ "$DRY_RUN" = 1 ]; then
        log_info "[dry-run] compose build"
        return 0
    fi
    local logfile rc
    logfile=$(mktemp -t srt-build-XXXXXX.log)
    log_info "docker compose build (cela peut prendre plusieurs minutes)…"
    # Suivi en direct + conservation intégrale du log. 'set +e' neutralise le
    # trap ERR le temps du pipeline ; PIPESTATUS est lu immédiatement après,
    # sinon la commande suivante l'écrase.
    set +e
    compose build 2>&1 | tee "$logfile"
    rc=${PIPESTATUS[0]}
    set -e
    if [ "$rc" -eq 0 ]; then
        log_ok "Build terminé"
        CHECK_OK=$((CHECK_OK + 1))
        rm -f "$logfile"
        return 0
    fi
    log_fail "Échec du build (code ${rc})"
    log_output "$(tail -n 40 "$logfile")" 40
    build_hints "$logfile"
    exit "$EX_FAIL"
}

# Pistes ciblées sur les points fragiles documentés dans CLAUDE.md : c'est là que
# se perd le temps de débogage lors d'un build cassé.
build_hints() {
    local log=$1
    log_info "pistes de diagnostic :"
    if grep -qiE "requires-python|indiclient" "$log"; then
        log_remedy "indiclient : le pin @60066c3 est couplé à python=3.10 dans docker/environment.yml — ne pas bumper l'un sans revérifier l'autre"
    fi
    if grep -qiE "update_default_config|_astropy_init" "$log"; then
        log_remedy "patch _astropy_init.py : astropy >= 6 a supprimé update_default_config — corriger le patch du Dockerfile, ne pas rétrograder astropy"
    fi
    if grep -qiE "conda-unpack|conda-pack|GLIBC" "$log"; then
        log_remedy "conda-pack : l'étape runtime doit rester sur ubuntu:22.04 (même glibc que la base micromamba jammy)"
    fi
    if grep -qiE "no space left|disk full" "$log"; then
        log_remedy "espace disque saturé : docker system prune -af"
    fi
    if grep -qiE "temporary failure|could not resolve|network is unreachable" "$log"; then
        log_remedy "accès réseau requis pendant le build (conda-forge, GitHub) ; sinon builder ailleurs et transférer avec --load-image"
    fi
    log_remedy "log complet conservé : $log"
}

# --- Phase 4 : up (INSTALL.md §7) -------------------------------------------
phase_up() {
    CURRENT_PHASE=up
    step_header "up — démarrage du conteneur"

    [ "$DASH_ONLY" = 1 ] && export SRT_DASH_ONLY=1

    run compose up -d
    if [ "$DRY_RUN" = 1 ]; then
        check_skip "Attente de l'état healthy" "--dry-run"
        return 0
    fi
    wait_healthy
}

wait_healthy() {
    local deadline=$((SECONDS + TIMEOUT)) state health
    log_info "attente de l'état healthy (délai max ${TIMEOUT} s)…"
    while [ "$SECONDS" -lt "$deadline" ]; do
        state=$(container_state)
        health=$(container_health)
        case "$state" in
            running)
                case "$health" in
                    healthy)
                        log_ok "Conteneur démarré et healthy"
                        CHECK_OK=$((CHECK_OK + 1))
                        return 0
                        ;;
                    none)
                        log_warn "Image sans healthcheck : reconstruire l'image pour l'activer"
                        CHECK_WARN=$((CHECK_WARN + 1))
                        return 0
                        ;;
                    unhealthy)
                        up_failed "le healthcheck signale l'application en panne"
                        ;;
                esac
                ;;
            restarting) up_failed "le conteneur redémarre en boucle (crash-loop)" ;;
            exited|dead) up_failed "le conteneur s'est arrêté" ;;
            absent) up_failed "conteneur introuvable après 'compose up -d'" ;;
        esac
        sleep 3
    done
    up_failed "délai de ${TIMEOUT} s dépassé sans atteindre l'état healthy" "$EX_TIMEOUT"
}

up_failed() {
    local reason=$1 code=${2:-$EX_FAIL}
    log_fail "Démarrage KO : ${reason}"
    printf '\n      %sDernières lignes de log :%s\n' "$C_DIM" "$C_RESET"
    compose logs --tail 60 "$SERVICE" 2>&1 | sed 's/^/      /' || true
    printf '\n'
    log_remedy "config absente ou incomplète dans le volume monté → ./docker/deploy.sh config"
    log_remedy "MOTOR_TYPE: INDI sans indi_config.yaml / indi_schema.yaml → INSTALL.md §5"
    log_remedy "port ${DASHBOARD_PORT} déjà pris, ou serveur INDI injoignable → INSTALL.md §10"
    log_remedy "suivre les logs : docker compose -f docker/docker-compose.yml logs -f"
    exit "$code"
}

# --- Phase 5 : admin — compte administrateur initial ------------------------
# Sans compte, le dashboard est inutilisable dès que l'auth est active : cette
# phase évite l'étape manuelle scripts/srt_user.py après chaque installation.
# Le mot de passe n'est PAS une valeur fixe connue d'avance : le dashboard pilote
# une antenne et écoute sur 0.0.0.0 (network_mode: host).
phase_admin() {
    CURRENT_PHASE=admin
    step_header "admin — compte administrateur initial"

    local auth
    auth=$(yaml_get DASHBOARD_AUTH "$CONFIG_FILE" 2>/dev/null || echo "")
    case "$auth" in
        No|no|NO|false|False|off)
            check_skip "Compte administrateur initial" "DASHBOARD_AUTH désactivé"
            return 0
            ;;
    esac
    if [ "$NO_ADMIN" = 1 ]; then
        check_skip "Compte administrateur initial" "--no-admin"
        return 0
    fi
    if [ "$DRY_RUN" = 1 ]; then
        check_skip "Compte administrateur initial" "--dry-run"
        return 0
    fi

    local password out rc=0 generated
    password=${SRT_ADMIN_PASSWORD:-$ADMIN_PASSWORD}

    set +e
    out=$(printf '%s' "$password" | compose exec -T \
        -e "SRT_ADMIN_LOGIN=${ADMIN_USER}" "$SERVICE" \
        /venv/bin/python -c "$ADMIN_PY" 2>&1)
    rc=$?
    set -e

    if [ "$rc" -ne 0 ]; then
        log_fail "Création du compte administrateur"
        log_output "$out"
        log_remedy "relancer ./docker/deploy.sh admin une fois le conteneur démarré"
        log_remedy "ou, depuis l'hôte avec l'env conda : python scripts/srt_user.py --config_dir ${CONFIG_DIR} add ${ADMIN_USER} --role admin"
        CHECK_FAIL=$((CHECK_FAIL + 1))
        CHECK_FAILED_LABELS+=("Compte administrateur initial")
        return 0
    fi

    case "$out" in
        *STATUS=EXISTS*)
            log_ok "Compte(s) déjà présent(s) — création ignorée"
            CHECK_OK=$((CHECK_OK + 1))
            ;;
        *STATUS=CREATED*)
            log_ok "Compte administrateur « ${ADMIN_USER} » créé (rôle admin)"
            CHECK_OK=$((CHECK_OK + 1))
            generated=$(printf '%s\n' "$out" | sed -n 's/^PASSWORD=//p')
            [ -n "$generated" ] && ADMIN_GENERATED_PASSWORD=$generated
            ;;
        *)
            log_warn "Réponse inattendue lors de la création du compte"
            log_output "$out"
            CHECK_WARN=$((CHECK_WARN + 1))
            ;;
    esac
}

# Affiché en toute fin de course pour ne pas être noyé dans la sortie des tests.
print_admin_credentials() {
    [ -z "$ADMIN_GENERATED_PASSWORD" ] && return 0
    printf '\n%s┌─ Compte administrateur initial ────────────────────────────%s\n' "$C_YELLOW" "$C_RESET"
    printf '%s│%s  identifiant  : %s%s%s\n' "$C_YELLOW" "$C_RESET" "$C_BOLD" "$ADMIN_USER" "$C_RESET"
    printf '%s│%s  mot de passe : %s%s%s\n' "$C_YELLOW" "$C_RESET" "$C_BOLD" "$ADMIN_GENERATED_PASSWORD" "$C_RESET"
    printf '%s│%s\n' "$C_YELLOW" "$C_RESET"
    printf '%s│%s  Généré aléatoirement, affiché UNE SEULE FOIS : le noter\n' "$C_YELLOW" "$C_RESET"
    printf '%s│%s  maintenant, puis le changer depuis le dashboard.\n' "$C_YELLOW" "$C_RESET"
    printf '%s└────────────────────────────────────────────────────────────%s\n' "$C_YELLOW" "$C_RESET"
}

# --- Phase 6 : smoke (INSTALL.md §8) ----------------------------------------
phase_smoke() {
    CURRENT_PHASE=smoke
    step_header "smoke — validation fonctionnelle (INSTALL.md §8)"

    local args=(--config-dir "$CONFIG_DIR" --data-dir "$DATA_DIR")
    [ "$DASH_ONLY" = 1 ] && args+=(--dash-only)
    [ "$NO_HARDWARE" = 1 ] && args+=(--no-hardware)
    [ "$DRY_RUN" = 1 ] && args+=(--dry-run)
    [ -n "${VERBOSE:-}" ] && args+=(--verbose)

    # Sous-processus : on veut le bilan complet des tests, donc on récupère son
    # code de sortie sans laisser 'set -e' interrompre le déploiement ici.
    if "$SCRIPT_DIR/smoke-test.sh" "${args[@]}"; then
        SMOKE_RC=0
    else
        SMOKE_RC=$?
    fi
}

# Interrompt le déploiement si la phase courante a laissé des échecs derrière elle
# (inutile de builder ou démarrer sur des prérequis cassés).
abort_if_failed() {
    [ "$CHECK_FAIL" -eq 0 ] && return 0
    printf '\n'
    log_fail "Phase « $1 » : ${CHECK_FAIL} contrôle(s) en échec — déploiement interrompu"
    local label
    for label in "${CHECK_FAILED_LABELS[@]}"; do
        printf '    • %s\n' "$label"
    done
    exit "$EX_FAIL"
}

# --- Enchaînement -----------------------------------------------------------
main() {
    parse_args "$@"

    printf '%ssrt-py — déploiement Docker%s' "$C_BOLD" "$C_RESET"
    [ "$DRY_RUN" = 1 ] && printf ' %s(dry-run)%s' "$C_YELLOW" "$C_RESET"
    printf '\n'

    resolve_paths

    local phase
    for phase in "${ALL_PHASES[@]}"; do
        phase_requested "$phase" && "phase_${phase}"
    done

    CURRENT_PHASE=bilan
    if phase_requested smoke; then
        # Le bilan détaillé a déjà été affiché par smoke-test.sh.
        if [ "$SMOKE_RC" -eq 0 ]; then
            printf '\n%s✔ Déploiement terminé et validé.%s\n' "$C_GREEN" "$C_RESET"
            printf '  Dashboard : http://%s:%s\n' "$(host_addr)" "$DASHBOARD_PORT"
        else
            printf '\n%s✘ Déploiement terminé mais la validation a échoué.%s\n' "$C_RED" "$C_RESET"
        fi
        print_admin_credentials
        exit "$SMOKE_RC"
    fi

    local rc=0
    summary || rc=$?
    print_admin_credentials
    # 'if' explicite plutôt que '[ … ] && exit' : en dernière commande, une liste
    # && qui échoue ferait retourner 1 à main alors que tout s'est bien passé.
    if [ "$rc" -ne 0 ]; then
        exit "$rc"
    fi
    printf '\n%s✔ Phases demandées terminées.%s\n' "$C_GREEN" "$C_RESET"
}

# Un code non nul de main est un résultat (contrôles en échec), pas une erreur
# inattendue : sans ce garde-fou le trap ERR masquerait le bilan.
DEPLOY_EXIT=0
main "$@" || DEPLOY_EXIT=$?
exit "$DEPLOY_EXIT"
