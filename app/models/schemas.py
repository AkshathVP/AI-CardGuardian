from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


# --- User & Card Schemas ---
class CreditCardOut(BaseModel):
    id: str
    issuer: str
    card_name: str
    card_tier: str
    last_four: str
    annual_fee: float
    base_reward_rate: float

    class Config:
        from_attributes = True


class UserOut(BaseModel):
    id: str
    full_name: str
    email: str
    consent_monitoring: bool
    cards: List[CreditCardOut] = []

    class Config:
        from_attributes = True


# --- Layer 1: Transaction Ingestion ---
class TransactionIngestRequest(BaseModel):
    user_id: str
    card_id: str
    merchant_name: str
    merchant_category: str
    mcc: str
    amount: float = Field(..., gt=0)
    currency: str = "USD"
    location: str = "US"
    transaction_time: Optional[datetime] = None


class ProtectionTwinOut(BaseModel):
    id: str
    transaction_id: str
    activated_benefits: List[Dict[str, Any]]
    timeline_milestones: List[Dict[str, Any]]
    vault_documents: List[Dict[str, Any]]
    purchase_metadata: Dict[str, Any]
    max_protected_value: float
    activation_status: str
    explainability_summary: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


class TransactionOut(BaseModel):
    id: str
    user_id: str
    card_id: str
    merchant_name: str
    merchant_category: str
    mcc: str
    amount: float
    currency: str
    location: str
    transaction_time: datetime
    status: str
    protection_twin: Optional[ProtectionTwinOut] = None

    class Config:
        from_attributes = True


# --- Layer 2: Admin Benefit Rules ---
class BenefitRuleCreate(BaseModel):
    card_tier: str
    benefit_type: str
    eligible_categories: List[str]
    eligible_mccs: List[str] = []
    min_amount: float = 0.0
    max_coverage_per_claim: float
    annual_coverage_cap: float
    coverage_window_days: int
    waiting_period_hours: int = 0
    exclusions: List[str] = []
    policy_summary: str
    is_active: bool = True


class BenefitRuleUpdate(BaseModel):
    eligible_categories: Optional[List[str]] = None
    eligible_mccs: Optional[List[str]] = None
    min_amount: Optional[float] = None
    max_coverage_per_claim: Optional[float] = None
    annual_coverage_cap: Optional[float] = None
    coverage_window_days: Optional[int] = None
    waiting_period_hours: Optional[int] = None
    exclusions: Optional[List[str]] = None
    policy_summary: Optional[str] = None
    is_active: Optional[bool] = None


class BenefitRuleOut(BaseModel):
    id: str
    card_tier: str
    benefit_type: str
    eligible_categories: List[str]
    eligible_mccs: List[str]
    min_amount: float
    max_coverage_per_claim: float
    annual_coverage_cap: float
    coverage_window_days: int
    waiting_period_hours: int
    exclusions: List[str]
    policy_summary: str
    is_active: bool
    updated_at: datetime

    class Config:
        from_attributes = True


# --- Layer 3: AI Card Advisor ---
class CardAdvisorRequest(BaseModel):
    user_id: str
    planned_item: str
    category: str
    estimated_amount: float = Field(..., gt=0)
    user_question: Optional[str] = None


class CardComparisonOption(BaseModel):
    card_id: str
    card_name: str
    card_tier: str
    matched_protections: List[str]
    max_protection_coverage: float
    coverage_days: int
    estimated_rewards_value: float
    overall_protection_score: float


class CardAdvisorResponse(BaseModel):
    recommended_card_id: str
    recommended_card_name: str
    options: List[CardComparisonOption]
    explainable_reasoning: str
    policy_citations: List[str]


# --- Layer 3 & 4: AI Claim Co-Pilot & Orchestration ---
class ClaimCreateRequest(BaseModel):
    user_id: str
    twin_id: str
    incident_description: str
    claimed_amount: float = Field(..., gt=0)
    delay_hours: Optional[int] = None


class ClaimActionRequest(BaseModel):
    action: str  # "SUBMIT", "APPROVE", "REJECT", "GENERATE_APPEAL", "CLOSE"
    reviewer_note: Optional[str] = None


class ClaimOut(BaseModel):
    id: str
    user_id: str
    twin_id: str
    benefit_type: str
    incident_description: str
    claimed_amount: float
    claim_readiness_score: float
    fraud_risk_score: float
    fraud_flags: List[str]
    approval_probability: float
    estimated_resolution_hours: int
    prefilled_form: Dict[str, Any]
    missing_documents: List[str]
    ai_explanation: Optional[str] = None
    appeal_draft: Optional[str] = None
    state: str
    audit_log: List[Dict[str, Any]]
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True
