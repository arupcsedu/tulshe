"""Independent exact-arithmetic model from design report sections 4.5 and 8.3–8.4."""

from dataclasses import dataclass, field
from fractions import Fraction


def premium_floor(delivered_cost: str, fixed_fee: str = "0", value: str = "0.01", fee: str = "0.30", margin: str = "0.25") -> int:
    denominator = Fraction(value) * (1 - Fraction(fee)) * (1 - Fraction(margin))
    if denominator <= 0 or Fraction(delivered_cost) < 0 or Fraction(fixed_fee) < 0:
        raise ValueError("invalid price inputs")
    amount = (Fraction(delivered_cost) + Fraction(fixed_fee)) / denominator
    return -(-amount.numerator // amount.denominator)


@dataclass
class CreditReference:
    """Small independent state oracle; successful terminal events are idempotent."""

    allowance: int
    paid: int
    holds: dict[str, tuple[int, int]] = field(default_factory=dict)
    settled: dict[str, int] = field(default_factory=dict)
    consumed: int = 0

    def reserve(self, job: str, maximum: int, premium: bool = False) -> bool:
        if job in self.holds or job in self.settled:
            return True
        if maximum < 0:
            raise ValueError("negative maximum")
        plan = 0 if premium else min(maximum, self.allowance)
        topup = maximum - plan
        if topup > self.paid:
            return False
        self.allowance -= plan
        self.paid -= topup
        self.holds[job] = (plan, topup)
        return True

    def terminal(self, job: str, charge: int) -> int:
        if job in self.settled:
            return self.settled[job]
        plan, paid = self.holds[job]
        if not 0 <= charge <= plan + paid:
            raise ValueError("charge exceeds quote")
        del self.holds[job]
        from_plan = min(plan, charge)
        from_paid = charge - from_plan
        self.allowance += plan - from_plan
        self.paid += paid - from_paid
        self.consumed += charge
        self.settled[job] = charge
        return charge

    @property
    def held(self) -> int:
        return sum(sum(lots) for lots in self.holds.values())
