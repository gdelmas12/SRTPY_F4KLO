"""indi_motor.py

Motor driver for antennas controlled via the INDI protocol (indiclient).

"""
try:
    from indiclient.indiclient import indiclient as IndiClient
    HAS_INDICLIENT = True
except ImportError:
    HAS_INDICLIENT = False

from threading import Lock, Thread
from time import sleep, time

from astropy.coordinates import SkyCoord, EarthLocation, AltAz, FK5
from astropy.time import Time
import astropy.units as u

from .motors import Motor

_DEFAULT_POLL_INTERVAL = 0.3
_DEFAULT_PARK_PROPERTY = "TELESCOPE_PARK"
_DEFAULT_COORD_SET_PROPERTY = "ON_COORD_SET"
_DEFAULT_POWER_PROPERTY = "Puissance"
_DEFAULT_POWER_ON_ELEMENT = "Puissance On"
_UNPARK_TIMEOUT = 10.0  # secondes pour voir PARK passer à Off après UNPARK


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
        # Propriété INDI de parking (switch PARK/UNPARK). Mettre park_property: ""
        # dans indi_config.yaml pour un appareil sans parking.
        self._park_prop = indi_config.get("park_property", _DEFAULT_PARK_PROPERTY)
        # Comportement à l'arrivée d'un Goto (switch TRACK / SLEW). Mettre
        # coord_set_property: "" pour un appareil sans cette propriété.
        self._coord_set_prop = indi_config.get(
            "coord_set_property", _DEFAULT_COORD_SET_PROPERTY
        )
        self._track = True
        # Interrupteur de puissance moteur (pilote F4KLO : « Puissance »,
        # élément « Puissance On »). Mettre power_property: "" s'il n'y en a pas.
        self._power_prop = indi_config.get("power_property", _DEFAULT_POWER_PROPERTY)
        self._power_on_elem = indi_config.get("power_on_element", _DEFAULT_POWER_ON_ELEMENT)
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
        # Protège le cache d'indiclient entre le fil de lecture (qui y applique
        # les mises à jour du serveur) et les envois (voir _send_values).
        self._cache_lock = Lock()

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
                with self._cache_lock:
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

    def _park_vector(self):
        """Return the cached park switch vector, or None (non-blocking)."""
        if not self._park_prop:
            return None
        return self._client._get_vector(self._device, self._park_prop)

    def is_parked(self):
        """Return True/False from the PARK switch, or None if there is no park property."""
        vec = self._park_vector()
        if vec is None:
            return None
        try:
            return bool(vec.get_element("PARK").get_active())
        except Exception:
            return None

    def _send_values(self, vec, values):
        """Send new element values without leaving them in indiclient's cache.

        indiclient sends a vector by first writing the new values into its
        cached copy.  If the command is then refused (e.g. by the indiserver
        lock) or not yet executed, nothing comes back from the server and the
        cache keeps showing the request as if it were the device state: a
        refused UNPARK looked done, a refused Goto made the antenna look on
        target.  The previous values are put back right after sending, so the
        cache only changes with what the device actually reports.

        ``values`` maps element names to a bool (switch) or a float (number).
        """
        with self._cache_lock:
            before = {e.getName(): e._value for e in vec.elements}
            for element in vec.elements:
                value = values.get(element.getName())
                if isinstance(value, bool):
                    element.set_active(value)
                elif value is not None:
                    element.set_float(value)
            self._client.send_vector(vec)
            for element in vec.elements:
                element._value = before[element.getName()]

    def _send_switch(self, vec, on_name):
        """Send a one-of-many switch vector with only ``on_name`` On."""
        self._send_values(vec, {e.getName(): e.getName() == on_name for e in vec.elements})

    def _send_park(self, park):
        vec = self._park_vector()
        if vec is None:
            return False
        self._send_switch(vec, "PARK" if park else "UNPARK")
        return True

    def park(self):
        """Send PARK to the INDI device.

        Returns False if the device has no park property (caller then falls
        back to a plain slew to the stow position).
        """
        if self.is_parked() is None:
            return False
        print("[INDIMotor] envoi PARK")
        return self._send_park(True)

    def is_busy(self):
        """True while the device reports the coordinates as Busy (slewing)."""
        return self._get_coord_state() == "Busy"

    def park_complete(self):
        """True once PARK is On and the coordinates are no longer Busy."""
        return bool(self.is_parked()) and self._get_coord_state() != "Busy"

    def set_tracking(self, track):
        """Choose what the device does once the next Goto reaches its target.

        ``track=True``  : TRACK, the driver follows the sky position (object
        tracking).  ``track=False`` : SLEW, the motors stop on arrival and the
        antenna stays on a fixed azimuth/elevation (transit / drift scan), as
        the ``azel`` command does on an az/el mounted SRT.

        The choice is sent by point(), just before the coordinates.
        """
        self._track = bool(track)

    def _send_coord_set(self):
        """Send TRACK or SLEW before a Goto.

        Sent before EVERY Goto, even if the switch already shows the wanted
        value: the F4KLO driver's Park() turns tracking back on without
        changing the displayed switch, and it always honours a repeated
        request.  No-op if the device has no such property.
        """
        if not self._coord_set_prop:
            return
        vec = self._client._get_vector(self._device, self._coord_set_prop)
        if vec is None:
            return
        wanted = "TRACK" if self._track else "SLEW"
        if wanted not in [element.getName() for element in vec.elements]:
            return
        print(f"[INDIMotor] {self._coord_set_prop} -> {wanted}")
        self._send_switch(vec, wanted)

    def _power_on_if_needed(self):
        """Switch the motor power on before a Goto, if the device has a power switch.

        The F4KLO driver cuts the motor power when the antenna reaches its
        park position and after COUPURE_AUTO minutes without movement (for
        example during a transit), so it is checked before every Goto.
        """
        if not self._power_prop:
            return
        vec = self._client._get_vector(self._device, self._power_prop)
        if vec is None:
            return
        try:
            if vec.get_element(self._power_on_elem).get_active():
                return
        except Exception:
            return
        print(f"[INDIMotor] {self._power_prop} -> {self._power_on_elem}")
        self._send_switch(vec, self._power_on_elem)

    def _unpark_if_needed(self):
        """Unpark the device before a pointing command.

        INDI telescope drivers ignore motion commands while parked (the
        client only gets a message), so without this a point() sent to a
        parked antenna would never move it.  The UNPARK goes through this
        same connection, so the IP lock of the F4KLO indiserver accepts it.
        """
        if not self.is_parked():
            return
        print("[INDIMotor] antenne au parking : envoi UNPARK avant le pointage")
        self._send_park(False)
        deadline = time() + _UNPARK_TIMEOUT
        while time() < deadline:
            sleep(0.2)
            if self.is_parked() is False:
                return
        raise RuntimeError(
            "UNPARK sans effet après "
            f"{_UNPARK_TIMEOUT:.0f} s (antenne tenue par un autre poste ?)"
        )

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
        # Séquence attendue par le pilote F4KLO : UnPark, Puissance On,
        # SLEW ou TRACK, puis Goto.
        self._unpark_if_needed()
        self._power_on_if_needed()
        self._send_coord_set()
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
            self._send_values(vector, {self._az_elem: val_a, self._el_elem: val_b})
        else:
            for prop, elem, val in ((self._az_prop, self._az_elem, val_a),
                                    (self._el_prop, self._el_elem, val_b)):
                vector = self._client.get_vector(self._device, prop)
                if vector is None:
                    raise RuntimeError(f"propriété INDI {prop!r} absente sur {self._device!r}")
                self._send_values(vector, {elem: val})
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
