"""Contracts for deterministic, evidence-bound definitions."""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction

from ..models import Calculation, FinancialFact


class Issue(ValueError):
    def __init__(self, code, fail=False):
        super().__init__(code)
        self.code = code
        self.fail = fail


def require(ok, code, fail=False):
    if not ok:
        raise Issue(code, fail)


@dataclass(frozen=True)
class Input:
    dim: str = "money"  # money, per_share, count, ratio, multiple, delta, days, years
    time: str = "flow"  # flow, instant, any (still requires a valid period)
    concept: str | None = None  # defaults to role
    party: str | None = None  # buyer, target, combined
    kind: str | None = None  # historical, forecast, assumption
    share: bool = False  # require class and match within party
    tax: str | None = None  # pre, post
    ownership: str | None = None  # firm, equity


Facts = dict[str, FinancialFact]
Values = dict[str, Fraction]


@dataclass(frozen=True)
class Spec:
    number: int
    id: str
    name: str
    definition: str
    inputs: dict[str, Input]
    output: str
    formula: str  # canonical arithmetic, or readable notation for custom compute
    limits: str  # methodology and limitations
    period: str = "same"  # same, end (flow(s) and matching closing instant), custom
    output_roles: tuple[str, ...] = ()  # mandatory policy for multi-party definitions
    additional_participants: bool = False
    positive: tuple[str, ...] = ()
    nonnegative: tuple[str, ...] = ()
    fractions: tuple[str, ...] = ()  # closed [0,1]
    check: Callable[[Calculation, Facts, Values], None] | None = None  # C6, raise Issue
    domain: Callable[[Values], None] | None = None  # C1/C7, raise Issue
    compute: Callable[[Values], Fraction] | None = None
    expand: Callable[[Calculation], dict[str, Input]] | None = None  # extra roles
    expression: Callable[[Calculation], str] | None = None
    variant: str = "standard"
    repair: bool = True
    concept: str | None = None  # result concept defaults to formula id
    complete: bool = False  # requires adjustments_complete
    prices: bool = False  # require common nominal/real basis
    mixed: bool = False  # permit role-specific historical/forecast periods
    category: str = ""  # filled by the registry for the original nine categories
    allow_unobserved_repair: bool = False
    numerical_root: bool = False
    wrong: tuple[str, ...] = ()  # demonstrable errors under this definition

    def roles(self, c):
        extra = self.expand(c) if self.expand else {}
        require(not self.inputs.keys() & extra.keys(), "DUPLICATE_COMPONENT", True)
        return self.inputs | extra

    def canonical(self, c):
        return self.expression(c) if self.expression else self.formula
