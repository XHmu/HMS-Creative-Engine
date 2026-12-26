"""Evaluate the documented vigor tiers without extrapolating unknown rules."""
from .character_snapshots import Count, Title
from .mechanics import Level, Model
from pydantic import Field, FiniteFloat, model_validator


class Tier(Model):
    level: Level
    threshold: Count
    rewards: dict[Title, FiniteFloat] | None


class VigorRules(Model):
    version: Title
    cutoff_chapter: Count
    tiers: list[Tier] = Field(min_length=1, max_length=100)
    expected_totals: dict[Title, FiniteFloat]
    percent_terms: list[Title]
    unresolved_terms: list[Title]

    @model_validator(mode="after")
    def validate_tiers(self):
        if any(tier.level != index for index, tier in enumerate(self.tiers, 1)):
            raise ValueError("气力层级必须连续")
        if any(left.threshold >= right.threshold for left, right in zip(self.tiers, self.tiers[1:])):
            raise ValueError("气力阈值必须递增")
        return self

    def evaluate(self, current: int, chapter: int):
        if current < 0 or chapter != self.cutoff_chapter:
            raise ValueError("气力值无效或规则时点不匹配")
        attained = [tier for tier in self.tiers if current >= tier.threshold]
        missing = [tier.level for tier in attained if tier.rewards is None]
        totals = {}
        for tier in attained:
            for term, value in (tier.rewards or {}).items():
                totals[term] = totals.get(term, 0) + value
        return {
            "highest_documented_level": attained[-1].level if attained else 0,
            "totals": None if missing else totals,
            "known_subtotals": totals,
            "missing_levels": missing,
        }
