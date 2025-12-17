"""
Rating Engine

This module applies rates to CDRs based on:
- Jurisdiction (interstate/intrastate/international/toll-free)
- Client-specific rate overrides
- Volume discounts
- Billing increments

This is where your client's $0.60/minute rates (and other formulas) are implemented.
"""

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
import math


@dataclass
class Rate:
    """Rate configuration for a call type."""

    rate_per_minute: Decimal
    minimum_charge: Decimal = Decimal("0")
    billing_increment_seconds: int = 6  # Default: 6-second (1/10 minute) increments

    def calculate_charge(self, billable_seconds: int) -> Decimal:
        """
        Calculate charge for given duration.

        Uses billing increment to round up to nearest increment.
        Example: 65 seconds with 6-second increment = 66 seconds billed
        """
        if billable_seconds <= 0:
            return self.minimum_charge

        # Round up to nearest billing increment
        increments = math.ceil(billable_seconds / self.billing_increment_seconds)
        billed_seconds = increments * self.billing_increment_seconds

        # Convert to minutes and calculate
        billed_minutes = Decimal(str(billed_seconds)) / Decimal("60")
        charge = billed_minutes * self.rate_per_minute

        # Apply minimum
        return max(charge, self.minimum_charge)


@dataclass
class VolumeDiscount:
    """Volume discount tier."""

    min_minutes: int
    max_minutes: Optional[int]  # None = unlimited
    discount_percent: Decimal


@dataclass
class RatioRule:
    """Rule based on intrastate/interstate ratio."""

    condition: str  # e.g., "intrastate_ratio > 0.50"
    action: str  # 'surcharge' or 'discount'
    amount_percent: Decimal
    description: str


@dataclass
class ClientRates:
    """Complete rate configuration for a client."""

    client_id: str
    interstate: Rate = field(default_factory=lambda: Rate(Decimal("0.035")))
    intrastate: Rate = field(default_factory=lambda: Rate(Decimal("0.060")))
    international: Rate = field(default_factory=lambda: Rate(Decimal("0.15")))
    toll_free: Rate = field(default_factory=lambda: Rate(Decimal("0.025")))

    # Monthly minimum
    minimum_monthly_charge: Decimal = Decimal("0")

    # Volume discounts
    volume_discounts: list[VolumeDiscount] = field(default_factory=list)

    # Ratio-based rules (the key feature your client needs)
    ratio_rules: list[RatioRule] = field(default_factory=list)


@dataclass
class RatedCall:
    """A single call with billing calculations applied."""

    cdr_id: str
    client_id: str
    billing_period: str

    # Duration
    duration_seconds: int
    billable_seconds: int
    billable_minutes: Decimal

    # Classification
    jurisdiction: str

    # Rate applied
    rate_per_minute: Decimal
    rate_source: str  # 'default', 'client_override', etc.

    # Charges
    base_charge: Decimal
    adjustments: Decimal
    final_charge: Decimal

    # Audit
    calculation_notes: str


class RatingEngine:
    """
    Applies rates to CDRs.

    This engine replicates the billing formulas from your Excel spreadsheet:
    - Per-minute rates by jurisdiction
    - Billing increments (e.g., 6-second / 1/10 minute)
    - Volume discounts
    - Ratio-based surcharges

    Example from your client:
    - Intrastate: $0.60/minute
    - Interstate: $0.35/minute
    - The ratio of these determines final billing
    """

    # Default rates (can be overridden per-client)
    DEFAULT_RATES = ClientRates(
        client_id="default",
        interstate=Rate(Decimal("0.035")),  # $0.035/min
        intrastate=Rate(Decimal("0.060")),  # $0.06/min
        international=Rate(Decimal("0.15")),  # $0.15/min
        toll_free=Rate(Decimal("0.025")),  # $0.025/min
    )

    def __init__(self, client_rates: Optional[dict[str, ClientRates]] = None):
        """
        Initialize rating engine.

        Args:
            client_rates: Dict mapping client_id to ClientRates
        """
        self.client_rates = client_rates or {}

    def get_rates_for_client(self, client_id: str) -> ClientRates:
        """Get rate configuration for a client."""
        return self.client_rates.get(client_id, self.DEFAULT_RATES)

    def rate_call(
        self,
        cdr_id: str,
        client_id: str,
        billing_period: str,
        duration_seconds: int,
        billable_seconds: int,
        jurisdiction: str,
    ) -> RatedCall:
        """
        Apply rating to a single call.

        Args:
            cdr_id: Unique call identifier
            client_id: Client identifier
            billing_period: Billing period (YYYY-MM)
            duration_seconds: Total call duration
            billable_seconds: Billable duration
            jurisdiction: Call jurisdiction

        Returns:
            RatedCall with billing calculations
        """
        rates = self.get_rates_for_client(client_id)

        # Get rate for jurisdiction
        rate, rate_source = self._get_jurisdiction_rate(rates, jurisdiction, client_id)

        # Calculate base charge
        base_charge = rate.calculate_charge(billable_seconds)

        # Calculate billable minutes for record
        billable_minutes = Decimal(str(billable_seconds)) / Decimal("60")
        billable_minutes = billable_minutes.quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP
        )

        return RatedCall(
            cdr_id=cdr_id,
            client_id=client_id,
            billing_period=billing_period,
            duration_seconds=duration_seconds,
            billable_seconds=billable_seconds,
            billable_minutes=billable_minutes,
            jurisdiction=jurisdiction,
            rate_per_minute=rate.rate_per_minute,
            rate_source=rate_source,
            base_charge=base_charge,
            adjustments=Decimal("0"),  # Will be applied at invoice level
            final_charge=base_charge,
            calculation_notes=f"Rate: ${rate.rate_per_minute}/min, "
            f"Increment: {rate.billing_increment_seconds}s",
        )

    def _get_jurisdiction_rate(
        self, rates: ClientRates, jurisdiction: str, client_id: str
    ) -> tuple[Rate, str]:
        """Get rate for jurisdiction from client config."""
        rate_source = (
            "client_override"
            if client_id in self.client_rates
            else "default"
        )

        if jurisdiction == "interstate":
            return rates.interstate, rate_source
        elif jurisdiction == "intrastate":
            return rates.intrastate, rate_source
        elif jurisdiction == "international":
            return rates.international, rate_source
        elif jurisdiction == "toll_free":
            return rates.toll_free, rate_source
        else:
            # Default to intrastate (conservative)
            return rates.intrastate, f"{rate_source}_fallback"

    def rate_batch(
        self,
        calls: list[dict],
        client_id: str,
        billing_period: str,
    ) -> list[RatedCall]:
        """
        Rate multiple calls efficiently.

        Args:
            calls: List of call dicts with cdr_id, duration_seconds,
                  billable_seconds, jurisdiction
            client_id: Client identifier
            billing_period: Billing period

        Returns:
            List of RatedCall objects
        """
        return [
            self.rate_call(
                cdr_id=call["cdr_id"],
                client_id=client_id,
                billing_period=billing_period,
                duration_seconds=call["duration_seconds"],
                billable_seconds=call["billable_seconds"],
                jurisdiction=call["jurisdiction"],
            )
            for call in calls
        ]

    def apply_volume_discount(
        self, total_minutes: Decimal, base_total: Decimal, client_id: str
    ) -> tuple[Decimal, str]:
        """
        Apply volume discount based on total minutes.

        Returns:
            Tuple of (discounted_amount, discount_description)
        """
        rates = self.get_rates_for_client(client_id)

        if not rates.volume_discounts:
            return Decimal("0"), "No volume discount"

        # Find applicable tier
        minutes_int = int(total_minutes)
        applicable_discount = None

        for tier in rates.volume_discounts:
            if minutes_int >= tier.min_minutes:
                if tier.max_minutes is None or minutes_int <= tier.max_minutes:
                    applicable_discount = tier

        if applicable_discount and applicable_discount.discount_percent > 0:
            discount_amount = base_total * (
                applicable_discount.discount_percent / Decimal("100")
            )
            description = (
                f"Volume discount: {applicable_discount.discount_percent}% "
                f"({applicable_discount.min_minutes}-"
                f"{applicable_discount.max_minutes or 'unlimited'} min tier)"
            )
            return discount_amount, description

        return Decimal("0"), "No volume discount applicable"

    def apply_ratio_rules(
        self,
        interstate_minutes: Decimal,
        intrastate_minutes: Decimal,
        base_total: Decimal,
        client_id: str,
    ) -> tuple[Decimal, str]:
        """
        Apply ratio-based adjustments.

        This is THE KEY FEATURE for your client's billing logic.
        If intrastate ratio exceeds threshold, apply surcharge.

        Returns:
            Tuple of (adjustment_amount, rule_description)
        """
        rates = self.get_rates_for_client(client_id)

        if not rates.ratio_rules:
            return Decimal("0"), "No ratio rules"

        total_jurisdictional = interstate_minutes + intrastate_minutes
        if total_jurisdictional == 0:
            return Decimal("0"), "No jurisdictional minutes"

        interstate_ratio = interstate_minutes / total_jurisdictional
        intrastate_ratio = intrastate_minutes / total_jurisdictional

        adjustments = []
        total_adjustment = Decimal("0")

        for rule in rates.ratio_rules:
            # Evaluate condition
            applies = False
            if "intrastate_ratio >" in rule.condition:
                threshold = Decimal(rule.condition.split(">")[1].strip())
                applies = intrastate_ratio > threshold
            elif "interstate_ratio <" in rule.condition:
                threshold = Decimal(rule.condition.split("<")[1].strip())
                applies = interstate_ratio < threshold

            if applies:
                adjustment = base_total * (rule.amount_percent / Decimal("100"))
                if rule.action == "surcharge":
                    total_adjustment += adjustment
                    adjustments.append(f"+{adjustment:.2f} ({rule.description})")
                elif rule.action == "discount":
                    total_adjustment -= adjustment
                    adjustments.append(f"-{adjustment:.2f} ({rule.description})")

        if adjustments:
            return total_adjustment, "; ".join(adjustments)
        return Decimal("0"), "No ratio rules applied"


# Convenience function to create rates from config
def create_client_rates_from_config(config: dict) -> ClientRates:
    """
    Create ClientRates from YAML config dict.

    This allows rates to be defined in config file like:
    ```yaml
    clients:
      client_name:
        rates:
          interstate:
            rate_per_minute: 0.035
          intrastate:
            rate_per_minute: 0.060
    ```
    """
    rates_config = config.get("rates", {})

    def make_rate(key: str, default_rate: Decimal) -> Rate:
        rate_cfg = rates_config.get(key, {})
        return Rate(
            rate_per_minute=Decimal(str(rate_cfg.get("rate_per_minute", default_rate))),
            minimum_charge=Decimal(str(rate_cfg.get("minimum_charge", 0))),
            billing_increment_seconds=rate_cfg.get("billing_increment", 6),
        )

    # Parse volume discounts
    volume_discounts = []
    for tier in config.get("billing", {}).get("volume_discounts", []):
        volume_discounts.append(
            VolumeDiscount(
                min_minutes=tier["min_minutes"],
                max_minutes=tier.get("max_minutes"),
                discount_percent=Decimal(str(tier["discount_percent"])),
            )
        )

    # Parse ratio rules
    ratio_rules = []
    for rule in config.get("billing", {}).get("ratio_rules", []):
        ratio_rules.append(
            RatioRule(
                condition=rule["condition"],
                action=rule["action"],
                amount_percent=Decimal(str(rule["amount_percent"])),
                description=rule["description"],
            )
        )

    return ClientRates(
        client_id=config.get("account_id", "unknown"),
        interstate=make_rate("interstate", Decimal("0.035")),
        intrastate=make_rate("intrastate", Decimal("0.060")),
        international=make_rate("international", Decimal("0.15")),
        toll_free=make_rate("toll_free", Decimal("0.025")),
        minimum_monthly_charge=Decimal(
            str(config.get("billing", {}).get("minimum_monthly_charge", 0))
        ),
        volume_discounts=volume_discounts,
        ratio_rules=ratio_rules,
    )
