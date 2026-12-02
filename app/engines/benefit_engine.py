from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session
from app.models.models import (
    BenefitRule,
    CreditCard,
    DigitalProtectionTwin,
    Transaction,
    User,
)
from app.services.cache_service import RULES_CACHE_KEY, cache_service


class BenefitMatchingEngine:
    """
    Layer 2: Deterministic Rules, Policy, and Eligibility Engine
    + Digital Protection Twin & Benefit Timeline Generator.
    """

    def get_active_rules(self, db: Session) -> List[Dict[str, Any]]:
        cached = cache_service.get_json(RULES_CACHE_KEY)
        if cached is not None:
            return cached

        rules = db.query(BenefitRule).filter(BenefitRule.is_active.is_(True)).all()
        serialized = [
            {
                "id": r.id,
                "card_tier": r.card_tier,
                "benefit_type": r.benefit_type,
                "eligible_categories": r.eligible_categories or [],
                "eligible_mccs": r.eligible_mccs or [],
                "min_amount": r.min_amount,
                "max_coverage_per_claim": r.max_coverage_per_claim,
                "annual_coverage_cap": r.annual_coverage_cap,
                "coverage_window_days": r.coverage_window_days,
                "waiting_period_hours": r.waiting_period_hours,
                "exclusions": r.exclusions or [],
                "policy_summary": r.policy_summary,
            }
            for r in rules
        ]
        cache_service.set_json(RULES_CACHE_KEY, serialized, ttl_seconds=300)
        return serialized

    def evaluate_and_activate(
        self,
        db: Session,
        transaction: Transaction,
        user: User,
        card: CreditCard,
    ) -> Optional[DigitalProtectionTwin]:
        # Eligibility Engine: verify user consent & active card status
        if not user.consent_monitoring or not card.is_active:
            return None

        active_rules = self.get_active_rules(db)
        matched_benefits: List[Dict[str, Any]] = []
        timeline_milestones: List[Dict[str, Any]] = []

        tx_time = transaction.transaction_time or datetime.now(timezone.utc)
        if tx_time.tzinfo is None:
            tx_time = tx_time.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)

        tx_cat = transaction.merchant_category.strip().lower()

        for rule in active_rules:
            # Rules Engine: match card tier, category/MCC, and minimum amount
            if rule["card_tier"].lower() != card.card_tier.lower():
                continue

            rule_cats = [c.lower() for c in rule["eligible_categories"]]
            rule_mccs = rule["eligible_mccs"]

            cat_match = tx_cat in rule_cats or "all" in rule_cats
            mcc_match = transaction.mcc in rule_mccs if rule_mccs else False
            if not (cat_match or mcc_match):
                continue

            if transaction.amount < rule["min_amount"]:
                continue

            # Policy Engine: compute effective covered amount & coverage window
            effective_coverage = min(transaction.amount, rule["max_coverage_per_claim"])
            expiry_date = tx_time + timedelta(days=rule["coverage_window_days"])
            days_remaining = max(0, (expiry_date - now).days)

            matched_benefits.append(
                {
                    "rule_id": rule["id"],
                    "benefit_type": rule["benefit_type"],
                    "card_tier": rule["card_tier"],
                    "covered_amount": round(effective_coverage, 2),
                    "max_coverage_per_claim": rule["max_coverage_per_claim"],
                    "annual_coverage_cap": rule["annual_coverage_cap"],
                    "coverage_window_days": rule["coverage_window_days"],
                    "waiting_period_hours": rule["waiting_period_hours"],
                    "exclusions": rule["exclusions"],
                    "policy_summary": rule["policy_summary"],
                    "status": "AUTO_ACTIVATED",
                }
            )

            timeline_milestones.append(
                {
                    "benefit_type": rule["benefit_type"],
                    "activated_on": tx_time.isoformat(),
                    "expires_on": expiry_date.isoformat(),
                    "total_window_days": rule["coverage_window_days"],
                    "days_remaining": days_remaining,
                    "window_status": "ACTIVE_WINDOW" if days_remaining > 0 else "EXPIRED",
                }
            )

        max_protected = max(
            (b["covered_amount"] for b in matched_benefits),
            default=0.0,
        )

        if matched_benefits:
            benefit_names = ", ".join(b["benefit_type"] for b in matched_benefits)
            explanation = (
                f"Automatically activated {len(matched_benefits)} benefit(s) ({benefit_names}) "
                f"on your {card.card_name} for {transaction.merchant_name} (${transaction.amount:,.2f}). "
                f"Maximum single-claim coverage: ${max_protected:,.2f}."
            )
            status = "ACTIVE"
        else:
            explanation = (
                f"No eligible card protection rules matched {transaction.merchant_name} "
                f"({transaction.merchant_category}, ${transaction.amount:,.2f}) on {card.card_name}."
            )
            status = "UNCOVERED"

        twin = DigitalProtectionTwin(
            transaction_id=transaction.id,
            activated_benefits=matched_benefits,
            timeline_milestones=timeline_milestones,
            vault_documents=[],
            purchase_metadata={
                "merchant_name": transaction.merchant_name,
                "category": transaction.merchant_category,
                "mcc": transaction.mcc,
                "amount": transaction.amount,
                "currency": transaction.currency,
                "card_used": card.card_name,
            },
            max_protected_value=round(max_protected, 2),
            activation_status=status,
            explainability_summary=explanation,
        )
        db.add(twin)
        db.commit()
        db.refresh(twin)
        return twin


benefit_matching_engine = BenefitMatchingEngine()
