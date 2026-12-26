from .s1_frontier import FrontierAllocation
from .s2_momentum import AggressiveMomentum, MomentumLeaders
from .s3_technical import TechnicalTrader
from .s4_buffett import BuffettQuality
from .s5_combined import OwnerCombined
from .s6_grid import GridTrader
from .s8_trend import TrendAllocation

ALL = {
    "s1": FrontierAllocation,
    "s2": MomentumLeaders,
    "s3": TechnicalTrader,
    "s4": BuffettQuality,
    "s5a": OwnerCombined,
    "s6": GridTrader,
    "s7": AggressiveMomentum,
    "s8": TrendAllocation,
}
