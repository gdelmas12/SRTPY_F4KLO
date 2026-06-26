#!/usr/bin/env python3
"""zmq_monitor.py

Visualiseur de la "pile" ZMQ de srt-py.

Lance un processus indépendant qui se branche en écoute sur les différents
sockets ZMQ du projet et affiche, dans une console, chaque message échangé
avec une couleur distincte par type de flux.

Flux observés
-------------
  Port  Sens                       Socket      Payload
  5555  Daemon    -> Dashboard      PUB/SUB     JSON (statut complet)
  5558  GNU Radio -> Daemon         PUB/SUB     I/Q taggés (complex64)
  5559  GNU Radio -> Dashboard      PUB/SUB     I/Q bruts (complex64)
  5561  GNU Radio -> Dashboard      PUB/SUB     spectre brut (float32)
  5563  GNU Radio -> Dashboard      PUB/SUB     spectre calibré (float32)
  5556  Dashboard -> Daemon         PUSH/PULL   commandes (string)

Les 5 flux PUB/SUB sont écoutés *passivement* : ajouter un abonné SUB ne
perturbe ni le daemon ni le dashboard. Le port 5556 (commandes) est en
PUSH/PULL : on ne peut pas l'écouter sans voler les messages au daemon. Il
n'est donc capturé qu'avec l'option explicite --steal-commands, à n'utiliser
que lorsque le daemon n'est PAS lancé (par ex. pour observer ce qu'envoie le
dashboard seul).

Exemples
--------
  # Tous les flux PUB/SUB, débit limité pour rester lisible
  python scripts/zmq_monitor.py

  # Statut + spectre calibré uniquement, en mode verbeux (JSON complet)
  python scripts/zmq_monitor.py --only status,spec_cal --verbose

  # Afficher absolument tous les messages (sans throttle)
  python scripts/zmq_monitor.py --interval 0

  # Capturer aussi les commandes (daemon arrêté !)
  python scripts/zmq_monitor.py --steal-commands
"""

import argparse
import json
import sys
import threading
import time

import numpy as np
import zmq

try:
    from colorama import init as colorama_init

    colorama_init()
except Exception:  # colorama est optionnel, les codes ANSI marchent sans
    pass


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


# --- Description des flux ----------------------------------------------------
# kind: comment décoder/résumer le payload
#   "json"      -> dict JSON (statut)
#   "float32"   -> vecteur float32 (spectre)
#   "complex64" -> échantillons I/Q
#   "string"    -> commande texte
CHANNELS = {
    "status": {
        "port": 5555,
        "label": "STATUS",
        "color": "cyan",
        "kind": "json",
        "socktype": "sub",
        "desc": "Daemon -> Dashboard (statut)",
    },
    "iq_tagged": {
        "port": 5558,
        "label": "IQ-TAG",
        "color": "magenta",
        "kind": "complex64",
        "socktype": "sub",
        "desc": "GNU Radio -> Daemon (I/Q taggés)",
    },
    "iq_raw": {
        "port": 5559,
        "label": "IQ-RAW",
        "color": "blue",
        "kind": "complex64",
        "socktype": "sub",
        "desc": "GNU Radio -> Dashboard (I/Q bruts)",
    },
    "spec_raw": {
        "port": 5561,
        "label": "SPEC-RAW",
        "color": "green",
        "kind": "float32",
        "socktype": "sub",
        "desc": "GNU Radio -> Dashboard (spectre brut)",
    },
    "spec_cal": {
        "port": 5563,
        "label": "SPEC-CAL",
        "color": "yellow",
        "kind": "float32",
        "socktype": "sub",
        "desc": "GNU Radio -> Dashboard (spectre calibré)",
    },
    "commands": {
        "port": 5556,
        "label": "CMD",
        "color": "red",
        "kind": "string",
        "socktype": "pull",  # PUSH/PULL : vol de message, voir --steal-commands
        "desc": "Dashboard -> Daemon (commandes)",
    },
}


# Champs du statut JSON jugés intéressants pour le résumé compact.
STATUS_SUMMARY_KEYS = [
    "motor_azel",
    "motor_cmd_azel",
    "is_pointing",
    "tracking_object",
    "center_frequency",
    "bandwidth",
    "queue_size",
    "queued_item",
    "vlsr",
]


_print_lock = threading.Lock()
_counters = {}


def now_str():
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def colorize(text, color, bold=False):
    code = COLORS.get(color, "")
    return f"{BOLD if bold else ''}{code}{text}{RESET}"


def summarize_json(payload, verbose):
    try:
        data = json.loads(payload)
    except (ValueError, TypeError):
        return f"<JSON illisible, {len(payload)} octets>"
    if verbose:
        return "\n" + json.dumps(data, indent=2, ensure_ascii=False, default=str)
    parts = []
    for key in STATUS_SUMMARY_KEYS:
        if key in data:
            val = data[key]
            if isinstance(val, float):
                val = round(val, 4)
            parts.append(f"{key}={val}")
    extra = len(data) - len([k for k in STATUS_SUMMARY_KEYS if k in data])
    summary = " ".join(parts)
    if extra > 0:
        summary += f" {DIM}(+{extra} champs){RESET}"
    return summary


def _frombuffer_safe(payload, dtype):
    """np.frombuffer tolérant : tronque au multiple de la taille d'élément.

    Les sinks GNU Radio (notamment le flux 5558 avec tags) peuvent émettre des
    trames dont la longueur n'est pas un multiple exact de la taille d'élément.
    """
    itemsize = np.dtype(dtype).itemsize
    usable = len(payload) - (len(payload) % itemsize)
    return np.frombuffer(payload[:usable], dtype=dtype)


def summarize_float32(payload, verbose):
    arr = _frombuffer_safe(payload, "float32")
    if arr.size == 0:
        return "<vide>"
    summary = (
        f"{arr.size} bins  "
        f"min={arr.min():.3g} max={arr.max():.3g} "
        f"moy={arr.mean():.3g}"
    )
    if verbose:
        head = np.array2string(arr[:8], precision=3, separator=", ")
        summary += f"\n    head={head}"
    return summary


def summarize_complex64(payload, verbose):
    arr = _frombuffer_safe(payload, "complex64")
    if arr.size == 0:
        return "<vide>"
    # Cast en complex128 pour éviter l'overflow ; le flux 5558 (taggé) peut
    # contenir des octets de métadonnées GNU Radio interprétés comme des
    # échantillons aberrants. On utilise la MÉDIANE de magnitude (robuste à
    # quelques octets parasites) plutôt que la puissance moyenne.
    mag = np.abs(arr.astype("complex128"))
    finite = mag[np.isfinite(mag)]
    level = float(np.median(finite)) if finite.size else float("nan")
    summary = (
        f"{arr.size} échantillons ({len(payload)} o)  niveau~{level:.3g}"
    )
    if verbose:
        head = np.array2string(arr[:4], precision=3, separator=", ")
        summary += f"\n    head={head}"
    return summary


def summarize_string(payload, verbose):
    try:
        return payload.decode("utf-8", errors="replace").strip()
    except Exception:
        return repr(payload)


SUMMARIZERS = {
    "json": summarize_json,
    "float32": summarize_float32,
    "complex64": summarize_complex64,
    "string": summarize_string,
}


def emit(channel, payload, verbose):
    """Formate et affiche un message reçu sur un flux."""
    info = CHANNELS[channel]
    _counters[channel] = _counters.get(channel, 0) + 1
    summary = SUMMARIZERS[info["kind"]](payload, verbose)
    tag = colorize(f"[{info['label']:>8}]", info["color"], bold=True)
    seq = colorize(f"#{_counters[channel]:<6}", info["color"])
    line = f"{DIM}{now_str()}{RESET} {tag} {seq} {summary}"
    with _print_lock:
        print(line, flush=True)


def listen(channel, host, interval, verbose, steal_commands, stop_event):
    """Boucle d'écoute d'un flux ZMQ (exécutée dans un thread dédié)."""
    info = CHANNELS[channel]
    ctx = zmq.Context.instance()

    if info["socktype"] == "sub":
        socket = ctx.socket(zmq.SUB)
        socket.connect(f"tcp://{host}:{info['port']}")
        socket.subscribe(b"")
    elif info["socktype"] == "pull":
        if not steal_commands:
            return
        socket = ctx.socket(zmq.PULL)
        try:
            socket.bind(f"tcp://*:{info['port']}")
        except zmq.ZMQError as exc:
            with _print_lock:
                print(
                    colorize(
                        f"  ! Impossible de capturer le port {info['port']} "
                        f"(commandes) : {exc}. Le daemon tourne probablement "
                        f"déjà et possède ce port — arrêtez-le pour utiliser "
                        f"--steal-commands.",
                        "red",
                    ),
                    flush=True,
                )
            socket.close(0)
            return
    else:
        return

    socket.setsockopt(zmq.RCVTIMEO, 250)  # pour pouvoir tester stop_event
    last_emit = 0.0

    while not stop_event.is_set():
        try:
            payload = socket.recv()
        except zmq.Again:
            continue
        except zmq.ZMQError:
            break
        now = time.time()
        # Throttle d'affichage pour les flux à haut débit (spectres / I/Q).
        # Le statut et les commandes sont toujours affichés.
        if interval > 0 and info["kind"] in ("float32", "complex64"):
            if now - last_emit < interval:
                continue
        last_emit = now
        # Une trame malformée ne doit jamais tuer le thread d'écoute.
        try:
            emit(channel, payload, verbose)
        except Exception as exc:  # noqa: BLE001 - on veut tout attraper
            with _print_lock:
                print(
                    colorize(
                        f"[{info['label']}] trame illisible ignorée: {exc}",
                        "red",
                    ),
                    flush=True,
                )

    socket.close(0)


def print_legend(active_channels, steal_commands):
    print(f"{BOLD}=== Moniteur ZMQ srt-py ==={RESET}")
    print(f"{DIM}Légende des flux (Ctrl-C pour quitter) :{RESET}")
    for name in active_channels:
        info = CHANNELS[name]
        tag = colorize(f"[{info['label']:>8}]", info["color"], bold=True)
        print(f"  {tag} :{info['port']:<5} {info['desc']}")
    if "commands" in active_channels and steal_commands:
        print(
            colorize(
                "  ! Mode --steal-commands actif : le daemon ne doit PAS tourner "
                "(le moniteur capte le port 5556 à sa place).",
                "red",
            )
        )
    print(f"{DIM}{'-' * 60}{RESET}", flush=True)


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Visualiseur coloré de la pile ZMQ de srt-py.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--host",
        default="localhost",
        help="Hôte où tournent daemon/dashboard/GNU Radio (défaut: localhost).",
    )
    parser.add_argument(
        "--only",
        default=None,
        help="Liste de flux à observer, séparés par des virgules. "
        f"Choix : {', '.join(CHANNELS)}. Défaut : tous les flux PUB/SUB.",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.5,
        help="Intervalle min (s) entre deux affichages pour les flux à haut "
        "débit (spectres/I/Q). 0 = tout afficher (défaut: 0.5).",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Affiche le contenu complet (JSON intégral, têtes de vecteurs).",
    )
    parser.add_argument(
        "--steal-commands",
        action="store_true",
        help="Capture aussi le port 5556 (commandes). PUSH/PULL : à n'utiliser "
        "QUE si le daemon n'est pas lancé, sinon les commandes lui seront volées.",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])

    if args.only:
        wanted = [c.strip() for c in args.only.split(",") if c.strip()]
        unknown = [c for c in wanted if c not in CHANNELS]
        if unknown:
            parser_choices = ", ".join(CHANNELS)
            print(
                f"Flux inconnu(s) : {', '.join(unknown)}. Choix : {parser_choices}",
                file=sys.stderr,
            )
            return 2
        active = wanted
    else:
        # Par défaut : tous les flux PUB/SUB (commandes seulement si demandé).
        active = [c for c in CHANNELS if CHANNELS[c]["socktype"] == "sub"]

    if args.steal_commands and "commands" not in active:
        active.append("commands")

    print_legend(active, args.steal_commands)

    stop_event = threading.Event()
    threads = []
    for channel in active:
        t = threading.Thread(
            target=listen,
            args=(
                channel,
                args.host,
                args.interval,
                args.verbose,
                args.steal_commands,
                stop_event,
            ),
            name=f"zmq-{channel}",
            daemon=True,
        )
        t.start()
        threads.append(t)

    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        for t in threads:
            t.join(timeout=1.0)
        with _print_lock:
            print(f"\n{DIM}Arrêt. Messages reçus par flux :{RESET}")
            for channel in active:
                info = CHANNELS[channel]
                tag = colorize(f"[{info['label']:>8}]", info["color"])
                print(f"  {tag} {_counters.get(channel, 0)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
