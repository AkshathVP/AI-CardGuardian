from datetime import datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.core.database import Base
from app.engines.benefit_engine import benefit_matching_engine
from app.engines.claim_orchestrator import claim_orchestrator
from app.models.models import BenefitRule, CreditCard, Transaction, User
from app.services.cache_service import cache_service


def create_test_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    return TestingSession()


def test_benefit_matching_and_twin_generation():
    db = create_test_session()
    cache_service.invalidate_rules_cache()

    user = User(full_name="Test User", email="test@example.com", consent_monitoring=True)
    db.add(user)
    db.flush()

    card = CreditCard(
        user_id=user.id,
        issuer="Amex",
        card_name="Amex Platinum",
        card_tier="Platinum",
        last_four="9999",
    )
    db.add(card)

    rule = BenefitRule(
        card_tier="Platinum",
        benefit_type="Purchase Protection",
        eligible_categories=["electronics"],
        eligible_mccs=["5732"],
        min_amount=50.0,
        max_coverage_per_claim=5000.0,
        annual_coverage_cap=50000.0,
        coverage_window_days=180,
        policy_summary="Covers electronics for 180 days.",
    )
    db.add(rule)
    db.commit()

    tx = Transaction(
        user_id=user.id,
        card_id=card.id,
        merchant_name="Best Buy",
        merchant_category="electronics",
        mcc="5732",
        amount=1200.0,
        transaction_time=datetime.now(timezone.utc),
    )
    db.add(tx)
    db.commit()

    twin = benefit_matching_engine.evaluate_and_activate(db, tx, user, card)
    assert twin is not None
    assert twin.activation_status == "ACTIVE"
    assert twin.max_protected_value == 1200.0
    assert len(twin.activated_benefits) == 1
    assert twin.timeline_milestones[0]["total_window_days"] == 180


def test_claim_state_machine_routing():
    db = create_test_session()
    cache_service.invalidate_rules_cache()

    user = User(full_name="Claim User", email="claim@example.com", consent_monitoring=True)
    db.add(user)
    db.flush()

    card = CreditCard(
        user_id=user.id,
        issuer="Amex",
        card_name="Amex Platinum",
        card_tier="Platinum",
        last_four="1111",
    )
    db.add(card)

    rule = BenefitRule(
        card_tier="Platinum",
        benefit_type="Purchase Protection",
        eligible_categories=["electronics"],
        min_amount=10.0,
        max_coverage_per_claim=2000.0,
        annual_coverage_cap=20000.0,
        coverage_window_days=90,
        policy_summary="Purchase protection.",
    )
    db.add(rule)
    db.commit()

    tx = Transaction(
        user_id=user.id,
        card_id=card.id,
        merchant_name="Apple Store",
        merchant_category="electronics",
        mcc="5732",
        amount=999.0,
    )
    db.add(tx)
    db.commit()

    twin = benefit_matching_engine.evaluate_and_activate(db, tx, user, card)
    twin.vault_documents = [{"original_filename": "receipt.pdf"}]
    db.commit()

    claim = claim_orchestrator.create_draft_claim(
        db=db,
        user=user,
        twin=twin,
        transaction=tx,
        incident_description="Accidentally cracked laptop display.",
        claimed_amount=500.0,
    )
    assert claim.state == "DRAFT"

    submitted = claim_orchestrator.submit_and_evaluate(db, claim)
    assert submitted.state == "APPROVED"
    assert len(submitted.audit_log) >= 4
