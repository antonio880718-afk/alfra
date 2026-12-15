"""
learning_engine - Sistema autónomo de registro inmutable, calificación post-partido
y recalibración walk-forward para Fútbol, NBA/NCAAB y NFL/NCAAF.
"""
from .calibrator import apply_learned_calibration, get_market_status, load_learned_calibration

__all__ = [
    "apply_learned_calibration",
    "get_market_status",
    "load_learned_calibration",
]
