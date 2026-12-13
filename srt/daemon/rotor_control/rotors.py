"""rotors.py

Module for Managing Different Motor Objects

"""
from enum import Enum

from .motors import NoMotor, Rot2Motor, H180Motor, PushRodMotor
from .indi_motor import INDIMotor


def angle_within_range(angle, limits):
    lower_limit, upper_limit = limits
    if lower_limit <= upper_limit:
        return lower_limit <= angle <= upper_limit
    else:
        return not lower_limit < angle < upper_limit


class RotorType(Enum):
    """
    Enum Class for the Different Types of
    """

    NONE = "NONE"
    ROT2 = "ALFASPID"
    H180 = "H180MOUNT"
    PUSH_ROD = "PUSHROD"
    INDI = "INDI"


class Rotor:
    """
    Class for Controlling Any Rotor Motor Through a Common Interface

    See Also
    --------
    motors.py
    indi_motor.py
    """

    def __init__(self, motor_type, port, baudrate, az_limits, el_limits,
                 indi_config=None):
        """Initializes the Rotor with its Motor Object

        Parameters
        ----------
        motor_type : RotorType
            String enum Identifying the Type of Motor
        port : str
            Serial port (for serial motors) or "host:port" (for INDI)
        baudrate : int
            Baudrate for serial motors; ignored for INDI.
        az_limits : (float, float)
            Tuple of Lower and Upper Azimuth Limits
        el_limits : (float, float)
            Tuple of Lower and Upper Elevation Limits
        indi_config : dict, optional
            INDI-specific configuration (required when motor_type is INDI).
        """
        if motor_type == RotorType.NONE or motor_type == RotorType.NONE.value:
            self.motor = NoMotor(port, baudrate, az_limits, el_limits)
        elif motor_type == RotorType.ROT2 or motor_type == RotorType.ROT2.value:
            self.motor = Rot2Motor(port, baudrate, az_limits, el_limits)
        elif motor_type == RotorType.H180 or motor_type == RotorType.H180.value:
            self.motor = H180Motor(port, baudrate, az_limits, el_limits)
        elif motor_type == RotorType.PUSH_ROD == RotorType.PUSH_ROD.value:
            self.motor = PushRodMotor(port, baudrate, az_limits, el_limits)
        elif motor_type == RotorType.INDI or motor_type == RotorType.INDI.value:
            if indi_config is None:
                raise ValueError(
                    "indi_config is required for INDI motor type. "
                    "Add an indi_config.yaml to your configuration directory."
                )
            self.motor = INDIMotor(port, baudrate, az_limits, el_limits, indi_config)
        else:
            raise ValueError("Not a known motor type")

        self.az_limits = az_limits
        self.el_limits = el_limits

    def get_azimuth_elevation(self):
        """Latest Known Azimuth and Elevation

        Returns
        -------
        (float, float)
            Azimuth and Elevation Coordinate as a Tuple of Floats
        """
        return self.motor.status()

    def set_azimuth_elevation(self, az, el):
        """Sets the Azimuth and Elevation of the Motor

        Parameters
        ----------
        az : float
            Azimuth Coordinate to Point At
        el : float
            Elevation Coordinate to Point At

        Returns
        -------
        None
        """
        if self.angles_within_bounds(az, el):
            self.motor.point(az, el)
        else:
            raise ValueError("Angle Not Within Bounds")

    def angles_within_bounds(self, az, el):
        return angle_within_range(az, self.az_limits) and angle_within_range(
            el, self.el_limits
        )

    def set_tracking(self, track):
        """Track the target (True) or stop on arrival (False), if the motor can."""
        if hasattr(self.motor, "set_tracking"):
            self.motor.set_tracking(track)

    def park(self):
        """Ask the motor to park itself, if it can.

        Returns
        -------
        bool
            True if a park command was sent, False if the motor has no park
            function (the caller then slews to the stow position instead).
        """
        if hasattr(self.motor, "park"):
            return self.motor.park()
        return False

    def is_busy(self):
        """True while a motor that reports its state is still moving to its target."""
        if hasattr(self.motor, "is_busy"):
            return self.motor.is_busy()
        return False

    def park_complete(self):
        """True once a motor with a park function has reached its park position."""
        if hasattr(self.motor, "park_complete"):
            return self.motor.park_complete()
        return True

    def get_indi_status(self):
        """Return INDI diagnostics if the motor is an INDIMotor, else None."""
        if hasattr(self.motor, "get_indi_status"):
            return self.motor.get_indi_status()
        return None
