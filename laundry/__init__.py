"""Core package of the AI-Powered Smart Laundry Machine Management System.

Every business rule lives in this package. The Streamlit interface (ui/)
only calls these classes; it never re-implements their logic.
"""
from .exceptions import LaundryError
from .clock import SimulationClock, parse_time, format_time
from .appliances import (ApplianceStatus, LaundryAppliance, WashingMachine,
                         DryerMachine, appliance_from_dict)
from .users import User, Student, DormAdmin, user_from_dict
from .reservation import Reservation, ReservationStatus, CancelReason, ReservationSource
from .storage import DataStorage, DEFAULT_SETTINGS
from .notifications import Notification, NotificationCenter
from .fairness import FairAccessPolicy, APPLIANCE_TYPES
from .reservation_manager import ReservationManager
from .queue_manager import QueueEntry, QueueManager, QueueOutcome
from .usage_history import UsageHistory, OPEN_HOUR, CLOSE_HOUR, DAY_NAMES
from .history_generator import generate_usage_history
from .predictor import (DemandModel, WeightedAverageModel, RandomForestModel,
                        PeakHourPredictor, crowding_level)
from .recommender import SlotRecommender
from .reports import ReportGenerator
from .demo_scenario import DemoScenario, DEMO_SCRIPT
from .system import LaundrySystem
