#!/usr/bin/env bash
# Validation fonctionnelle d'un déploiement srt-py en conteneur.
#
# Automatise la checklist de docker/INSTALL.md §8. Conçu pour être relancé seul,
# à tout moment (après un reboot, une mise à jour, un incident) :
#   ./docker/smoke-test.sh
#   ./docker/smoke-test.sh --dash-only        # sans SDR ni moteur
#
# Contrairement à deploy.sh, ce script n'interrompt pas au premier échec : tous
# les tests sont exécutés puis un bilan est publié (code de sortie 1 si échec).
set -Eeuo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=common.sh
source "$SCRIPT_DIR/common.sh"
trap 'on_error $? $LINENO "$BASH_COMMAND"' ERR
CURRENT_PHASE=smoke

CONFIG_DIR_ARG=""
DATA_DIR_ARG=""
DASH_ONLY=0
NO_HARDWARE=0
DRY_RUN=0

usage() {
    cat <<'EOF'
Usage : docker/smoke-test.sh [OPTIONS]

Valide un déploiement srt-py déjà démarré (docker/INSTALL.md §8).

Options :
  --config-dir DIR   répertoire d'observatoire (défaut : SRT_CONFIG_DIR de docker/.env)
  --data-dir DIR     répertoire des sauvegardes (défaut : SRT_DATA_DIR de docker/.env)
  --dash-only        déploiement dashboard seul : ignore SDR, daemon et moteur
  --no-hardware      ignore les contrôles RTL-SDR
  --dry-run          n'exécute rien, liste les tests
  -v, --verbose      affiche la sortie des tests réussis
  -h, --help         cette aide

Codes de sortie : 0 tout est passé · 1 au moins un test en échec · 3 prérequis manquant
EOF
}

parse_args() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --config-dir)  CONFIG_DIR_ARG=${2:?--config-dir attend un chemin}; shift 2 ;;
            --data-dir)    DATA_DIR_ARG=${2:?--data-dir attend un chemin}; shift 2 ;;
            --dash-only)   DASH_ONLY=1; shift ;;
            --no-hardware) NO_HARDWARE=1; shift ;;
            --dry-run)     DRY_RUN=1; shift ;;
            -v|--verbose)  VERBOSE=1; shift ;;
            -h|--help)     usage; exit "$EX_OK" ;;
            *) usage >&2; die "$EX_USAGE" "Option inconnue : $1" ;;
        esac
    done
}

resolve_paths() {
    local candidate=$CONFIG_DIR_ARG
    [ -z "$candidate" ] && candidate=$(env_file_get SRT_CONFIG_DIR || true)
    if [ -z "$candidate" ]; then
        log_fail "Répertoire de config inconnu"
        log_remedy "passer --config-dir, ou renseigner SRT_CONFIG_DIR dans docker/.env"
        exit "$EX_USAGE"
    fi
    CONFIG_DIR=$(abspath "$candidate")
    CONFIG_FILE="$CONFIG_DIR/config.yaml"

    candidate=$DATA_DIR_ARG
    [ -z "$candidate" ] && candidate=$(env_file_get SRT_DATA_DIR || true)
    [ -z "$candidate" ] && candidate="$HOME/srt-data"
    DATA_DIR=$(abspath "$candidate")

    MOTOR_TYPE=$(yaml_get MOTOR_TYPE "$CONFIG_FILE" 2>/dev/null || echo NONE)
    DASHBOARD_PORT=$(yaml_get DASHBOARD_PORT "$CONFIG_FILE" 2>/dev/null || echo 8080)
}

# --- Tests ------------------------------------------------------------------
t_container_running() {
    local state
    state=$(container_state)
    [ "$state" = running ] && return 0
    echo "état du conteneur : ${state}"
    return 1
}

t_container_healthy() {
    local health
    health=$(container_health)
    case "$health" in
        healthy) return 0 ;;
        none)
            echo "l'image ne déclare pas de healthcheck : la reconstruire pour l'activer"
            return 1
            ;;
        *)
            echo "état de santé : ${health}"
            return 1
            ;;
    esac
}

# Validation yamale exécutée DANS le conteneur, via les fonctions du projet
# (srt/config_loader.py) : pas de dépendance Python sur l'hôte, et on teste la
# config telle que l'application la voit réellement à travers le volume monté.
t_config_valid() {
    in_container_py <<'PY'
import os
import sys

from srt.config_loader import load_indi_config, load_yaml, validate_yaml_schema

config_dir = os.environ.get("CONFIG_DIR", "/config")
config_path = os.path.join(config_dir, os.environ.get("CONFIG_NAME", "config.yaml"))

validate_yaml_schema(config_path, os.path.join(config_dir, "schema.yaml"))
config = load_yaml(config_path)

if config.get("MOTOR_TYPE") == "INDI":
    if load_indi_config(config_dir) is None:
        print("MOTOR_TYPE vaut INDI mais indi_config.yaml est absent", file=sys.stderr)
        raise SystemExit(1)

print("config.yaml et indi_config.yaml valides")
PY
}

t_dashboard_http() {
    local code
    if command -v curl >/dev/null 2>&1; then
        code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 8 \
            "http://127.0.0.1:${DASHBOARD_PORT}/" 2>&1) || {
            echo "curl en échec : ${code}"
            return 1
        }
        # Avec l'auth active, / peut répondre 302 (login) ou 401 : le serveur
        # répond, donc le dashboard est debout.
        case "$code" in
            2??|3??|401|403) echo "HTTP ${code}"; return 0 ;;
            *) echo "code HTTP inattendu : ${code}"; return 1 ;;
        esac
    fi
    tcp_probe 127.0.0.1 "$DASHBOARD_PORT" 5 && return 0
    echo "port ${DASHBOARD_PORT} muet (curl absent, contrôle TCP)"
    return 1
}

# Le daemon publie son statut complet sur 5555 toutes les 200 ms : recevoir un
# message prouve que le daemon tourne et que le lien ZMQ vers le dashboard vit.
t_daemon_alive() {
    in_container_py <<'PY'
import sys

import zmq

context = zmq.Context()
socket = context.socket(zmq.SUB)
socket.connect("tcp://127.0.0.1:5555")
socket.setsockopt_string(zmq.SUBSCRIBE, "")

if not socket.poll(12000):
    print("aucun statut publié sur le port 5555 en 12 s", file=sys.stderr)
    raise SystemExit(1)

status = socket.recv_json()
print("statut reçu ({} champs)".format(len(status)))
PY
}

t_indi_reachable() {
    in_container_py <<'PY'
import os
import socket
import sys

from srt.config_loader import load_yaml

config = load_yaml(
    os.path.join(
        os.environ.get("CONFIG_DIR", "/config"),
        os.environ.get("CONFIG_NAME", "config.yaml"),
    )
)
address = str(config.get("MOTOR_PORT", ""))
host, _, port = address.rpartition(":")
if not host:
    host, port = address, "7624"

try:
    connection = socket.create_connection((host, int(port)), 5)
except OSError as exc:
    print("connexion impossible vers {}:{} — {}".format(host, port, exc), file=sys.stderr)
    raise SystemExit(1)
connection.close()
print("INDI joignable sur {}:{}".format(host, port))
PY
}

# Vérifie la chaîne complète moteur : le daemon interroge réellement l'INDI
# (last_poll_ok) et la position retournée tient dans les limites configurées.
t_motor_position() {
    in_container_py <<'PY'
import sys

import zmq

context = zmq.Context()
socket = context.socket(zmq.SUB)
socket.connect("tcp://127.0.0.1:5555")
socket.setsockopt_string(zmq.SUBSCRIBE, "")

if not socket.poll(12000):
    print("aucun statut publié sur le port 5555", file=sys.stderr)
    raise SystemExit(1)

status = socket.recv_json()
azel = status.get("motor_azel")
if not azel:
    print("motor_azel absent du statut", file=sys.stderr)
    raise SystemExit(1)

azimuth, elevation = azel[0], azel[1]
indi = status.get("indi_status") or {}
if indi and not indi.get("last_poll_ok", True):
    print("dernière lecture INDI en échec : {}".format(indi.get("last_error")), file=sys.stderr)
    raise SystemExit(1)

for label, value, limits in (
    ("azimut", azimuth, status.get("az_limits")),
    ("élévation", elevation, status.get("el_limits")),
):
    if limits and not (limits[0] <= value <= limits[1]):
        print(
            "{} {:.2f}° hors des limites {}".format(label, value, tuple(limits)),
            file=sys.stderr,
        )
        raise SystemExit(1)

print(
    "Az={:.2f}° El={:.2f}° · coord_state={} · is_pointing={}".format(
        azimuth, elevation, indi.get("coord_state"), status.get("is_pointing")
    )
)
PY
}

t_rtlsdr_visible() {
    local out
    # 'source /venv/bin/activate' est requis : SoapySDRUtil localise ses modules
    # par les variables d'environnement de l'env conda.
    out=$(in_container_sh 'source /venv/bin/activate && SoapySDRUtil --find 2>&1') || {
        printf '%s\n' "$out"
        return 1
    }
    # La sortie réelle est « driver = rtlsdr » (espaces autour du =), pas
    # « driver=rtlsdr » comme l'écrit INSTALL.md en prose.
    if printf '%s\n' "$out" | grep -qE "driver[[:space:]]*=[[:space:]]*rtlsdr"; then
        # Device énuméré mais non réservable : c'est l'état NORMAL quand
        # RADIO_AUTOSTART est actif, le flowgraph GNU Radio le détient déjà.
        if printf '%s\n' "$out" | grep -q "usb_claim_interface error"; then
            echo "dongle détecté, déjà réservé par le flowgraph GNU Radio (attendu si RADIO_AUTOSTART: Yes)"
        fi
        return 0
    fi
    echo "aucun device rtlsdr énuméré par SoapySDRUtil :"
    printf '%s\n' "$out"
    return 1
}

# Écrit un témoin depuis le conteneur et le relit côté hôte : valide à la fois
# l'accès en écriture à /data et le montage du volume (sauvegardes persistantes).
t_data_persistence() {
    local token="srt-smoke-$$-$RANDOM"
    if ! in_container_sh "printf ok > /data/${token}" >/dev/null 2>&1; then
        echo "écriture impossible dans /data à l'intérieur du conteneur"
        return 1
    fi
    if [ ! -f "$DATA_DIR/$token" ]; then
        in_container_sh "rm -f /data/${token}" >/dev/null 2>&1 || true
        echo "le fichier écrit dans /data n'apparaît pas dans ${DATA_DIR} : volume non monté"
        return 1
    fi
    # Suppression depuis le conteneur : le fichier appartient à root.
    in_container_sh "rm -f /data/${token}" >/dev/null 2>&1 || true
    return 0
}

t_auth_artifacts() {
    local auth missing=""
    auth=$(yaml_get DASHBOARD_AUTH "$CONFIG_FILE" 2>/dev/null || echo "")
    case "$auth" in
        No|no|NO|false|False|off) echo "DASHBOARD_AUTH désactivé : rien à persister"; return 0 ;;
    esac
    [ -f "$CONFIG_DIR/.srt_secret_key" ] || missing="${missing} .srt_secret_key"
    [ -f "$CONFIG_DIR/srt_auth.db" ] || missing="${missing} srt_auth.db"
    [ -z "$missing" ] && return 0
    echo "absent(s) du config_dir :${missing}"
    echo "créés au premier démarrage du dashboard ; créer un admin avec scripts/srt_user.py"
    return 1
}

# Un dashboard avec auth active mais sans compte admin est inutilisable : on
# vérifie que le provisionnement initial (deploy.sh, phase admin) a bien eu lieu.
t_admin_account() {
    in_container_py <<'PY'
import os
import sys
from pathlib import Path

from srt.dashboard.auth.store import UserStore

store = UserStore(Path(os.environ.get("CONFIG_DIR", "/config")) / "srt_auth.db")
users = store.list_users()
admins = [user for user in users if user["role"] == "admin" and user["active"]]

if not admins:
    print(
        "aucun compte admin actif ({} compte(s) au total)".format(len(users)),
        file=sys.stderr,
    )
    raise SystemExit(1)

print(
    "{} compte(s), dont {} admin(s) actif(s) : {}".format(
        len(users), len(admins), ", ".join(user["login"] for user in admins)
    )
)
PY
}

# --- Enchaînement -----------------------------------------------------------
main() {
    parse_args "$@"
    resolve_paths

    printf '%ssrt-py — validation fonctionnelle%s\n' "$C_BOLD" "$C_RESET"
    log_info "config : $CONFIG_DIR"
    log_info "données : $DATA_DIR"

    if [ "$DRY_RUN" = 1 ]; then
        log_step "Tests qui seraient exécutés"
        local name
        for name in "conteneur running" "conteneur healthy" "config valide (yamale)" \
                    "dashboard HTTP" "daemon vivant (ZMQ 5555)" "INDI joignable" \
                    "position moteur dans les limites" "RTL-SDR visible" \
                    "/data inscriptible et persistant" "artefacts d'auth" \
                    "compte administrateur actif"; do
            check_skip "$name" "--dry-run"
        done
        summary || exit "$EX_FAIL"
        return 0
    fi

    log_step "Conteneur"
    check "Conteneur en cours d'exécution" \
        "./docker/deploy.sh up — puis consulter docker compose logs" \
        t_container_running

    # Sans conteneur vivant, tous les tests suivants échoueraient en cascade
    # sans rien apprendre de plus.
    if [ "$CHECK_FAIL" -gt 0 ]; then
        printf '\n'
        log_fail "Conteneur non démarré : validation interrompue"
        log_remedy "./docker/deploy.sh up"
        exit "$EX_FAIL"
    fi

    check_warn "Healthcheck au vert" \
        "reconstruire l'image (./docker/deploy.sh build) pour embarquer la sonde de santé" \
        t_container_healthy

    log_step "Configuration"
    check "Config valide dans le conteneur (yamale)" \
        "corriger config.yaml / indi_config.yaml dans ${CONFIG_DIR} (INSTALL.md §5)" \
        t_config_valid

    log_step "Dashboard et daemon"
    check "Dashboard répond sur le port ${DASHBOARD_PORT}" \
        "vérifier DASHBOARD_HOST/DASHBOARD_PORT et les logs du conteneur" \
        t_dashboard_http

    if [ "$DASH_ONLY" = 1 ]; then
        check_skip "Daemon vivant (ZMQ 5555)" "--dash-only"
    else
        check "Daemon vivant (statut ZMQ 5555)" \
            "daemon planté ou muet : docker compose logs, puis scripts/zmq_monitor.py" \
            t_daemon_alive
    fi

    log_step "Moteur"
    if [ "$DASH_ONLY" = 1 ] || [ "$MOTOR_TYPE" != "INDI" ]; then
        check_skip "Serveur INDI joignable" \
            "$([ "$DASH_ONLY" = 1 ] && echo --dash-only || echo "MOTOR_TYPE=${MOTOR_TYPE}")"
        check_skip "Position moteur dans les limites" \
            "$([ "$DASH_ONLY" = 1 ] && echo --dash-only || echo "MOTOR_TYPE=${MOTOR_TYPE}")"
    else
        check "Serveur INDI joignable depuis le conteneur" \
            "vérifier MOTOR_PORT et le pare-feu du port 7624 (INSTALL.md §3)" \
            t_indi_reachable
        check "Position moteur lue et dans les limites" \
            "vérifier indi_config.yaml (device, propriétés az/el) et AZLIMITS/ELLIMITS" \
            t_motor_position
    fi

    log_step "Matériel SDR"
    if [ "$DASH_ONLY" = 1 ] || [ "$NO_HARDWARE" = 1 ]; then
        check_skip "RTL-SDR visible du conteneur" \
            "$([ "$DASH_ONLY" = 1 ] && echo --dash-only || echo --no-hardware)"
    else
        check "RTL-SDR visible du conteneur" \
            "blacklister dvb_usb_rtl28xxu (INSTALL.md §2) et vérifier le montage /dev/bus/usb" \
            t_rtlsdr_visible
    fi

    log_step "Persistance"
    check "/data inscriptible et monté sur l'hôte" \
        "vérifier SRT_DATA_DIR dans docker/.env et SAVE_DIRECTORY: /data" \
        t_data_persistence

    check_warn "Artefacts d'authentification présents" \
        "normal au premier démarrage ; le compte est créé par ./docker/deploy.sh admin" \
        t_auth_artifacts

    local auth_setting
    auth_setting=$(yaml_get DASHBOARD_AUTH "$CONFIG_FILE" 2>/dev/null || echo "")
    case "$auth_setting" in
        No|no|NO|false|False|off)
            check_skip "Compte administrateur actif" "DASHBOARD_AUTH désactivé" ;;
        *)
            check "Compte administrateur actif" \
                "créer le compte initial : ./docker/deploy.sh admin" \
                t_admin_account ;;
    esac

    local rc=0
    summary || rc=$?
    SMOKE_EXIT=$rc

    # Ces deux points d'INSTALL.md ne sont pas automatisables : ils demandent un
    # jugement visuel. Les taire donnerait une fausse impression d'exhaustivité.
    printf '\n  %sÀ vérifier à l'\''œil dans le dashboard (INSTALL.md §8.5–8.6) :%s\n' \
        "$C_YELLOW" "$C_RESET"
    printf '    • un spectre calibré s'\''affiche et se rafraîchit\n'
    printf '    • une commande de pointage fait bouger l'\''antenne, sans dépasser les limites\n'
    printf '    → http://%s:%s\n' "localhost" "$DASHBOARD_PORT"
}

# 'main || ...' plutôt que 'main' seul : un code non nul renvoyé par main est un
# résultat de test légitime, pas une erreur inattendue — sans ce garde-fou, le
# trap ERR se déclencherait et masquerait le bilan.
SMOKE_EXIT=0
main "$@" || SMOKE_EXIT=$?
exit "$SMOKE_EXIT"
