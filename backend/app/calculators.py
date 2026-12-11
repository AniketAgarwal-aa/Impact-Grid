"""
Impact Grid - Calculation Facade (v6.0 + v5.0-legacy baseline)
"""

from typing import Dict, List

from .currency import convert as currency_convert
from .currency import get_rate
from .engines.calculator_v5 import ImpactCalculatorV5
from .engines.impact_v6 import ImpactEngineV6


class ImpactCalculator:
    """Facade routing between v6.0 scientific engine (default) and v5.0-legacy baseline."""

    COMPLEXITY_WEIGHTS = ImpactCalculatorV5.COMPLEXITY_WEIGHTS
    CHANGE_TYPE_WEIGHTS = ImpactCalculatorV5.CHANGE_TYPE_WEIGHTS
    PRIORITY_WEIGHTS = ImpactCalculatorV5.PRIORITY_WEIGHTS
    STAGE_WEIGHTS = ImpactCalculatorV5.STAGE_WEIGHTS
    MODULE_COMPLEXITY = ImpactCalculatorV5.MODULE_COMPLEXITY
    COMPONENT_MAP = ImpactCalculatorV5.COMPONENT_MAP
    DEPENDENCY_CHAIN_MAP = ImpactCalculatorV5.DEPENDENCY_CHAIN_MAP

    @classmethod
    def auto_complexity(
        cls,
        change_type: str,
        description: str,
        affected_modules: List[str],
        priority: str = "medium",
    ) -> str:
        return ImpactCalculatorV5.auto_complexity(change_type, description, affected_modules, priority)

    @classmethod
    def calculate(
        cls,
        project: Dict,
        change: Dict,
        currency: str = "INR",
        db=None,
        engine_version: str = "6.0",
    ) -> Dict:
        if str(engine_version).startswith("5"):
            return ImpactCalculatorV5.calculate(project, change, currency)
        return ImpactEngineV6.calculate(project, change, currency, db=db)

    @classmethod
    def _base_score(cls, project: Dict, change: Dict) -> float:
        return ImpactCalculatorV5._base_score(project, change)

    @classmethod
    def _change_size(cls, score: float):
        return ImpactCalculatorV5._change_size(score)

    @classmethod
    def _affected_components(cls, modules: List[str]) -> List[Dict]:
        return ImpactCalculatorV5._affected_components(modules)

    @classmethod
    def get_exchange_rate(cls, db, from_currency: str = "USD", to_currency: str = "INR") -> float:
        return get_rate(db, from_currency, to_currency)

    @classmethod
    def convert_currency(cls, amount: float, from_currency: str, to_currency: str, db=None) -> float:
        if db is None and from_currency == "INR" and to_currency == "USD":
            return round(amount / 83.5, 2)
        return currency_convert(amount, from_currency, to_currency, db=db)
