# syntax=docker/dockerfile:1
#
# Image srt-py — full hardware (SDR RTL par USB, moteur INDI en réseau).
# Build multi-stage avec conda-pack : l'env conda (gnuradio, soapysdr, digital_rf…)
# est construit puis "packé", et l'image finale n'embarque ni micromamba ni conda,
# seulement l'environnement relogé sous /venv → image nettement plus légère.
#
# Build (depuis la racine du dépôt) :
#   DOCKER_BUILDKIT=1 docker build -f docker/Dockerfile -t srt-py:latest .
# ou : docker compose -f docker/docker-compose.yml build

# ---------------------------------------------------------------------------
# Étape 1 : construction de l'environnement conda + paquet srt-py, puis pack
# ---------------------------------------------------------------------------
FROM mambaorg/micromamba:1.5.10-jammy AS builder

ARG MAMBA_DOCKERFILE_ACTIVATE=1

# Env nommé "srt" à partir de environment.yml (deps conda + indiclient via pip).
COPY --chown=$MAMBA_USER:$MAMBA_USER docker/environment.yml /tmp/environment.yml
RUN micromamba create -y -n srt -f /tmp/environment.yml \
    && micromamba clean --all --yes

# Correctif indiclient/_astropy_init.py : au commit épinglé (voir environment.yml),
# ce fichier importe encore `update_default_config`, supprimé d'astropy.config.configuration
# dans astropy >=6 (résolu ici pour Python 3.10). Upstream corrige cet import dans le
# commit suivant (b88977a), mais ce même commit relève aussi requires-python à >=3.11 —
# on ne peut donc pas l'épingler. On reprend juste le fichier corrigé de ce commit.
RUN ASTROPY_INIT=$(find /opt/conda/envs/srt -path '*/site-packages/indiclient/_astropy_init.py') \
    && printf '%s\n' \
        "# Licensed under a 3-clause BSD style license - see LICENSE.rst" \
        "import os" \
        "from astropy.tests.runner import TestRunner" \
        "" \
        "__all__ = ['__version__', 'test']" \
        "" \
        "try:" \
        "    from .version import version as __version__" \
        "except ImportError:" \
        "    __version__ = ''" \
        "" \
        "# Create the test function for self test" \
        "test = TestRunner.make_test_runner_in(os.path.dirname(__file__))" \
        "test.__test__ = False" \
        > "$ASTROPY_INIT"

# Installation du paquet srt-py dans l'env (noarch, deps déjà résolues par conda).
COPY --chown=$MAMBA_USER:$MAMBA_USER . /src
RUN micromamba run -n srt python -m pip install /src --no-deps --no-build-isolation

# conda-pack : relocalise l'env sous /venv (chemin identique au runtime).
# USER root : l'image micromamba tourne en $MAMBA_USER, qui n'a pas le droit
# de créer /venv à la racine du système de fichiers.
USER root
RUN micromamba install -y -n base -c conda-forge conda-pack \
    && micromamba run -n base conda-pack -p /opt/conda/envs/srt -o /tmp/env.tar \
    && mkdir /venv \
    && tar -xf /tmp/env.tar -C /venv \
    && rm /tmp/env.tar \
    && /venv/bin/conda-unpack

# ---------------------------------------------------------------------------
# Étape 2 : image runtime minimale (Ubuntu 22.04 = même glibc que jammy)
# ---------------------------------------------------------------------------
FROM ubuntu:22.04 AS runtime

# Runtime système hors conda : libusb pour le RTL-SDR, procps pour le debug.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libusb-1.0-0 procps ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Environnement Python autonome issu de conda-pack (self-contained).
COPY --from=builder /venv /venv

# Entrypoint (active /venv puis lance srt_runner.py).
COPY docker/entrypoint.sh /usr/local/bin/srt-entrypoint.sh
RUN chmod +x /usr/local/bin/srt-entrypoint.sh

# Sonde de santé interrogée par le healthcheck de docker-compose.yml
# (stdlib uniquement, voir l'en-tête du script).
COPY docker/healthcheck.py /usr/local/bin/srt-healthcheck.py

# Dashboard (voir DASHBOARD_PORT dans la config montée).
EXPOSE 8080

ENTRYPOINT ["/usr/local/bin/srt-entrypoint.sh"]
