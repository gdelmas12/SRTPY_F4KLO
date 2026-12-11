"""indi_motor.py

Motor driver for antennas controlled via the INDI protocol (indiclient).

"""
try:
    from indiclient.indiclient import indiclient as IndiClient
    HAS_INDICLIENT = True
except ImportError:
    HAS_INDICLIENT = False

from threading import Thread
from time import sleep

from astropy.coordinates import SkyCoord, EarthLocation, AltAz, FK5
from astropy.time import Time
import astropy.units as u

from .motors import Motor

_DEFAULT_POLL_INTERVAL = 0.3


class INDIMotor(Motor):
    """Controls an antenna via an INDI server using the indiclient library.

    The INDI server address is encoded in `port` as "host:port".
    All INDI-specific parameters (device name, property names) come from
    the indi_config dict loaded from indi_config.yaml.

    Position is read from the INDI server at a configurable interval
    (``poll_interval`` in indi_config.yaml, default 1 s) by a background
    thread.  ``status()`` returns the cached value immediately without
    any network call.

    See Also
    --------
    https://github.com/MMTObservatory/indiclient
    https://indilib.org/
    """

    def __init__(self, port, baudrate, az_limits, el_limits, indi_config):
        """Initializer for INDIMotor.

        Parameters
        ----------
        port : str
            INDI server address as "host:port" (e.g. "localhost:7624")
        baudrate : int
            Not used; kept for interface compatibility.
        az_limits : (float, float)
            Tuple of lower and upper azimuth limits.
        el_limits : (float, float)
            Tuple of lower and upper elevation limits.
        indi_config : dict
            INDI-specific configuration loaded from indi_config.yaml.
            Optional key ``poll_interval`` (float, seconds) controls how
            often the position is fetched from the INDI server.
        """
        if not HAS_INDICLIENT:
            raise ImportError(
                "Package 'indiclient' is required for INDI motor support. "
                "Install it with: pip install indiclient"
            )
        super().__init__(port, baudrate, az_limits, el_limits)

        host, indi_port = self._parse_address(port)
        self._client = IndiClient(host, indi_port)
        self._device = indi_config["device"]
        self._az_prop = indi_config["az_property"]
        self._az_elem = indi_config["az_element"]
        self._el_prop = indi_config["el_property"]
        self._el_elem = indi_config["el_element"]
        self._poll_interval = float(
            indi_config.get("poll_interval", _DEFAULT_POLL_INTERVAL)
        )
        self._coordinate_system = indi_config.get("coordinate_system", "horizontal").lower()
        if self._coordinate_system == "equatorial":
            if "latitude" not in indi_config or "longitude" not in indi_config:
                raise ValueError(
                    "indi_config.yaml: 'latitude' et 'longitude' sont requis "
                    "quand coordinate_system est 'equatorial'."
                )
            self._location = EarthLocation(
                lat=float(indi_config["latitude"]) * u.deg,
                lon=float(indi_config["longitude"]) * u.deg,
            )
        else:
            self._location = None

        self._az = az_limits[0]
        self._el = el_limits[0]
        self._raw_val_a = None  # valeur brute INDI (RA en h ou Az en °)
        self._raw_val_b = None  # valeur brute INDI (Dec en ° ou El en °)
        self._address = port
        self._last_poll_time = None
        self._last_poll_ok = False
        self._last_error = ""

        self._init_position()

        self._poll_thread = Thread(target=self._poll_loop, daemon=True, name="INDIMotor-poll")
        self._poll_thread.start()
        print(f"[INDIMotor] polling démarré (intervalle={self._poll_interval}s)")

    def _init_position(self):
        """Read initial position from INDI server at startup (blocking)."""
        print("[INDIMotor] lecture de la position initiale…")
        sleep(1.0)  # let indiclient receive initial property definitions
        val_a = self._client.get_float(self._device, self._az_prop, self._az_elem)
        val_b = self._client.get_float(self._device, self._el_prop, self._el_elem)
        if val_a is not None and val_b is not None:
            self._raw_val_a = float(val_a)
            self._raw_val_b = float(val_b)
            if self._coordinate_system == "equatorial":
                self._az, self._el = self._equatorial_to_altaz(float(val_a), float(val_b))
            else:
                self._az, self._el = float(val_a), float(val_b)
            self._last_poll_ok = True
            import time as _t
            self._last_poll_time = _t.time()
            print(f"[INDIMotor] position initiale : Az={self._az:.2f}°  El={self._el:.2f}°")
        else:
            print(f"[INDIMotor] position initiale indisponible — "
                  f"valeur par défaut Az={self._az}°  El={self._el}°")

    def _equatorial_to_altaz(self, ra_hours, dec_deg):
        """Convert RA/Dec (epoch-of-date, hours/degrees) to Az/El (degrees).

        Uses FK5 equinox=now to match INDI's EQUATORIAL_EOD_COORD convention.
        """
        t = Time.now()
        coord = SkyCoord(
            ra=ra_hours * u.hourangle,
            dec=dec_deg * u.deg,
            frame=FK5(equinox=t),
        )
        altaz = coord.transform_to(AltAz(obstime=t, location=self._location))
        return float(altaz.az.deg), float(altaz.alt.deg)

    def _altaz_to_equatorial(self, az_deg, el_deg):
        """Convert Az/El (degrees) to RA/Dec epoch-of-date (hours, degrees).

        Inverse of _equatorial_to_altaz, used by point() when sending commands.
        """
        t = Time.now()
        altaz = SkyCoord(
            az=az_deg * u.deg,
            alt=el_deg * u.deg,
            frame=AltAz(obstime=t, location=self._location),
        )
        eod = altaz.transform_to(FK5(equinox=t))
        return float(eod.ra.hour), float(eod.dec.deg)

    def _poll_loop(self):
        """Background thread: reads position from INDI at regular intervals."""
        while True:
            try:
                # Le thread récepteur d'indiclient empile les trames reçues dans
                # receive_vector_queue ; get_float lit indivectors.list, qui n'est
                # mis à jour que par process_receive_vector_queue(). get_vector ne
                # draine cette file que si le vecteur est absent de la liste — donc
                # sans cet appel, dès le 2e polling on relit la position figée du
                # 1er. On draine explicitement la file à chaque cycle.
                self._client.process_receive_vector_queue()
                val_a = self._client.get_float(self._device, self._az_prop, self._az_elem)
                val_b = self._client.get_float(self._device, self._el_prop, self._el_elem)
                if val_a is None or val_b is None:
                    # get_float returns None (not an exception) when the INDI property
                    # is unknown or hasn't been received yet — don't overwrite last
                    # valid position.
                    self._last_poll_ok = False
                    self._last_error = (
                        f"get_float returned None — vérifier device={self._device!r}, "
                        f"az_property={self._az_prop!r}/{self._az_elem!r}, "
                        f"el_property={self._el_prop!r}/{self._el_elem!r}"
                    )
                    print(f"[INDIMotor] {self._last_error}")
                else:
                    self._raw_val_a = float(val_a)
                    self._raw_val_b = float(val_b)
                    if self._coordinate_system == "equatorial":
                        az, el = self._equatorial_to_altaz(float(val_a), float(val_b))
                    else:
                        az, el = float(val_a), float(val_b)
                    self._az = az
                    self._el = el
                    self._last_poll_ok = True
                    self._last_error = ""
            except Exception as exc:
                self._last_poll_ok = False
                self._last_error = str(exc)
                print(f"[INDIMotor] lecture position échouée : {exc}")
            self._last_poll_time = __import__("time").time()
            sleep(self._poll_interval)

    def _get_coord_state(self):
        """Return the current INDI state of the coordinate property.

        Returns one of "Idle", "Ok", "Busy", "Alert", or "Unknown".
        Uses _get_vector (non-blocking) so it never hangs.
        """
        try:
            vec = self._client._get_vector(self._device, self._az_prop)
            if vec is None:
                return "Unknown"
            return vec.get_light()._value
        except Exception:
            return "Unknown"

    def get_indi_status(self):
        """Return a dict with INDI connection diagnostics for the dashboard.

        Returns
        -------
        dict
            Keys: address, device, poll_interval, last_poll_time, last_poll_ok,
                  coord_state, last_raw, last_azel, last_error
        """
        return {
            "address": self._address,
            "device": self._device,
            "coordinate_system": self._coordinate_system,
            "poll_interval": self._poll_interval,
            "last_poll_time": self._last_poll_time,
            "last_poll_ok": self._last_poll_ok,
            "coord_state": self._get_coord_state(),
            "last_raw": (self._raw_val_a, self._raw_val_b),
            "last_azel": (self._az, self._el),
            "last_error": self._last_error,
        }

    @staticmethod
    def _parse_address(address):
        """Splits "host:port" into (host, int(port))."""
        if ":" in address:
            host, port_str = address.rsplit(":", 1)
            return host, int(port_str)
        return address, 7624

    def point(self, az, el):
        """Send an azimuth/elevation command to the INDI device.

        When coordinate_system is 'equatorial', the Az/El target is converted
        to RA/Dec (epoch-of-date) before being sent to the INDI server.

        Parameters
        ----------
        az : float
            Target azimuth in degrees.
        el : float
            Target elevation in degrees.
        """
        if self._coordinate_system == "equatorial":
            val_a, val_b = self._altaz_to_equatorial(az, el)
            print(f"[INDIMotor] point(az={az:.2f}°, el={el:.2f}°) "
                  f"→ RA={val_a:.4f}h Dec={val_b:.4f}° (EOD)")
        else:
            val_a, val_b = az, el
            print(f"[INDIMotor] point(az={az:.2f}°, el={el:.2f}°)")

        if self._az_prop == self._el_prop:
            # Les deux éléments sont dans le même vecteur (EQUATORIAL_EOD_COORD,
            # HORIZONTAL_COORD…) : les régler tous les deux puis envoyer le vecteur
            # UNE seule fois. Deux set_and_send_float successifs envoient chacun le
            # vecteur complet : le premier part avec le nouvel élément A et l'ancien
            # élément B, ce qui déclenche un premier Goto vers une cible fausse.
            vector = self._client.get_vector(self._device, self._az_prop)
            if vector is None:
                raise RuntimeError(
                    f"propriété INDI {self._az_prop!r} absente sur {self._device!r}"
                )
            vector.get_element(self._az_elem).set_float(val_a)
            vector.get_element(self._el_elem).set_float(val_b)
            self._client.send_vector(vector)
        else:
            self._client.set_and_send_float(self._device, self._az_prop, self._az_elem, val_a)
            self._client.set_and_send_float(self._device, self._el_prop, self._el_elem, val_b)
        # Do not update _az/_el here — the poll thread will read the actual
        # position from the INDI server, avoiding a false "on target" state.

    def status(self):
        """Return the last position read by the polling thread.

        Returns
        -------
        (float, float)
            Current azimuth and elevation in degrees.
        """
        return self._az, self._el
