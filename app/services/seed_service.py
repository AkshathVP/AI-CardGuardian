from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from app.engines.ai_copilot import ai_copilot_engine
from app.engines.benefit_engine import benefit_matching_engine
from app.models.models import (
    BenefitRule,
    CreditCard,
    PolicyChunk,
    Transaction,
    User,
)


def seed_initial_data(db: Session) -> None:
    """Populate demo user, cards, editable rules, policy vectors, and sample transactions."""
    if db.query(User).first():
        return

    user = User(
        full_name="Akshath Prabhu",
        email="akshath@cardguardian.ai",
        consent_monitoring=True,
    )
    db.add(user)
    db.flush()

    platinum = CreditCard(
        user_id=user.id,
        issuer="American Express",
        card_name="Amex Platinum",
        card_tier="Platinum",
        last_four="1008",
        annual_fee=695.0,
        base_reward_rate=2.0,
    )
    gold = CreditCard(
        user_id=user.id,
        issuer="American Express",
        card_name="Amex Gold",
        card_tier="Gold",
        last_four="2044",
        annual_fee=325.0,
        base_reward_rate=4.0,
    )
    everyday = CreditCard(
        user_id=user.id,
        issuer="American Express",
        card_name="Amex Blue Cash Everyday",
        card_tier="Everyday",
        last_four="8812",
        annual_fee=0.0,
        base_reward_rate=1.5,
    )
    db.add_all([platinum, gold, everyday])
    db.flush()

    rules = [
        BenefitRule(
            card_tier="Platinum",
            benefit_type="Purchase Protection",
            eligible_categories=["electronics", "retail", "appliances"],
            eligible_mccs=["5732", "5311", "5999"],
            min_amount=50.0,
            max_coverage_per_claim=10000.0,
            annual_coverage_cap=50000.0,
            coverage_window_days=180,
            waiting_period_hours=0,
            exclusions=["consumables", "used_items", "motorized_vehicles"],
            policy_summary="Covers accidental damage or theft within 180 days of purchase up to $10,000 per occurrence.",
        ),
        BenefitRule(
            card_tier="Platinum",
            benefit_type="Extended Warranty",
            eligible_categories=["electronics", "appliances"],
            eligible_mccs=["5732", "5722"],
            min_amount=100.0,
            max_coverage_per_claim=10000.0,
            annual_coverage_cap=50000.0,
            coverage_window_days=365,
            waiting_period_hours=0,
            exclusions=["software", "physical_accident"],
            policy_summary="Extends original manufacturer warranties of 5 years or less by up to 1 additional year.",
        ),
        BenefitRule(
            card_tier="Platinum",
            benefit_type="Travel-Delay Insurance",
            eligible_categories=["airlines", "travel"],
            eligible_mccs=["4511", "3000", "4722"],
            min_amount=50.0,
            max_coverage_per_claim=500.0,
            annual_coverage_cap=2000.0,
            coverage_window_days=30,
            waiting_period_hours=6,
            exclusions=["pre_announced_strikes"],
            policy_summary="Reimburses lodging, meals, and essentials up to $500 when a covered round-trip flight is delayed more than 6 hours.",
        ),
        BenefitRule(
            card_tier="Platinum",
            benefit_type="Return Protection",
            eligible_categories=["retail", "apparel", "electronics"],
            eligible_mccs=["5651", "5311", "5732"],
            min_amount=25.0,
            max_coverage_per_claim=300.0,
            annual_coverage_cap=1000.0,
            coverage_window_days=90,
            waiting_period_hours=0,
            exclusions=["perishables", "jewelry", "formal_wear"],
            policy_summary="Refunds up to $300 per item within 90 days if the merchant refuses a return of an unused item.",
        ),
        BenefitRule(
            card_tier="Gold",
            benefit_type="Purchase Protection",
            eligible_categories=["electronics", "retail"],
            eligible_mccs=["5732", "5311"],
            min_amount=25.0,
            max_coverage_per_claim=1000.0,
            annual_coverage_cap=50000.0,
            coverage_window_days=90,
            waiting_period_hours=0,
            exclusions=["consumables", "lost_items"],
            policy_summary="Covers accidental damage or theft within 90 days of purchase up to $1,000 per occurrence.",
        ),
    ]
    db.add_all(rules)
    db.flush()

    policy_docs = [
        (
            "Platinum",
            "Purchase Protection",
            "Amex_Platinum_Benefits_Guide_2026.pdf",
            "Amex Platinum Purchase Protection covers eligible new items bought entirely with the card against accidental damage or theft for 180 days from purchase date, capped at $10,000 per incident and $50,000 per calendar year.",
        ),
        (
            "Platinum",
            "Travel-Delay Insurance",
            "Amex_Platinum_Travel_Guide_2026.pdf",
            "If a covered trip on a common carrier is delayed by more than 6 hours due to weather, equipment failure, or carrier delay, reasonable expenses for meals and lodging are reimbursed up to $500 per trip.",
        ),
        (
            "Gold",
            "Purchase Protection",
            "Amex_Gold_Benefits_Guide_2026.pdf",
            "Amex Gold Purchase Protection protects eligible retail and electronics purchases for 90 days from purchase date up to $1,000 per claim against accidental damage or theft.",
        ),
    ]

    for tier, b_type, src_doc, text_content in policy_docs:
        db.add(
            PolicyChunk(
                card_tier=tier,
                benefit_type=b_type,
                source_document=src_doc,
                content=text_content,
                embedding=ai_copilot_engine.get_embedding(text_content),
            )
        )

    now = datetime.now(timezone.utc)
    sample_txs = [
        Transaction(
            user_id=user.id,
            card_id=platinum.id,
            merchant_name="Best Buy - MacBook Pro",
            merchant_category="electronics",
            mcc="5732",
            amount=1499.00,
            currency="USD",
            location="San Francisco, CA",
            transaction_time=now - timedelta(days=12),
        ),
        Transaction(
            user_id=user.id,
            card_id=platinum.id,
            merchant_name="Delta Airlines - DL 204",
            merchant_category="airlines",
            mcc="4511",
            amount=420.00,
            currency="USD",
            location="JFK -> SFO",
            transaction_time=now - timedelta(days=4),
        ),
        Transaction(
            user_id=user.id,
            card_id=gold.id,
            merchant_name="Zara Flagship Store",
            merchant_category="retail",
            mcc="5651",
            amount=185.00,
            currency="USD",
            location="New York, NY",
            transaction_time=now - timedelta(days=20),
        ),
    ]
    db.add_all(sample_txs)
    db.flush()

    card_map = {platinum.id: platinum, gold.id: gold, everyday.id: everyday}
    for tx in sample_txs:
        benefit_matching_engine.evaluate_and_activate(db, tx, user, card_map[tx.card_id])

    db.commit()
