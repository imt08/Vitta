"""Loan arithmetic: the standard EMI formula and the amortisation schedule."""

import math


def emi(principal: int, annual_rate: float, months: int) -> int:
    if annual_rate == 0:
        return math.ceil(principal / months)
    r = annual_rate / 12
    return round(principal * r * (1 + r) ** months / ((1 + r) ** months - 1))


def outstanding(principal: int, annual_rate: float, months: int, paid: int) -> int:
    """What's still owed after `paid` EMIs, from the amortisation schedule."""
    if paid >= months:
        return 0
    if annual_rate == 0:
        return principal - math.ceil(principal / months) * paid
    r = annual_rate / 12
    payment = emi(principal, annual_rate, months)
    return max(0, round(principal * (1 + r) ** paid - payment * ((1 + r) ** paid - 1) / r))
