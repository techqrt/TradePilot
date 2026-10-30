from tradepilot_apps.common.models import ScoreDimension
from tradepilot_apps.evidence.tests.base import EvidenceTestCase
from tradepilot_apps.scoring.models import ScoringConfig


def even_weights() -> dict[str, int]:
    """Eleven weights that add up to 100 (ten nines and a ten). Synthetic: the real weights are undecided."""
    weights = {dimension: 9 for dimension in ScoreDimension.values}
    weights[ScoreDimension.values[0]] = 10
    return weights


class ScoringTestCase(EvidenceTestCase):
    def make_config(self, version: int = 1, **fields) -> ScoringConfig:
        values = {"version": version, "weights": even_weights(), "formula_description": "Synthetic test formula"}
        return ScoringConfig.objects.create(**{**values, **fields})

    def make_active_config(self, version: int = 1) -> ScoringConfig:
        return ScoringConfig.activate(self.make_config(version).pk, self.admin)
