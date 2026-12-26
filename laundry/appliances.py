"""Appliance class hierarchy.

    LaundryAppliance          (base class: shared data + status rules)
    ├── WashingMachine        (overrides calculate_cycle_duration)
    └── DryerMachine          (overrides calculate_cycle_duration)

OOP ideas shown in this module
------------------------------
* Inheritance  : both subclasses reuse ALL the status logic of the base class.
* Overriding   : each subclass has its own calculate_cycle_duration(),
                 get_description(), to_dict() and from_dict().
* Polymorphism : other modules call appliance.calculate_cycle_duration(...)
                 without knowing (or checking) which subclass they have.
* Encapsulation: attributes are "private" (leading underscore). The status can
                 only change through methods that enforce the allowed
                 transitions, e.g. a machine under maintenance cannot start.

Allowed status transitions
--------------------------
    Available --mark_reserved()--> Reserved --start_cycle()--> In Use
    Reserved  --release()--------> Available
    Available --start_cycle()----> In Use        (booking that starts right now)
    In Use    --finish_cycle()---> Available
    Available/Reserved --set_maintenance(True)--> Under Maintenance
    Under Maintenance  --set_maintenance(False)-> Available
"""
import math

from .exceptions import LaundryError, error


class ApplianceStatus:
    """The four allowed status values (avoids typing 'magic strings')."""
    AVAILABLE = "Available"
    RESERVED = "Reserved"
    IN_USE = "In Use"
    MAINTENANCE = "Under Maintenance"
    ALL = (AVAILABLE, RESERVED, IN_USE, MAINTENANCE)


def round_up_to_5(minutes):
    """Round a duration UP to the next multiple of 5 minutes (61.9 -> 65).

    Rounding up means the system never promises a machine earlier than it is
    really free. round(..., 2) first removes tiny floating-point errors
    (45.000000001 must stay 45 and not become 50).
    """
    return int(math.ceil(round(minutes, 2) / 5) * 5)


class LaundryAppliance:
    """Base class for every machine in the laundry room.

    It stores the data and status rules shared by all machines. It does NOT
    know how long a cycle takes: every subclass must override
    calculate_cycle_duration().
    """

    # Class attributes, replaced by each subclass.
    APPLIANCE_TYPE = "appliance"
    DISPLAY_NAME = "Laundry Appliance"
    PROGRAMS = {}  # program name -> base duration in minutes

    def __init__(self, appliance_id, name, capacity_kg, location="Laundry Room",
                 status=ApplianceStatus.AVAILABLE, current_reservation_id=None):
        appliance_id = str(appliance_id).strip()
        if not appliance_id:
            raise LaundryError("Appliance ID cannot be empty.")
        if float(capacity_kg) <= 0:
            raise LaundryError("Capacity must be a positive number of kilograms.")
        if status not in ApplianceStatus.ALL:
            raise LaundryError(f"Unknown appliance status: {status!r}.")

        self._appliance_id = appliance_id
        self._name = str(name).strip() or appliance_id
        self._capacity_kg = float(capacity_kg)
        self._location = location
        self._status = status
        self._current_reservation_id = current_reservation_id or None

    # ------------------------------------------------------------------
    # Read-only properties (encapsulation)
    # ------------------------------------------------------------------
    @property
    def appliance_id(self):
        return self._appliance_id

    @property
    def name(self):
        return self._name

    @property
    def capacity_kg(self):
        return self._capacity_kg

    @property
    def location(self):
        return self._location

    @property
    def status(self):
        return self._status

    @property
    def current_reservation_id(self):
        """ID of the reservation currently holding/using this machine (or None)."""
        return self._current_reservation_id

    @property
    def appliance_type(self):
        """'washer' or 'dryer' - comes from the subclass's class attribute."""
        return self.APPLIANCE_TYPE

    # ------------------------------------------------------------------
    # Programs and cycle durations
    # ------------------------------------------------------------------
    def get_programs(self):
        """Names of the programs this machine offers (from the subclass)."""
        return list(self.PROGRAMS)

    def get_base_duration(self, program):
        """Base duration of a program, with validation of the program name."""
        if program not in self.PROGRAMS:
            raise error("error.invalid_program", program=program, appliance=self._name,
                        programs=list(self.PROGRAMS))
        return self.PROGRAMS[program]

    def calculate_cycle_duration(self, program, heavy_load=False):
        """Return the cycle length in minutes. MUST be overridden."""
        raise NotImplementedError("Each appliance subclass must define its own cycle duration.")

    def get_description(self):
        """Short text for the dashboard cards (subclasses extend it)."""
        return f"{self.DISPLAY_NAME} · {self._capacity_kg:g} kg"

    # ------------------------------------------------------------------
    # Status queries
    # ------------------------------------------------------------------
    def is_available(self):
        return self._status == ApplianceStatus.AVAILABLE

    def is_in_use(self):
        return self._status == ApplianceStatus.IN_USE

    def is_under_maintenance(self):
        return self._status == ApplianceStatus.MAINTENANCE

    # ------------------------------------------------------------------
    # Status transitions (the ONLY way the status can change)
    # ------------------------------------------------------------------
    def mark_reserved(self, reservation_id):
        """An upcoming reservation is about to start: hold the machine."""
        if self._status != ApplianceStatus.AVAILABLE:
            raise error("error.cannot_reserve_status", appliance=self._name, status=self._status)
        self._status = ApplianceStatus.RESERVED
        self._current_reservation_id = reservation_id

    def release(self):
        """The holding reservation was cancelled (e.g. no-show): free the machine."""
        if self._status != ApplianceStatus.RESERVED:
            raise error("error.not_reserved", appliance=self._name)
        self._status = ApplianceStatus.AVAILABLE
        self._current_reservation_id = None

    def start_cycle(self, reservation_id):
        """Start washing/drying for the given reservation."""
        if self._status == ApplianceStatus.MAINTENANCE:
            raise error("error.machine_in_maintenance", appliance=self._name)
        if self._status == ApplianceStatus.IN_USE:
            raise error("error.already_running", appliance=self._name)
        if (self._status == ApplianceStatus.RESERVED
                and self._current_reservation_id != reservation_id):
            raise error("error.reserved_for_other", appliance=self._name)
        self._status = ApplianceStatus.IN_USE
        self._current_reservation_id = reservation_id

    def finish_cycle(self):
        """The cycle has ended: the machine becomes available again."""
        if self._status != ApplianceStatus.IN_USE:
            raise error("error.not_running_cycle", appliance=self._name)
        self._status = ApplianceStatus.AVAILABLE
        self._current_reservation_id = None

    def set_maintenance(self, under_maintenance):
        """Admin action: take the machine out of service or bring it back."""
        if under_maintenance:
            if self._status == ApplianceStatus.IN_USE:
                raise error("error.running_wait", appliance=self._name)
            self._status = ApplianceStatus.MAINTENANCE
            self._current_reservation_id = None
        else:
            if self._status != ApplianceStatus.MAINTENANCE:
                raise error("error.not_in_maintenance", appliance=self._name)
            self._status = ApplianceStatus.AVAILABLE

    # ------------------------------------------------------------------
    # Saving / loading (JSON)
    # ------------------------------------------------------------------
    def to_dict(self):
        """Data shared by all appliances. Subclasses add their own fields."""
        return {
            "appliance_id": self._appliance_id,
            "type": self.APPLIANCE_TYPE,
            "name": self._name,
            "capacity_kg": self._capacity_kg,
            "location": self._location,
            "status": self._status,
            "current_reservation_id": self._current_reservation_id,
        }

    @staticmethod
    def _common_fields(data):
        """Constructor arguments shared by all subclasses (used by from_dict)."""
        return {
            "appliance_id": data["appliance_id"],
            "name": data["name"],
            "capacity_kg": data["capacity_kg"],
            "location": data.get("location", "Laundry Room"),
            "status": data.get("status", ApplianceStatus.AVAILABLE),
            "current_reservation_id": data.get("current_reservation_id"),
        }

    def __str__(self):
        return f"{self._name} ({self._status})"

    def __repr__(self):
        return f"{type(self).__name__}(id={self._appliance_id!r}, status={self._status!r})"


class WashingMachine(LaundryAppliance):
    """A washing machine. Heavy loads need a fixed extra rinse."""

    APPLIANCE_TYPE = "washer"
    DISPLAY_NAME = "Washing Machine"
    PROGRAMS = {"Quick Wash": 30, "Delicate": 40, "Synthetics": 45, "Cotton": 60, "Eco": 75}
    HEAVY_LOAD_EXTRA_MINUTES = 10

    def __init__(self, appliance_id, name, capacity_kg=8.0, location="Laundry Room",
                 status=ApplianceStatus.AVAILABLE, current_reservation_id=None,
                 spin_speed_rpm=1200):
        # super() runs the base-class constructor: all shared validation is reused.
        super().__init__(appliance_id, name, capacity_kg, location, status, current_reservation_id)
        if int(spin_speed_rpm) <= 0:
            raise LaundryError("Spin speed must be positive.")
        self._spin_speed_rpm = int(spin_speed_rpm)

    @property
    def spin_speed_rpm(self):
        return self._spin_speed_rpm

    def calculate_cycle_duration(self, program, heavy_load=False):
        """OVERRIDE. Washer rule: base time + fixed 10 minutes for a heavy load."""
        minutes = self.get_base_duration(program)
        if heavy_load:
            minutes += self.HEAVY_LOAD_EXTRA_MINUTES
        return minutes

    def get_description(self):
        """OVERRIDE that EXTENDS the parent's text instead of replacing it."""
        return f"{super().get_description()} · {self._spin_speed_rpm} rpm"

    def to_dict(self):
        data = super().to_dict()
        data["spin_speed_rpm"] = self._spin_speed_rpm
        return data

    @classmethod
    def from_dict(cls, data):
        return cls(**cls._common_fields(data), spin_speed_rpm=data.get("spin_speed_rpm", 1200))


class DryerMachine(LaundryAppliance):
    """A tumble dryer. Duration scales with load size and the moisture sensor."""

    APPLIANCE_TYPE = "dryer"
    DISPLAY_NAME = "Dryer"
    PROGRAMS = {"High Heat": 45, "Normal Heat": 55, "Low Heat": 70}
    HEAVY_LOAD_FACTOR = 1.25   # heavy, wet loads take 25 % longer
    SENSOR_DRY_FACTOR = 0.90   # a moisture sensor stops 10 % earlier

    def __init__(self, appliance_id, name, capacity_kg=7.0, location="Laundry Room",
                 status=ApplianceStatus.AVAILABLE, current_reservation_id=None,
                 sensor_dry=True):
        super().__init__(appliance_id, name, capacity_kg, location, status, current_reservation_id)
        self._sensor_dry = bool(sensor_dry)

    @property
    def sensor_dry(self):
        return self._sensor_dry

    def calculate_cycle_duration(self, program, heavy_load=False):
        """OVERRIDE. Dryer rule: multiply by factors, then round up to 5 minutes.

        Notice this is a DIFFERENT algorithm from the washer (multiplicative
        instead of additive) - the same method call gives different behaviour.
        """
        minutes = self.get_base_duration(program)
        if heavy_load:
            minutes *= self.HEAVY_LOAD_FACTOR
        if self._sensor_dry:
            minutes *= self.SENSOR_DRY_FACTOR
        return round_up_to_5(minutes)

    def get_description(self):
        sensor_text = "sensor dry" if self._sensor_dry else "timer dry"
        return f"{super().get_description()} · {sensor_text}"

    def to_dict(self):
        data = super().to_dict()
        data["sensor_dry"] = self._sensor_dry
        return data

    @classmethod
    def from_dict(cls, data):
        return cls(**cls._common_fields(data), sensor_dry=data.get("sensor_dry", True))


# Maps the "type" text stored in appliances.json to the right Python class.
APPLIANCE_CLASSES = {
    WashingMachine.APPLIANCE_TYPE: WashingMachine,
    DryerMachine.APPLIANCE_TYPE: DryerMachine,
}


def appliance_from_dict(data):
    """Factory function: build the correct subclass object from saved JSON data."""
    appliance_class = APPLIANCE_CLASSES.get(data.get("type"))
    if appliance_class is None:
        raise LaundryError(f"Unknown appliance type: {data.get('type')!r}.")
    return appliance_class.from_dict(data)  # polymorphic call
