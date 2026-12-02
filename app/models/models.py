import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import relationship
from pgvector.sqlalchemy import Vector
from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def gen_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=gen_uuid)
    full_name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    consent_monitoring = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    cards = relationship("CreditCard", back_populates="owner", cascade="all, delete-orphan")
    transactions = relationship("Transaction", back_populates="user", cascade="all, delete-orphan")
    claims = relationship("Claim", back_populates="user", cascade="all, delete-orphan")


class CreditCard(Base):
    __tablename__ = "credit_cards"

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    issuer = Column(String(80), nullable=False)          # e.g., American Express
    card_name = Column(String(120), nullable=False)      # e.g., Amex Platinum
    card_tier = Column(String(50), nullable=False)       # e.g., Platinum, Gold, Everyday
    last_four = Column(String(4), nullable=False)
    annual_fee = Column(Float, default=0.0)
    base_reward_rate = Column(Float, default=1.0)        # Points/cashback %
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    owner = relationship("User", back_populates="cards")
    transactions = relationship("Transaction", back_populates="card")


class BenefitRule(Base):
    """Editable, auditable benefit rules stored directly in PostgreSQL."""
    __tablename__ = "benefit_rules"

    id = Column(String, primary_key=True, default=gen_uuid)
    card_tier = Column(String(50), index=True, nullable=False)
    benefit_type = Column(String(80), index=True, nullable=False)  # Purchase Protection, Extended Warranty, Travel-Delay Insurance, Return Protection
    eligible_categories = Column(JSON, default=list)               # e.g., ["electronics", "retail", "airlines"]
    eligible_mccs = Column(JSON, default=list)                     # e.g., ["5732", "4511"]
    min_amount = Column(Float, default=0.0)
    max_coverage_per_claim = Column(Float, nullable=False)
    annual_coverage_cap = Column(Float, nullable=False)
    coverage_window_days = Column(Integer, nullable=False)         # e.g., 90, 180, 365
    waiting_period_hours = Column(Integer, default=0)              # e.g., 6 hours for travel delay
    exclusions = Column(JSON, default=list)                        # e.g., ["consumables", "used_items"]
    policy_summary = Column(Text, nullable=False)
    is_active = Column(Boolean, default=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    card_id = Column(String, ForeignKey("credit_cards.id"), nullable=False)
    merchant_name = Column(String(150), nullable=False)
    merchant_category = Column(String(80), nullable=False)
    mcc = Column(String(10), nullable=False)
    amount = Column(Float, nullable=False)
    currency = Column(String(10), default="USD")
    location = Column(String(120), default="US")
    transaction_time = Column(DateTime(timezone=True), default=utcnow)
    status = Column(String(30), default="AUTHORIZED")

    user = relationship("User", back_populates="transactions")
    card = relationship("CreditCard", back_populates="transactions")
    protection_twin = relationship(
        "DigitalProtectionTwin",
        back_populates="transaction",
        uselist=False,
        cascade="all, delete-orphan",
    )


class DigitalProtectionTwin(Base):
    """Centralized protection repository and timeline for every eligible purchase."""
    __tablename__ = "digital_protection_twins"

    id = Column(String, primary_key=True, default=gen_uuid)
    transaction_id = Column(String, ForeignKey("transactions.id"), unique=True, nullable=False)
    activated_benefits = Column(JSON, default=list)     # List of matched rule summaries + coverage limits
    timeline_milestones = Column(JSON, default=list)    # Start dates, expiry dates, days remaining
    vault_documents = Column(JSON, default=list)        # Stored receipts, invoices, warranty metadata
    purchase_metadata = Column(JSON, default=dict)      # Extracted OCR fields & item details
    max_protected_value = Column(Float, default=0.0)
    activation_status = Column(String(40), default="ACTIVE")
    explainability_summary = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)

    transaction = relationship("Transaction", back_populates="protection_twin")
    claims = relationship("Claim", back_populates="protection_twin")


class Claim(Base):
    """Claim lifecycle managed by Layer 4 State Machine."""
    __tablename__ = "claims"

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    twin_id = Column(String, ForeignKey("digital_protection_twins.id"), nullable=False)
    benefit_type = Column(String(80), nullable=False)
    incident_description = Column(Text, nullable=False)
    claimed_amount = Column(Float, nullable=False)

    # Layer 3 AI Co-Pilot & Risk Outputs
    claim_readiness_score = Column(Float, default=0.0)   # 0 to 100
    fraud_risk_score = Column(Float, default=0.0)        # 0 to 100 (higher = riskier)
    fraud_flags = Column(JSON, default=list)
    approval_probability = Column(Float, default=0.0)
    estimated_resolution_hours = Column(Integer, default=24)
    prefilled_form = Column(JSON, default=dict)
    missing_documents = Column(JSON, default=list)
    ai_explanation = Column(Text, nullable=True)
    appeal_draft = Column(Text, nullable=True)

    # Layer 4 State Machine: DRAFT -> DOCUMENT_VERIFICATION -> ELIGIBILITY_VERIFICATION -> APPROVED / MANUAL_REVIEW / REJECTED -> CLOSED
    state = Column(String(40), default="DRAFT", index=True)
    audit_log = Column(JSON, default=list)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="claims")
    protection_twin = relationship("DigitalProtectionTwin", back_populates="claims")


class PolicyChunk(Base):
    """Vectorized policy chunks for pgvector semantic search in AI Card Advisor."""
    __tablename__ = "policy_chunks"

    id = Column(String, primary_key=True, default=gen_uuid)
    card_tier = Column(String(50), index=True, nullable=False)
    benefit_type = Column(String(80), nullable=False)
    source_document = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    embedding = Column(Vector(1536), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)
