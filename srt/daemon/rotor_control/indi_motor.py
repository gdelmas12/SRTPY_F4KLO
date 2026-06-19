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

from .motors import Motor

_DEFAULT_POLL_INTERVAL = 1.0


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

        # Last known position — initialised to lower limits
        self._az = az_limits[0]
        self._el = el_limits[0]
        self._address = port
        self._last_poll_time = None
        self._last_poll_ok = False
        self._last_error = ""

        self._poll_thread = Thread(target=self._poll_loop, daemon=True, name="INDIMotor-poll")
        self._poll_thread.start()
        print(f"[INDIMotor] polling démarré (intervalle={self._poll_interval}s)")

    def _poll_loop(self):
        """Background thread: reads position from INDI at regular intervals."""
        while True:
            try:
                az = self._client.get_float(self._device, self._az_prop, self._az_elem)
                el = self._client.get_float(self._device, self._el_prop, self._el_elem)
                if az is None or el is None:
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
                    self._az = float(az)
                    self._el = float(el)
                    self._last_poll_ok = True
                    self._last_error = ""
            except Exception as exc:
                self._last_poll_ok = False
                self._last_error = str(exc)
                print(f"[INDIMotor] lecture position échouée : {exc}")
            self._last_poll_time = __import__("time").time()
            sleep(self._poll_interval)

    def get_indi_status(self):
        """Return a dict with INDI connection diagnostics for the dashboard.

        Returns
        -------
        dict
            Keys: address, device, poll_interval, last_poll_time, last_poll_ok,
                  last_azel, last_error
        """
        return {
            "address": self._address,
            "device": self._device,
            "poll_interval": self._poll_interval,
            "last_poll_time": self._last_poll_time,
            "last_poll_ok": self._last_poll_ok,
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

        Parameters
        ----------
        az : float
            Target azimuth in degrees.
        el : float
            Target elevation in degrees.
        """
        print(f"[INDIMotor] point({az:.2f}, {el:.2f}) → {self._device} "
              f"az={self._az_prop}/{self._az_elem} el={self._el_prop}/{self._el_elem}")
        self._client.set_and_send_float(
            self._device, self._az_prop, self._az_elem, az
        )
        self._client.set_and_send_float(
            self._device, self._el_prop, self._el_elem, el
        )
        print(f"[INDIMotor] commandes envoyées (az={az:.2f}°, el={el:.2f}°)")
        self._az = az
        self._el = el

    def status(self):
        """Return the last position read by the polling thread.

        Returns
        -------
        (float, float)
            Current azimuth and elevation in degrees.
        """
        return self._az, self._el
