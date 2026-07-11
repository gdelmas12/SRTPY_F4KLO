#!/usr/bin/env bash
# Entrypoint srt-py : active l'env conda packé (conda-pack) puis lance le runner.
set -euo pipefail

# Environnement Python autonome copié depuis l'étape de build (conda-pack).
# Le script d'activation lit des variables (CONDA_PREFIX, PS1...) sans garde
# et casse sous 'set -u' : on le désactive le temps du source.
set +u
source /venv/bin/activate
set -u

# Répertoire de config monté en volume (contient config.yaml, schema.yaml,
# sky_coords.csv et — pour MOTOR_TYPE INDI — indi_config.yaml).
CONFIG_DIR="${CONFIG_DIR:-/config}"
CONFIG_NAME="${CONFIG_NAME:-config.yaml}"

if [ ! -f "${CONFIG_DIR}/${CONFIG_NAME}" ]; then
    echo "ERREUR : ${CONFIG_DIR}/${CONFIG_NAME} introuvable." >&2
    echo "Monte ton répertoire de config sur ${CONFIG_DIR} (volume Docker)." >&2
    exit 1
fi

# Option : SRT_DASH_ONLY=1 pour ne lancer que le dashboard (debug UI, sans GNU Radio).
EXTRA_ARGS=()
if [ "${SRT_DASH_ONLY:-0}" = "1" ]; then
    EXTRA_ARGS+=(--dash_only)
fi

echo "Démarrage srt-py — config_dir=${CONFIG_DIR} config=${CONFIG_NAME}"
exec srt_runner.py \
    --config_dir="${CONFIG_DIR}" \
    --config_file_name="${CONFIG_NAME}" \
    "${EXTRA_ARGS[@]}" \
    "$@"
