#!/usr/bin/env python3
"""indi_monitor.py

Processus de surveillance du serveur INDI utilisé par srt-py.

Se connecte au serveur INDI (paramètres lus dans ``indi_config.yaml`` du
répertoire de configuration), interroge périodiquement le device et affiche en
console, ligne par ligne, l'état de la liaison : connexion, état INDI de la
propriété de coordonnées (Idle/Ok/Busy/Alert), valeurs brutes (RA/Dec ou
Az/El), et — en système équatorial — la conversion Az/El correspondante.

Le moniteur est *indépendant* du daemon srt-py : il ouvre sa propre connexion
INDI et n'envoie aucune commande de pointage. Plusieurs clients INDI peuvent
lire le même serveur sans interférence, on peut donc le lancer pendant que le
daemon tourne.

En cas de perte de connexion (serveur arrêté, réseau coupé), le moniteur le
signale puis tente de se reconnecter automatiquement avec un back-off.

Exemples
--------
  # Surveillance avec la config locale de l'observatoire (défaut)
  python scripts/indi_monitor.py

  # Autre répertoire de config
  python scripts/indi_monitor.py --config_dir /chemin/vers/config

  # Forcer l'intervalle d'interrogation (override poll_interval du YAML)
  python scripts/indi_monitor.py --interval 2

  # Une seule mesure puis sortie (utile pour un check ponctuel / cron)
  python scripts/indi_monitor.py --once

  # Tout afficher à chaque cycle, même sans changement d'état
  python scripts/indi_monitor.py --verbose

  # Afficher aussi les trames XML INDI brutes (debug protocole)
  python scripts/indi_monitor.py --raw
"""

import argparse
import logging
import sys
import threading
import time
from pathlib import Path

import yaml

try:
    from colorama import init as colorama_init

    colorama_init()
except Exception:  # colorama est optionnel, les codes ANSI marchent sans
    pass

try:
    from indiclient.indiclient import indiclient as IndiClient
except ImportError:
    IndiClient = None


# --- Codes couleur ANSI -----------------------------------------------------
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

COLORS = {
    "cyan": "\033[96m",
    "magenta": "\033[95m",
    "blue": "\033[94m",
    "green": "\033[92m",
    "yellow": "\033[93m",
    "red": "\033[91m",
    "white": "\033[97m",
}

# Couleur associée à chaque état INDI de la propriété de coordonnées.
STATE_COLOR = {
    "Idle": "white",
    "Ok": "green",
    "Busy": "yellow",
    "Alert": "red",
    "Unknown": "red",
}

# Chemin de config par défaut (config locale de l'observatoire).
DEFAULT_CONFIG_DIR = "/home/gdelmas/Observatoire/config"
_DEFAULT_POLL_INTERVAL = 1.0

# Affichage sérialisé : les trames brutes arrivent depuis le thread récepteur
# d'indiclient, en concurrence avec la boucle principale.
_print_lock = threading.Lock()


def colorize(text, color, bold=False):
    code = COLORS.get(color, "")
    return f"{BOLD if bold else ''}{code}{text}{RESET}"


class _RawFrameHandler(logging.Handler):
    """Capture les trames XML brutes loguées par indiclient._receive().

    indiclient lit le socket dans un thread de fond et, quand ``verbose`` est
    actif, fait ``log.debug(data)`` (data = octets reçus) sur le logger racine.
    On filtre sur la fonction émettrice pour n'afficher que ces trames, sans
    récupérer les éventuels logs debug d'autres bibliothèques.
    """

    def emit(self, record):
        if record.funcName != "_receive":
            return
        data = record.msg
        if isinstance(data, (bytes, bytearray)):
            text = data.decode("utf-8", errors="replace")
        else:
            text = str(data)
        text = text.strip()
        if not text:
            return
        tag = colorize("[ INDI-RAW]", "magenta", bold=True)
        with _print_lock:
            print(f"{DIM}{now_str()}{RESET} {tag} {colorize(text, 'magenta')}",
                  flush=True)


def install_raw_handler():
    """Branche le handler de trames brutes sur le logger racine (idempotent)."""
    root = logging.getLogger("")
    if any(isinstance(h, _RawFrameHandler) for h in root.handlers):
        return
    root.setLevel(logging.DEBUG)
    handler = _RawFrameHandler()
    handler.setLevel(logging.DEBUG)
    root.addHandler(handler)


def now_str():
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def parse_address(host, port):
    """Normalise host/port — accepte un host de la forme "host:port"."""
    if host and ":" in str(host) and not port:
        h, p = str(host).rsplit(":", 1)
        return h, int(p)
    return host, int(port)


def load_indi_params(config_dir):
    """Charge les paramètres de connexion INDI depuis le répertoire de config.

    Source principale : ``indi_config.yaml``. À défaut de host/port explicites,
    on retombe sur ``MOTOR_PORT`` ("host:port") de ``config.yaml``.

    Returns
    -------
    dict
        Au minimum : host, port, device, az_property, az_element,
        el_property, el_element, poll_interval, coordinate_system,
        latitude, longitude.
    """
    config_dir = Path(config_dir)
    indi_path = config_dir / "indi_config.yaml"
    if not indi_path.is_file():
        raise FileNotFoundError(f"indi_config.yaml introuvable dans {config_dir}")

    with open(indi_path) as f:
        indi = yaml.safe_load(f) or {}

    host = indi.get("host")
    port = indi.get("port")

    # Repli : récupérer l'adresse depuis MOTOR_PORT de config.yaml
    if not host or not port:
        config_path = config_dir / "config.yaml"
        if config_path.is_file():
            with open(config_path) as f:
                cfg = yaml.safe_load(f) or {}
            motor_port = cfg.get("MOTOR_PORT")
            if motor_port and ":" in str(motor_port):
                h, p = str(motor_port).rsplit(":", 1)
                host = host or h
                port = port or int(p)

    host, port = parse_address(host, port or 7624)

    return {
        "host": host,
        "port": port,
        "device": indi["device"],
        "az_property": indi["az_property"],
        "az_element": indi["az_element"],
        "el_property": indi["el_property"],
        "el_element": indi["el_element"],
        "poll_interval": float(indi.get("poll_interval", _DEFAULT_POLL_INTERVAL)),
        "coordinate_system": str(indi.get("coordinate_system", "horizontal")).lower(),
        "latitude": indi.get("latitude"),
        "longitude": indi.get("longitude"),
    }


class _EquatorialConverter:
    """Conversion RA/Dec (epoch-of-date) -> Az/El, alignée sur INDIMotor."""

    def __init__(self, latitude, longitude):
        from astropy.coordinates import EarthLocation
        import astropy.units as u

        self._location = EarthLocation(
            lat=float(latitude) * u.deg, lon=float(longitude) * u.deg
        )

    def to_altaz(self, ra_hours, dec_deg):
        from astropy.coordinates import SkyCoord, AltAz, FK5
        from astropy.time import Time
        import astropy.units as u

        t = Time.now()
        coord = SkyCoord(
            ra=ra_hours * u.hourangle, dec=dec_deg * u.deg, frame=FK5(equinox=t)
        )
        altaz = coord.transform_to(AltAz(obstime=t, location=self._location))
        return float(altaz.az.deg), float(altaz.alt.deg)


class INDIMonitor:
    """Connexion + interrogation périodique d'un serveur INDI."""

    def __init__(self, params, max_failures=3, raw=False):
        self.p = params
        self.client = None
        self.consecutive_failures = 0
        self.max_failures = max_failures
        self.last_state = None
        self.connected = False
        self.raw = raw

        self.converter = None
        if self.p["coordinate_system"] == "equatorial":
            lat, lon = self.p["latitude"], self.p["longitude"]
            if lat is None or lon is None:
                raise ValueError(
                    "coordinate_system 'equatorial' : latitude/longitude requis "
                    "dans indi_config.yaml."
                )
            self.converter = _EquatorialConverter(lat, lon)

    # --- Connexion ----------------------------------------------------------
    def connect(self):
        """(Re)connecte le client INDI. Retourne True si succès."""
        self.close()
        try:
            self.client = IndiClient(self.p["host"], self.p["port"])
            # verbose=True => _receive() logue chaque trame brute (cf. _RawFrameHandler).
            self.client.verbose = self.raw
            time.sleep(1.0)  # laisser arriver les définitions de propriétés
            self.connected = True
            self.consecutive_failures = 0
            return True
        except Exception as exc:
            self.client = None
            self.connected = False
            self._emit_event(
                f"connexion impossible à {self.p['host']}:{self.p['port']} — {exc}",
                "red",
            )
            return False

    def close(self):
        if self.client is not None:
            try:
                self.client.quit()
            except Exception:
                pass
        self.client = None

    # --- Lecture d'état -----------------------------------------------------
    def refresh(self):
        """Applique les vecteurs reçus par le thread d'écoute à indivectors.list.

        Le thread récepteur d'indiclient ne fait qu'empiler les trames dans
        ``receive_vector_queue`` ; ``get_float`` lit dans ``indivectors.list``,
        qui n'est mis à jour que par ``process_receive_vector_queue()``. Or
        ``get_vector`` ne draine cette file que si le vecteur est *absent* de la
        liste — donc dès le 2e cycle on relit la valeur figée du 1er. On draine
        donc explicitement la file à chaque cycle pour voir la position à jour.
        """
        self.client.process_receive_vector_queue()

    def read_coord_state(self):
        """État INDI de la propriété d'azimut (Idle/Ok/Busy/Alert/Unknown)."""
        try:
            vec = self.client._get_vector(self.p["device"], self.p["az_property"])
            if vec is None:
                return "Unknown"
            return vec.get_light()._value
        except Exception:
            return "Unknown"

    def read_values(self):
        """Lit les valeurs brutes des deux éléments de coordonnées.

        Returns
        -------
        (float|None, float|None)
        """
        val_a = self.client.get_float(
            self.p["device"], self.p["az_property"], self.p["az_element"]
        )
        val_b = self.client.get_float(
            self.p["device"], self.p["el_property"], self.p["el_element"]
        )
        return val_a, val_b

    # --- Affichage ----------------------------------------------------------
    def _emit_event(self, msg, color):
        line = (
            f"{DIM}{now_str()}{RESET} "
            f"{colorize('[ INDI-EVT]', color, bold=True)} {colorize(msg, color)}"
        )
        with _print_lock:
            print(line, flush=True)

    def _emit_status(self, state, val_a, val_b, verbose):
        color = STATE_COLOR.get(state, "white")
        tag = colorize("[INDI-STAT]", "cyan", bold=True)
        state_str = colorize(f"{state:<7}", color, bold=True)

        if val_a is None or val_b is None:
            payload = colorize("valeurs indisponibles (get_float=None)", "red")
        elif self.converter is not None:
            az, el = self.converter.to_altaz(float(val_a), float(val_b))
            payload = (
                f"RA={float(val_a):.4f}h Dec={float(val_b):+.4f}°  "
                f"-> Az={az:7.2f}° El={el:6.2f}°"
            )
        else:
            payload = f"Az={float(val_a):7.2f}° El={float(val_b):6.2f}°"

        line = (
            f"{DIM}{now_str()}{RESET} {tag} état={state_str} {payload}"
        )
        with _print_lock:
            print(line, flush=True)

    # --- Boucle -------------------------------------------------------------
    def poll_once(self, verbose):
        """Une itération : lit l'état, l'affiche, gère les défaillances.

        Retourne True si la lecture a réussi.
        """
        if self.client is None or not self.connected:
            return False

        try:
            self.refresh()
            state = self.read_coord_state()
            val_a, val_b = self.read_values()
        except Exception as exc:
            self.consecutive_failures += 1
            self._emit_event(f"lecture échouée : {exc}", "red")
            if self.consecutive_failures >= self.max_failures:
                self.connected = False
                self._emit_event("connexion considérée perdue.", "red")
            return False

        ok = val_a is not None and val_b is not None
        if ok:
            self.consecutive_failures = 0
        else:
            self.consecutive_failures += 1

        # Signaler les changements d'état INDI même hors mode verbeux.
        state_changed = state != self.last_state
        if state_changed:
            self._emit_event(
                f"état de la propriété {self.p['az_property']} : "
                f"{self.last_state} -> {state}",
                STATE_COLOR.get(state, "white"),
            )
            self.last_state = state

        if verbose or state_changed or ok:
            self._emit_status(state, val_a, val_b, verbose)

        if self.consecutive_failures >= self.max_failures:
            self.connected = False
            self._emit_event(
                "trop d'échecs de lecture consécutifs — reconnexion.", "red"
            )
        return ok


def print_legend(params):
    print(f"{BOLD}=== Moniteur serveur INDI — srt-py ==={RESET}")
    print(f"{DIM}Ctrl-C pour quitter.{RESET}")
    print(f"  serveur  : {params['host']}:{params['port']}")
    print(f"  device   : {params['device']}")
    print(
        f"  coords   : {params['coordinate_system']} "
        f"({params['az_property']}/{params['az_element']}, "
        f"{params['el_property']}/{params['el_element']})"
    )
    print(f"  intervalle: {params['poll_interval']}s")
    print(f"{DIM}{'-' * 60}{RESET}", flush=True)


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Surveillance du serveur INDI de srt-py.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--config_dir",
        default=DEFAULT_CONFIG_DIR,
        help=f"Répertoire contenant indi_config.yaml (défaut: {DEFAULT_CONFIG_DIR}).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=None,
        help="Intervalle d'interrogation en s (override poll_interval du YAML).",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Effectue une seule mesure puis sort (code retour 0 si OK, 1 sinon).",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Affiche une ligne de statut à chaque cycle, même sans changement.",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Affiche aussi les trames XML INDI brutes reçues du serveur "
        "(tag [ INDI-RAW]). Verbeux : utile pour déboguer le protocole.",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])

    if IndiClient is None:
        print(
            colorize(
                "Le package 'indiclient' est requis : pip install indiclient",
                "red",
            ),
            file=sys.stderr,
        )
        return 2

    try:
        params = load_indi_params(args.config_dir)
    except (FileNotFoundError, KeyError, ValueError) as exc:
        print(colorize(f"Config INDI invalide : {exc}", "red"), file=sys.stderr)
        return 2

    if args.interval is not None:
        params["poll_interval"] = args.interval

    print_legend(params)

    if args.raw:
        install_raw_handler()

    try:
        monitor = INDIMonitor(params, raw=args.raw)
    except ValueError as exc:
        print(colorize(str(exc), "red"), file=sys.stderr)
        return 2

    # Mode "une seule mesure"
    if args.once:
        ok = monitor.connect() and monitor.poll_once(verbose=True)
        monitor.close()
        return 0 if ok else 1

    interval = params["poll_interval"]
    backoff = interval
    max_backoff = 30.0
    try:
        while True:
            if not monitor.connected:
                if monitor.connect():
                    monitor._emit_event(
                        f"connecté à {params['host']}:{params['port']}", "green"
                    )
                    backoff = interval
                else:
                    time.sleep(backoff)
                    backoff = min(backoff * 2, max_backoff)
                    continue
            monitor.poll_once(args.verbose)
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    finally:
        monitor.close()
        print(f"\n{DIM}Arrêt du moniteur INDI.{RESET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
