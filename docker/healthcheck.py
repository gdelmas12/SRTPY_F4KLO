#!/usr/bin/env python
"""Sonde de santé du conteneur srt-py (référencée par le healthcheck du compose).

Interroge le dashboard en local et considère l'application debout dès qu'un code
HTTP quelconque revient : avec l'authentification active, « / » peut répondre 302
(redirection login) ou 401 sans que cela signale une panne. Seuls un refus de
connexion ou un dépassement de délai valent échec.

Le port est lu depuis la config montée (DASHBOARD_PORT), avec repli sur 8080 ;
SRT_HEALTH_PORT permet de forcer une valeur. Volontairement limité à la
bibliothèque standard : la sonde tourne toutes les 30 s et ne doit dépendre
d'aucun paquet de l'environnement conda.
"""
import os
import re
import sys
import urllib.error
import urllib.request

DEFAULT_PORT = 8080
TIMEOUT_S = 5


def dashboard_port():
    """Port d'écoute du dashboard : SRT_HEALTH_PORT, sinon config.yaml, sinon 8080."""
    forced = os.environ.get("SRT_HEALTH_PORT")
    if forced:
        try:
            return int(forced)
        except ValueError:
            pass

    config_path = os.path.join(
        os.environ.get("CONFIG_DIR", "/config"),
        os.environ.get("CONFIG_NAME", "config.yaml"),
    )
    try:
        with open(config_path) as config_file:
            for line in config_file:
                match = re.match(r"^DASHBOARD_PORT\s*:\s*(\d+)", line)
                if match:
                    return int(match.group(1))
    except OSError:
        pass
    return DEFAULT_PORT


def main():
    port = dashboard_port()
    url = "http://127.0.0.1:{}/".format(port)
    try:
        response = urllib.request.urlopen(url, timeout=TIMEOUT_S)
    except urllib.error.HTTPError as exc:
        # Le serveur a répondu (401, 403, 404…) : il est donc bien debout.
        print("dashboard debout (HTTP {})".format(exc.code))
        return 0
    except (urllib.error.URLError, OSError) as exc:
        print("dashboard injoignable sur {} : {}".format(url, exc), file=sys.stderr)
        return 1
    print("dashboard debout (HTTP {})".format(response.status))
    return 0


if __name__ == "__main__":
    sys.exit(main())
