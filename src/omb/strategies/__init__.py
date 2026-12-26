from .s1_frontier import FrontierAllocation
from .s2_momentum import AggressiveMomentum, MomentumLeaders
from .s3_technical import TechnicalTrader
from .s4_buffett import BuffettQuality
from .s5_combined import OwnerCombined, OwnerCombinedClaude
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

# 가상 운용 전용 (백테스트 안 함): 5-B 는 Claude 가 학습 시점까지의 일을 알고 있어 과거 시험이 공정하지 않음
PAPER_ONLY = {"s5b": OwnerCombinedClaude}
