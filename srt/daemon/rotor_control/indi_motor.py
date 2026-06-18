"""indi_motor.py

Motor driver for antennas controlled via the INDI protocol (indiclient).

"""
try:
    from indiclient.indiclient import indiclient as IndiClient
    HAS_INDICLIENT = True
except ImportError:
    HAS_INDICLIENT = False

from .motors import Motor


class INDIMotor(Motor):
    """Controls an antenna via an INDI server using the indiclient library.

    The INDI server address is encoded in `port` as "host:port".
    All INDI-specific parameters (device name, property names) come from
    the indi_config dict loaded from indi_config.yaml.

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
        # Last known position — initialised to lower limits
        self._az = az_limits[0]
        self._el = el_limits[0]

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
        self._client.set_and_send_float(
            self._device, self._az_prop, self._az_elem, az
        )
        self._client.set_and_send_float(
            self._device, self._el_prop, self._el_elem, el
        )
        self._az = az
        self._el = el

    def status(self):
        """Read the current azimuth/elevation from the INDI device.

        Falls back to the last commanded position if the read fails.

        Returns
        -------
        (float, float)
            Current azimuth and elevation in degrees.
        """
        try:
            az = self._client.get_float(
                self._device, self._az_prop, self._az_elem
            )
            el = self._client.get_float(
                self._device, self._el_prop, self._el_elem
            )
            self._az = az
            self._el = el
        except Exception as exc:
            print(f"[INDIMotor] status read failed, using last position: {exc}")
        return self._az, self._el
