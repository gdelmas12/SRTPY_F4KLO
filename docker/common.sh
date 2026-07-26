#!/usr/bin/env bash
# Socle partagé par docker/deploy.sh et docker/smoke-test.sh :
# journalisation, primitives de contrôle, gestion d'erreurs, accès Docker/YAML.
#
# À sourcer, pas à exécuter :
#   source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
#
# NB : placé à plat dans docker/ et non dans docker/lib/ — .gitignore exclut
# « lib/ » (artefact de build Python), le fichier ne serait donc pas versionné
# et manquerait sur toute machine cible fraîchement clonée.

# Idempotent : les deux scripts peuvent se sourcer dans le même shell.
[ -n "${SRT_COMMON_LOADED:-}" ] && return 0
SRT_COMMON_LOADED=1

# --- Codes de sortie normalisés ---------------------------------------------
EX_OK=0          # tout est passé
EX_FAIL=1        # des contrôles ont échoué
EX_USAGE=2       # erreur d'invocation
EX_PREREQ=3      # prérequis manquant (Docker absent, config introuvable…)
EX_TIMEOUT=4     # délai dépassé (conteneur jamais healthy)

# --- Emplacements (déduits de la position de ce fichier) --------------------
DOCKER_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(dirname "$DOCKER_DIR")
COMPOSE_FILE="$DOCKER_DIR/docker-compose.yml"
ENV_FILE="$DOCKER_DIR/.env"
SERVICE=srt

# --- Couleurs (désactivées hors terminal ou si NO_COLOR : cron, CI, pipes) --
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
    C_RESET=$'\033[0m'; C_RED=$'\033[31m'; C_GREEN=$'\033[32m'
    C_YELLOW=$'\033[33m'; C_BLUE=$'\033[34m'; C_CYAN=$'\033[36m'
    C_DIM=$'\033[2m'; C_BOLD=$'\033[1m'
else
    C_RESET=''; C_RED=''; C_GREEN=''; C_YELLOW=''
    C_BLUE=''; C_CYAN=''; C_DIM=''; C_BOLD=''
fi

# --- Journalisation ---------------------------------------------------------
log_step()   { printf '\n%s==>%s %s%s%s\n' "$C_BLUE" "$C_RESET" "$C_BOLD" "$*" "$C_RESET"; }
log_ok()     { printf '  %s✔%s %s\n' "$C_GREEN" "$C_RESET" "$*"; }
log_warn()   { printf '  %s!%s %s\n' "$C_YELLOW" "$C_RESET" "$*"; }
log_fail()   { printf '  %s✘%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; }
log_skip()   { printf '  %s–%s %s%s%s\n' "$C_DIM" "$C_RESET" "$C_DIM" "$*" "$C_RESET"; }
log_info()   { printf '      %s\n' "$*"; }
log_remedy() { printf '      %s→ remède :%s %s\n' "$C_CYAN" "$C_RESET" "$*"; }

# Affiche une sortie capturée en l'indentant, tronquée aux N dernières lignes.
log_output() {
    local max=${2:-8}
    [ -z "$1" ] && return 0
    printf '%s\n' "$1" | tail -n "$max" | while IFS= read -r line; do
        printf '      %s%s%s\n' "$C_DIM" "$line" "$C_RESET"
    done
}

# --- Compteurs de contrôles -------------------------------------------------
CHECK_OK=0; CHECK_FAIL=0; CHECK_WARN=0; CHECK_SKIP=0
CHECK_FAILED_LABELS=()

# check <libellé> <remède> <commande…>
#
# Exécute la commande en capturant sa sortie et enregistre le résultat.
# Ne s'interrompt JAMAIS et retourne toujours 0 : c'est la primitive des
# checklists (smoke-test), où l'on veut le bilan complet et non le premier
# échec. Retourner 0 est indispensable sous 'set -e'.
check() {
    local label=$1 remedy=$2; shift 2
    local out
    if out=$("$@" 2>&1); then
        log_ok "$label"
        [ -n "${VERBOSE:-}" ] && log_output "$out"
        CHECK_OK=$((CHECK_OK + 1))
    else
        log_fail "$label"
        log_output "$out"
        [ -n "$remedy" ] && log_remedy "$remedy"
        CHECK_FAIL=$((CHECK_FAIL + 1))
        CHECK_FAILED_LABELS+=("$label")
    fi
    return 0
}

# check_warn <libellé> <remède> <commande…> — échec non bloquant.
check_warn() {
    local label=$1 remedy=$2; shift 2
    local out
    if out=$("$@" 2>&1); then
        log_ok "$label"
        CHECK_OK=$((CHECK_OK + 1))
    else
        log_warn "$label"
        log_output "$out"
        [ -n "$remedy" ] && log_remedy "$remedy"
        CHECK_WARN=$((CHECK_WARN + 1))
    fi
    return 0
}

# check_skip <libellé> [raison]
check_skip() {
    log_skip "${1}${2:+ — $2}"
    CHECK_SKIP=$((CHECK_SKIP + 1))
    return 0
}

# require <libellé> <remède> <commande…>
#
# Prérequis dur : sort immédiatement en EX_PREREQ si la commande échoue.
# Utilisé quand poursuivre n'a aucun sens (pas de Docker, config absente).
require() {
    local label=$1 remedy=$2; shift 2
    local out
    if out=$("$@" 2>&1); then
        log_ok "$label"
        CHECK_OK=$((CHECK_OK + 1))
        return 0
    fi
    log_fail "$label"
    log_output "$out"
    [ -n "$remedy" ] && log_remedy "$remedy"
    exit "$EX_PREREQ"
}

# summary — bilan final ; retourne EX_FAIL si au moins un contrôle a échoué.
summary() {
    printf '\n%s%s%s\n' "$C_BOLD" "──────────────── bilan ────────────────" "$C_RESET"
    printf '  %s%d OK%s · %s%d échec(s)%s · %s%d avert.%s · %s%d ignoré(s)%s\n' \
        "$C_GREEN" "$CHECK_OK" "$C_RESET" \
        "$C_RED" "$CHECK_FAIL" "$C_RESET" \
        "$C_YELLOW" "$CHECK_WARN" "$C_RESET" \
        "$C_DIM" "$CHECK_SKIP" "$C_RESET"
    if [ "$CHECK_FAIL" -gt 0 ]; then
        printf '\n  %sÉchecs :%s\n' "$C_RED" "$C_RESET"
        local label
        for label in "${CHECK_FAILED_LABELS[@]}"; do
            printf '    • %s\n' "$label"
        done
        return "$EX_FAIL"
    fi
    return 0
}

# --- Gestion d'erreurs ------------------------------------------------------
CURRENT_PHASE=init

die() { local code=$1; shift; log_fail "$*"; exit "$code"; }

# Piégeage des erreurs non anticipées : jamais de sortie silencieuse.
# À armer dans l'appelant : trap 'on_error $? $LINENO "$BASH_COMMAND"' ERR
on_error() {
    local rc=$1 line=$2 cmd=$3
    printf '\n' >&2
    log_fail "Erreur inattendue en phase « ${CURRENT_PHASE} » (ligne ${line}, code ${rc})"
    log_info "commande : ${cmd}"
    log_remedy "relancer avec 'bash -x' pour la trace complète, ou consulter docker/INSTALL.md"
    exit "$rc"
}

# --- Exécution (avec support --dry-run) -------------------------------------
# run <commande…> — exécute, ou affiche seulement si DRY_RUN=1.
# Accepte aussi les fonctions de ce fichier (ex. : run compose up -d).
run() {
    if [ "${DRY_RUN:-0}" = "1" ]; then
        printf '      %s[dry-run]%s %s\n' "$C_DIM" "$C_RESET" "$*"
        return 0
    fi
    "$@"
}

# --- Docker / Compose -------------------------------------------------------
# Exécute directement (les lectures doivent fonctionner même en --dry-run) ;
# pour une action mutante, écrire : run compose up -d
compose() {
    local args=(-f "$COMPOSE_FILE")
    [ -f "$ENV_FILE" ] && args+=(--env-file "$ENV_FILE")
    docker compose "${args[@]}" "$@"
}

container_id() { compose ps -q "$SERVICE" 2>/dev/null; }

# État du conteneur : running / exited / restarting / absent
container_state() {
    local cid
    cid=$(container_id) || true
    [ -z "$cid" ] && { echo absent; return 0; }
    docker inspect -f '{{.State.Status}}' "$cid" 2>/dev/null || echo absent
}

# État de santé : healthy / unhealthy / starting / none (pas de healthcheck)
container_health() {
    local cid
    cid=$(container_id) || true
    [ -z "$cid" ] && { echo none; return 0; }
    docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
        "$cid" 2>/dev/null || echo none
}

# Python dans le conteneur, script sur stdin :  in_container_py <<'PY' … PY
in_container_py() { compose exec -T "$SERVICE" /venv/bin/python -; }

# Shell dans le conteneur avec l'environnement conda activé.
# 'source /venv/bin/activate' est requis pour les binaires SDR (chemins de
# plugins SoapySDR) ; pas de 'set -u' ici, contrairement à l'entrypoint.
in_container_sh() { compose exec -T "$SERVICE" bash -lc "$1"; }

# --- Utilitaires ------------------------------------------------------------
# yaml_get CLE FICHIER — lit un scalaire de premier niveau (les clés indentées
# sont volontairement ignorées : ancrage en colonne 0). Gère guillemets et
# commentaires de fin de ligne. Évite toute dépendance Python sur l'hôte.
yaml_get() {
    local key=$1 file=$2
    [ -f "$file" ] || return 1
    sed -n -E "s/^${key}[[:space:]]*:[[:space:]]*(.*)$/\1/p" "$file" \
        | head -n1 \
        | sed -E "s/[[:space:]]+#.*$//; s/^\"(.*)\"$/\1/; s/^'(.*)'$/\1/; s/[[:space:]]+$//"
}

# tcp_probe HOTE PORT [TIMEOUT] — test de connexion TCP sans dépendance
# (ni nc ni ss) : /dev/tcp de bash, comme docker/INSTALL.md §3.
tcp_probe() {
    local host=$1 port=$2 to=${3:-3}
    timeout "$to" bash -c "exec 3<>/dev/tcp/${host}/${port}" 2>/dev/null
}

port_is_free() { ! tcp_probe 127.0.0.1 "$1" 1; }

# abspath CHEMIN — chemin absolu normalisé, même si la cible n'existe pas encore
# (les chemins de docker/.env doivent être absolus : Compose résout le relatif
# depuis l'emplacement du fichier compose, source classique de confusion).
abspath() {
    if command -v realpath >/dev/null 2>&1; then
        realpath -m -- "$1"
    else
        case "$1" in
            /*) printf '%s\n' "$1" ;;
            *)  printf '%s\n' "$PWD/$1" ;;
        esac
    fi
}

# env_file_get CLE — lit une clé de docker/.env.
env_file_get() {
    [ -f "$ENV_FILE" ] || return 1
    sed -n -E "s/^${1}=(.*)$/\1/p" "$ENV_FILE" | head -n1
}

# split_host_port "hote:port" — écrit "hote port" (défaut 7624 si absent).
split_host_port() {
    local hp=$1
    case "$hp" in
        *:*) printf '%s %s\n' "${hp%:*}" "${hp##*:}" ;;
        *)   printf '%s 7624\n' "$hp" ;;
    esac
}
