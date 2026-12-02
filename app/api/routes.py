from datetime import datetime, timezone
from typing import Any, Dict, List
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.engines.ai_copilot import ai_copilot_engine
from app.engines.benefit_engine import benefit_matching_engine
from app.engines.claim_orchestrator import claim_orchestrator
from app.models.models import (
    BenefitRule,
    Claim,
    CreditCard,
    DigitalProtectionTwin,
    Transaction,
    User,
)
from app.models.schemas import (
    BenefitRuleCreate,
    BenefitRuleOut,
    BenefitRuleUpdate,
    CardAdvisorRequest,
    CardAdvisorResponse,
    ClaimActionRequest,
    ClaimCreateRequest,
    ClaimOut,
    ProtectionTwinOut,
    TransactionIngestRequest,
    TransactionOut,
    UserOut,
)
from app.services.cache_service import cache_service
from app.services.ocr_service import document_parser_service

router = APIRouter()


# --- Health & Demo User Context ---
@router.get("/health")
def health_check() -> Dict[str, Any]:
    return {
        "status": "ok",
        "service": "CardGuardian AI",
        "redis_connected": cache_service.available,
        "llm_configured": ai_copilot_engine.has_llm,
    }


@router.get("/users/default", response_model=UserOut)
def get_default_user(db: Session = Depends(get_db)):
    user = db.query(User).first()
    if not user:
        raise HTTPException(status_code=404, detail="No user found. Seed database first.")
    return user


# --- Dashboard & Analytics Summary ---
@router.get("/dashboard/{user_id}")
def get_dashboard_summary(user_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    transactions = (
        db.query(Transaction)
        .filter(Transaction.user_id == user_id)
        .order_by(Transaction.transaction_time.desc())
        .all()
    )
    claims = (
        db.query(Claim)
        .filter(Claim.user_id == user_id)
        .order_by(Claim.created_at.desc())
        .all()
    )

    detected_count = 0
    total_protected_value = 0.0
    active_timelines = []

    for tx in transactions:
        twin = tx.protection_twin
        if twin and twin.activated_benefits:
            detected_count += len(twin.activated_benefits)
            total_protected_value += twin.max_protected_value
            for m in twin.timeline_milestones or []:
                active_timelines.append(
                    {
                        "twin_id": twin.id,
                        "transaction_id": tx.id,
                        "merchant": tx.merchant_name,
                        "amount": tx.amount,
                        "card": tx.card.card_name if tx.card else "",
                        **m,
                    }
                )

    active_claims = [c for c in claims if c.state not in {"CLOSED", "REJECTED"}]
    recovered_value = sum(c.claimed_amount for c in claims if c.state in {"APPROVED", "CLOSED"})

    return {
        "user": {"id": user.id, "full_name": user.full_name, "email": user.email},
        "kpis": {
            "benefits_detected": detected_count,
            "total_protected_value": round(total_protected_value, 2),
            "estimated_value_recovered": round(recovered_value, 2),
            "active_claims_in_progress": len(active_claims),
            "total_transactions": len(transactions),
        },
        "timelines": active_timelines,
    }


# --- Layer 1 & 2: Real-Time Transaction Ingestion & Benefit Activation ---
@router.post("/transactions/ingest", response_model=TransactionOut)
def ingest_transaction(payload: TransactionIngestRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == payload.user_id).first()
    card = db.query(CreditCard).filter(CreditCard.id == payload.card_id).first()
    if not user or not card:
        raise HTTPException(status_code=404, detail="Invalid user_id or card_id")

    tx_time = payload.transaction_time or datetime.now(timezone.utc)
    tx = Transaction(
        user_id=user.id,
        card_id=card.id,
        merchant_name=payload.merchant_name,
        merchant_category=payload.merchant_category,
        mcc=payload.mcc,
        amount=payload.amount,
        currency=payload.currency,
        location=payload.location,
        transaction_time=tx_time,
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)

    # Layer 1: Publish event to Redis Stream
    cache_service.publish_transaction_event(
        {
            "transaction_id": tx.id,
            "user_id": user.id,
            "card_tier": card.card_tier,
            "merchant": tx.merchant_name,
            "category": tx.merchant_category,
            "mcc": tx.mcc,
            "amount": tx.amount,
        }
    )

    # Layer 2: Deterministic Benefit Matching & Digital Protection Twin Generation
    benefit_matching_engine.evaluate_and_activate(db, tx, user, card)
    db.refresh(tx)
    return tx


@router.get("/transactions/{user_id}", response_model=List[TransactionOut])
def list_user_transactions(user_id: str, db: Session = Depends(get_db)):
    return (
        db.query(Transaction)
        .filter(Transaction.user_id == user_id)
        .order_by(Transaction.transaction_time.desc())
        .all()
    )


# --- Digital Protection Twin: Digital Vault Document Upload ---
@router.post("/twins/{twin_id}/documents", response_model=ProtectionTwinOut)
async def upload_vault_document(
    twin_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    twin = db.query(DigitalProtectionTwin).filter(DigitalProtectionTwin.id == twin_id).first()
    if not twin:
        raise HTTPException(status_code=404, detail="Digital Protection Twin not found")

    content = await file.read()
    parsed_doc = document_parser_service.save_and_parse(
        filename=file.filename or "receipt.pdf",
        file_bytes=content,
    )

    docs = list(twin.vault_documents or [])
    docs.append(parsed_doc)
    twin.vault_documents = docs

    meta = dict(twin.purchase_metadata or {})
    if parsed_doc.get("extracted_fields"):
        meta["latest_ocr_extraction"] = parsed_doc["extracted_fields"]
    twin.purchase_metadata = meta

    db.commit()
    db.refresh(twin)
    return twin


# --- Layer 3: AI Card Decision Assistant ---
@router.post("/advisor/recommend", response_model=CardAdvisorResponse)
def get_card_recommendation(payload: CardAdvisorRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == payload.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.cards:
        raise HTTPException(status_code=400, detail="User has no cards in wallet")

    return ai_copilot_engine.recommend_best_card(
        db=db,
        user=user,
        planned_item=payload.planned_item,
        category=payload.category,
        estimated_amount=payload.estimated_amount,
        user_question=payload.user_question,
    )


# --- Layer 3 & 4: AI Claim Co-Pilot & Claim State Machine ---
@router.post("/claims/draft", response_model=ClaimOut)
def draft_claim_with_copilot(payload: ClaimCreateRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == payload.user_id).first()
    twin = (
        db.query(DigitalProtectionTwin)
        .filter(DigitalProtectionTwin.id == payload.twin_id)
        .first()
    )
    if not user or not twin:
        raise HTTPException(status_code=404, detail="User or Digital Protection Twin not found")

    return claim_orchestrator.create_draft_claim(
        db=db,
        user=user,
        twin=twin,
        transaction=twin.transaction,
        incident_description=payload.incident_description,
        claimed_amount=payload.claimed_amount,
        delay_hours=payload.delay_hours,
    )


@router.post("/claims/{claim_id}/action", response_model=ClaimOut)
def execute_claim_action(
    claim_id: str,
    payload: ClaimActionRequest,
    db: Session = Depends(get_db),
):
    claim = db.query(Claim).filter(Claim.id == claim_id).first()
    if not claim:
        raise HTTPException(status_code=404, detail="Claim not found")

    try:
        return claim_orchestrator.handle_admin_or_appeal_action(
            db=db,
            claim=claim,
            action=payload.action,
            reviewer_note=payload.reviewer_note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/claims/{user_id}", response_model=List[ClaimOut])
def list_user_claims(user_id: str, db: Session = Depends(get_db)):
    return (
        db.query(Claim)
        .filter(Claim.user_id == user_id)
        .order_by(Claim.created_at.desc())
        .all()
    )


# --- Admin / Issuer Console: Rules Engine Editor & Operational Metrics ---
@router.get("/admin/metrics")
def get_admin_console_metrics(db: Session = Depends(get_db)) -> Dict[str, Any]:
    all_claims = db.query(Claim).all()
    total = len(all_claims)
    auto_approved = sum(1 for c in all_claims if c.state in {"APPROVED", "CLOSED"} and c.fraud_risk_score < 35.0)
    fraud_flagged = sum(1 for c in all_claims if c.fraud_risk_score >= 35.0)
    avg_hours = round(
        sum(c.estimated_resolution_hours for c in all_claims) / total, 1
    ) if total else 0.0

    by_benefit: Dict[str, int] = {}
    for c in all_claims:
        by_benefit[c.benefit_type] = by_benefit.get(c.benefit_type, 0) + 1

    return {
        "total_claims": total,
        "auto_approval_rate_pct": round((auto_approved / total) * 100, 1) if total else 100.0,
        "avg_processing_hours": avg_hours,
        "fraud_flags_raised": fraud_flagged,
        "claims_by_benefit": by_benefit,
        "claims": [
            {
                "id": c.id,
                "benefit_type": c.benefit_type,
                "claimed_amount": c.claimed_amount,
                "readiness": c.claim_readiness_score,
                "fraud_risk": c.fraud_risk_score,
                "state": c.state,
            }
            for c in all_claims
        ],
    }


@router.get("/admin/rules", response_model=List[BenefitRuleOut])
def list_benefit_rules(db: Session = Depends(get_db)):
    return db.query(BenefitRule).order_by(BenefitRule.card_tier, BenefitRule.benefit_type).all()


@router.post("/admin/rules", response_model=BenefitRuleOut)
def create_benefit_rule(payload: BenefitRuleCreate, db: Session = Depends(get_db)):
    rule = BenefitRule(**payload.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    cache_service.invalidate_rules_cache()
    return rule


@router.patch("/admin/rules/{rule_id}", response_model=BenefitRuleOut)
def update_benefit_rule(
    rule_id: str,
    payload: BenefitRuleUpdate,
    db: Session = Depends(get_db),
):
    rule = db.query(BenefitRule).filter(BenefitRule.id == rule_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Benefit rule not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(rule, field, value)

    db.commit()
    db.refresh(rule)
    cache_service.invalidate_rules_cache()
    return rule
