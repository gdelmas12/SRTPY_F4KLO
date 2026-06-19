"""test_indi.py

Script de diagnostic pour le serveur INDI.

Étape 1 — énumère tous les devices, propriétés et éléments disponibles
           sur le serveur (connexion socket brute, sans dépendance).
Étape 2 — si indiclient est installé et qu'un indi_config.yaml est trouvé,
           vérifie que les noms configurés existent et lit la position.
Étape 3 — lance le polling INDIMotor pendant quelques secondes et affiche
           les valeurs lues.

Usage
-----
    python scripts/test_indi.py
    python scripts/test_indi.py --config_dir /home/gdelmas/Observatoire/
    python scripts/test_indi.py --host localhost --port 7624
"""

import argparse
import re
import socket
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Étape 1 : énumération des propriétés via socket brute
# ---------------------------------------------------------------------------

def enumerate_indi(host, port, timeout=5.0):
    """Retourne {device: {property: {element: valeur}}} via socket brute."""
    try:
        s = socket.socket()
        s.connect((host, port))
    except OSError as e:
        print(f"[ERREUR] Impossible de se connecter à {host}:{port} — {e}")
        sys.exit(1)

    s.send(b'<getProperties version="1.7"/>\n')
    s.settimeout(1.0)
    data = b""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            data += s.recv(65536)
        except socket.timeout:
            pass
    s.close()

    text = data.decode("utf-8", errors="replace")

    # Extraire tous les blocs defNumberVector
    result = {}
    for block in re.finditer(
        r'<defNumberVector\s([^>]+)>(.*?)</defNumberVector>',
        text, re.DOTALL
    ):
        attrs = block.group(1)
        body  = block.group(2)
        device = re.search(r'device="([^"]+)"', attrs)
        prop   = re.search(r'name="([^"]+)"',   attrs)
        if not device or not prop:
            continue
        device, prop = device.group(1), prop.group(1)
        elements = {}
        for elem in re.finditer(
            r'<defNumber\s[^>]*name="([^"]+)"[^>]*>\s*([\d.\-eE+]+)',
            body
        ):
            elements[elem.group(1)] = float(elem.group(2))
        result.setdefault(device, {})[prop] = elements

    return result


def print_enumeration(devices):
    if not devices:
        print("  (aucune propriété numérique trouvée)")
        return
    for dev, props in sorted(devices.items()):
        print(f"\n  Device : {dev!r}")
        for prop, elems in sorted(props.items()):
            print(f"    Propriété : {prop!r}")
            for elem, val in sorted(elems.items()):
                print(f"      {elem} = {val}")


# ---------------------------------------------------------------------------
# Étape 2 : vérification de la config et lecture via indiclient
# ---------------------------------------------------------------------------

def check_config(cfg, devices):
    """Vérifie que device/property/element de la config existent."""
    device   = cfg["device"]
    az_prop  = cfg["az_property"]
    az_elem  = cfg["az_element"]
    el_prop  = cfg["el_property"]
    el_elem  = cfg["el_element"]

    ok = True
    if device not in devices:
        print(f"  [ERREUR] device={device!r} introuvable sur le serveur.")
        print(f"           Devices disponibles : {list(devices.keys())}")
        ok = False
    else:
        for prop_key, elem_key, label in [
            (az_prop, az_elem, "az"),
            (el_prop, el_elem, "el"),
        ]:
            if prop_key not in devices[device]:
                print(f"  [ERREUR] {label}_property={prop_key!r} introuvable "
                      f"pour device={device!r}.")
                print(f"           Propriétés disponibles : "
                      f"{list(devices[device].keys())}")
                ok = False
            elif elem_key not in devices[device][prop_key]:
                print(f"  [ERREUR] {label}_element={elem_key!r} introuvable "
                      f"dans la propriété {prop_key!r}.")
                print(f"           Éléments disponibles : "
                      f"{list(devices[device][prop_key].keys())}")
                ok = False
            else:
                val = devices[device][prop_key][elem_key]
                print(f"  [OK] {label} → {device!r}/{prop_key!r}/{elem_key!r} = {val}")
    return ok


def test_indiclient(cfg, host, port, n_reads=5, interval=1.0):
    """Lit la position via indiclient (comme INDIMotor le fait)."""
    try:
        from indiclient.indiclient import indiclient as IndiClient
    except ImportError:
        print("  indiclient non installé — étape ignorée.")
        return

    client = IndiClient(host, port)
    time.sleep(1.0)  # laisser le client recevoir les propriétés initiales

    device      = cfg["device"]
    az_prop     = cfg["az_property"]
    az_elem     = cfg["az_element"]
    el_prop     = cfg["el_property"]
    el_elem     = cfg["el_element"]
    coord_sys   = cfg.get("coordinate_system", "horizontal").lower()

    if coord_sys == "equatorial":
        label_a, label_b = "RA (h)", "Dec (°)"
    else:
        label_a, label_b = "Az (°)", "El (°)"

    print(f"  Système de coordonnées : {coord_sys!r}")
    print(f"  Lecture de {n_reads} valeurs brutes (intervalle {interval}s) :")
    for i in range(n_reads):
        val_a = client.get_float(device, az_prop, az_elem)
        val_b = client.get_float(device, el_prop, el_elem)
        ts = time.strftime("%H:%M:%S")
        if val_a is None or val_b is None:
            print(f"  [{ts}] #{i+1} → get_float a retourné None "
                  "(propriété inconnue ou timeout)")
        else:
            print(f"  [{ts}] #{i+1} → {label_a}={val_a:.4f}  {label_b}={val_b:.4f}")
        time.sleep(interval)


# ---------------------------------------------------------------------------
# Étape 3 : test du polling INDIMotor
# ---------------------------------------------------------------------------

def test_polling(cfg, host, port, duration=6.0):
    """Instancie INDIMotor et observe les valeurs retournées par status()."""
    sys.path.insert(0, str(Path(__file__).parent.parent))
    try:
        from srt.daemon.rotor_control.indi_motor import INDIMotor
    except ImportError as e:
        print(f"  Impossible d'importer INDIMotor : {e}")
        return

    indi_cfg = dict(cfg)
    motor = INDIMotor(
        port=f"{host}:{port}",
        baudrate=0,
        az_limits=(0.0, 360.0),
        el_limits=(-90.0, 90.0),
        indi_config=indi_cfg,
    )

    interval = cfg.get("poll_interval", 1.0)
    steps = max(3, int(duration / interval))
    print(f"  Polling toutes les {interval}s — {steps} lectures :")
    for i in range(steps):
        time.sleep(interval)
        az, el = motor.status()
        s = motor.get_indi_status()
        ok_str = "OK" if s["last_poll_ok"] else "ERR"
        err    = f" — {s['last_error']}" if s["last_error"] else ""
        print(f"  #{i+1} [{ok_str}] Az={az}  El={el}{err}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Diagnostic INDI : liste les propriétés et teste la lecture de position."
    )
    parser.add_argument("--config_dir", default=None,
                        help="Dossier de config contenant indi_config.yaml")
    parser.add_argument("--host", default=None,
                        help="Adresse du serveur INDI (prioritaire sur config)")
    parser.add_argument("--port", type=int, default=None,
                        help="Port du serveur INDI (prioritaire sur config)")
    parser.add_argument("--timeout", type=float, default=5.0,
                        help="Durée d'écoute pour l'énumération (secondes, défaut 5)")
    args = parser.parse_args()

    # --- Chargement de la config ---
    cfg = {}
    config_dir = Path(args.config_dir) if args.config_dir else None

    if config_dir is None:
        # cherche à côté du script
        candidate = Path(__file__).parent.parent / "config" / "indi_config.yaml"
        if candidate.is_file():
            config_dir = candidate.parent

    if config_dir is not None:
        indi_path = config_dir / "indi_config.yaml"
        if indi_path.is_file():
            import yaml
            with open(indi_path) as f:
                cfg = yaml.safe_load(f)
            print(f"Config chargée : {indi_path}")
        else:
            print(f"[AVERTISSEMENT] {indi_path} introuvable.")

    host = args.host or cfg.get("host", "localhost")
    port = args.port or cfg.get("port", 7624)

    # --- Étape 1 : énumération ---
    print(f"\n{'='*60}")
    print(f"ÉTAPE 1 — Propriétés numériques sur {host}:{port}")
    print(f"{'='*60}")
    devices = enumerate_indi(host, port, timeout=args.timeout)
    print_enumeration(devices)

    # --- Étape 2 : vérification config + indiclient ---
    if cfg.get("device"):
        print(f"\n{'='*60}")
        print("ÉTAPE 2 — Vérification de indi_config.yaml")
        print(f"{'='*60}")
        config_ok = check_config(cfg, devices)

        if config_ok:
            print(f"\n{'='*60}")
            print("ÉTAPE 2b — Lecture via indiclient.get_float()")
            print(f"{'='*60}")
            test_indiclient(cfg, host, port)

            print(f"\n{'='*60}")
            print("ÉTAPE 3 — Polling INDIMotor")
            print(f"{'='*60}")
            test_polling(cfg, host, port)
        else:
            print("\n  Config invalide — corrige indi_config.yaml avant de continuer.")
    else:
        print("\n  Pas de indi_config.yaml valide — seule l'énumération a été effectuée.")
        print("  Lance avec --config_dir pour tester la lecture de position.")

    print()


if __name__ == "__main__":
    main()
