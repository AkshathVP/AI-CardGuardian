import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from openai import OpenAI
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.engines.benefit_engine import benefit_matching_engine
from app.models.models import (
    CreditCard,
    DigitalProtectionTwin,
    PolicyChunk,
    Transaction,
    User,
)

logger = logging.getLogger(__name__)
settings = get_settings()


class AICoPilotEngine:
    """
    Layer 3:
    - Semantic Policy Search (pgvector) + AI Card Decision Assistant
    - Incident Understanding & Benefit Maximization
    - Pre-Claim Fraud & Risk Scoring Engine
    - Claim Readiness Scoring & Automatic Claim Pre-Fill
    - AI Appeal Assistant
    """

    def __init__(self) -> None:
        self.has_llm = bool(
            settings.OPENAI_API_KEY
            and not settings.OPENAI_API_KEY.startswith("your_")
        )
        self.client = (
            OpenAI(
                api_key=settings.OPENAI_API_KEY,
                base_url=settings.OPENAI_BASE_URL,
            )
            if self.has_llm
            else None
        )

    def get_embedding(self, text_input: str) -> List[float]:
        """Generate 1536-dim embedding via API or deterministic fallback hash vector."""
        if self.client:
            try:
                resp = self.client.embeddings.create(
                    model=settings.EMBEDDING_MODEL,
                    input=text_input,
                )
                return resp.data[0].embedding
            except Exception as exc:
                logger.warning("Embedding API failed, using local fallback: %s", exc)

        # Deterministic 1536-d pseudo-embedding so pgvector queries still run offline
        digest = hashlib.sha256(text_input.lower().encode("utf-8")).digest()
        vec = []
        for i in range(1536):
            byte_val = digest[i % len(digest)]
            vec.append(((byte_val / 255.0) * 2.0) - 1.0)
        return vec

    def semantic_policy_search(
        self,
        db: Session,
        query_text: str,
        card_tier: Optional[str] = None,
        limit: int = 3,
    ) -> List[PolicyChunk]:
        query_vec = self.get_embedding(query_text)
        q = db.query(PolicyChunk).filter(PolicyChunk.embedding.isnot(None))
        if card_tier:
            q = q.filter(PolicyChunk.card_tier.ilike(card_tier))
        return q.order_by(PolicyChunk.embedding.cosine_distance(query_vec)).limit(limit).all()

    def recommend_best_card(
        self,
        db: Session,
        user: User,
        planned_item: str,
        category: str,
        estimated_amount: float,
        user_question: Optional[str] = None,
    ) -> Dict[str, Any]:
        active_rules = benefit_matching_engine.get_active_rules(db)
        cat_lower = category.strip().lower()
        options: List[Dict[str, Any]] = []

        for card in user.cards:
            if not card.is_active:
                continue

            matched_types: List[str] = []
            max_cov = 0.0
            max_days = 0

            for rule in active_rules:
                if rule["card_tier"].lower() != card.card_tier.lower():
                    continue
                rule_cats = [c.lower() for c in rule["eligible_categories"]]
                if cat_lower in rule_cats or "all" in rule_cats:
                    if estimated_amount >= rule["min_amount"]:
                        matched_types.append(rule["benefit_type"])
                        covered = min(estimated_amount, rule["max_coverage_per_claim"])
                        max_cov = max(max_cov, covered)
                        max_days = max(max_days, rule["coverage_window_days"])

            rewards_val = round(estimated_amount * (card.base_reward_rate / 100.0), 2)
            # Weighted protection + rewards value score
            score = round((max_cov * 0.75) + (max_days * 0.5) + (rewards_val * 2.0), 2)

            options.append(
                {
                    "card_id": card.id,
                    "card_name": card.card_name,
                    "card_tier": card.card_tier,
                    "matched_protections": matched_types,
                    "max_protection_coverage": round(max_cov, 2),
                    "coverage_days": max_days,
                    "estimated_rewards_value": rewards_val,
                    "overall_protection_score": score,
                }
            )

        options.sort(key=lambda x: x["overall_protection_score"], reverse=True)
        best = options[0]

        search_prompt = user_question or f"{planned_item} {category} protection coverage"
        chunks = self.semantic_policy_search(db, search_prompt, card_tier=best["card_tier"], limit=2)
        citations = [f"[{c.source_document} - {c.benefit_type}]: {c.content[:180]}..." for c in chunks]

        reasoning = self._generate_card_explanation(
            planned_item=planned_item,
            estimated_amount=estimated_amount,
            options=options,
            citations=citations,
            user_question=user_question,
        )

        return {
            "recommended_card_id": best["card_id"],
            "recommended_card_name": best["card_name"],
            "options": options,
            "explainable_reasoning": reasoning,
            "policy_citations": citations,
        }

    def _generate_card_explanation(
        self,
        planned_item: str,
        estimated_amount: float,
        options: List[Dict[str, Any]],
        citations: List[str],
        user_question: Optional[str],
    ) -> str:
        best = options[0]
        fallback = (
            f"Recommended: {best['card_name']} for your ${estimated_amount:,.2f} {planned_item}. "
            f"It activates {', '.join(best['matched_protections']) or 'base rewards'} with up to "
            f"${best['max_protection_coverage']:,.2f} in coverage for {best['coverage_days']} days, "
            f"plus ${best['estimated_rewards_value']:,.2f} in estimated rewards."
        )
        if not self.client:
            return fallback

        try:
            prompt = (
                f"User planned purchase: {planned_item} (${estimated_amount:,.2f}). "
                f"Question: {user_question or 'Which card covers this best?'}\n"
                f"Card comparison data: {json.dumps(options)}\n"
                f"Policy excerpts: {json.dumps(citations)}\n"
                "Write a clear, concise 3-sentence explainable AI recommendation comparing the top card "
                "against alternatives, highlighting protection coverage limits, duration, and trade-offs."
            )
            resp = self.client.chat.completions.create(
                model=settings.LLM_MODEL,
                messages=[
                    {"role": "system", "content": "You are CardGuardian AI, a transparent financial protection advisor."},
                    {"role": "user", "content": prompt},
                ],
                max_completion_tokens=250,
            )
            return resp.choices[0].message.content or fallback
        except Exception as exc:
            logger.warning("LLM explanation failed, using fallback: %s", exc)
            return fallback

    def prepare_claim_copilot(
        self,
        user: User,
        twin: DigitalProtectionTwin,
        transaction: Transaction,
        incident_description: str,
        claimed_amount: float,
        delay_hours: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Executes Incident Understanding, Fraud & Risk Scoring (BEFORE Claim Draft),
        Claim Readiness Scoring, Benefit Maximization, and Automatic Claim Pre-Fill.
        """
        benefits = twin.activated_benefits or []
        selected_benefit = self._match_incident_to_benefit(incident_description, benefits)

        benefit_type = selected_benefit["benefit_type"] if selected_benefit else "Unmatched Benefit"
        max_eligible = selected_benefit["covered_amount"] if selected_benefit else 0.0
        waiting_hours = selected_benefit.get("waiting_period_hours", 0) if selected_benefit else 0

        # 1. Fraud & Risk Scoring Engine (0-100; lower = cleaner)
        fraud_score = 10.0
        fraud_flags: List[str] = []

        if claimed_amount > transaction.amount:
            fraud_score += 45.0
            fraud_flags.append("CLAIMED_AMOUNT_EXCEEDS_TRANSACTION")

        if max_eligible > 0 and claimed_amount > max_eligible:
            fraud_score += 20.0
            fraud_flags.append("EXCEEDS_POLICY_COVERAGE_CAP")

        if waiting_hours > 0 and (delay_hours is None or delay_hours < waiting_hours):
            fraud_score += 25.0
            fraud_flags.append(f"BELOW_WAITING_PERIOD_{waiting_hours}H")

        if not twin.vault_documents:
            fraud_score += 10.0
            fraud_flags.append("NO_RECEIPT_IN_DIGITAL_VAULT")

        fraud_score = min(100.0, fraud_score)

        # 2. Claim Readiness Scoring & Missing Document Detection
        missing_docs: List[str] = []
        readiness = 100.0

        if not selected_benefit:
            readiness -= 50.0
            missing_docs.append("Eligible activated protection rule for this incident")

        if not twin.vault_documents:
            readiness -= 25.0
            missing_docs.append("Itemized purchase receipt or invoice in Digital Vault")

        if "delay" in benefit_type.lower() and (delay_hours is None or delay_hours < waiting_hours):
            readiness -= 20.0
            missing_docs.append(f"Carrier delay confirmation showing >= {waiting_hours} hours delay")

        if any(w in incident_description.lower() for w in ["stolen", "theft", "robbed"]):
            missing_docs.append("Official police incident report number")
            readiness -= 10.0

        readiness = max(0.0, readiness)

        # 3. Approval Probability & Resolution Forecast
        approval_prob = round(max(5.0, min(98.0, (readiness * 0.65) + ((100.0 - fraud_score) * 0.35))), 1)
        est_hours = 2 if (fraud_score < 30 and readiness >= 80) else 48

        # 4. Automatic Claim Pre-Fill Engine
        approved_payout = round(min(claimed_amount, max_eligible), 2)
        prefilled_form = {
            "policy_type": benefit_type,
            "claimant_name": user.full_name,
            "claimant_email": user.email,
            "card_used": transaction.card.card_name if transaction.card else "Card on file",
            "merchant_name": transaction.merchant_name,
            "purchase_date": transaction.transaction_time.isoformat(),
            "original_purchase_amount": transaction.amount,
            "claimed_amount": claimed_amount,
            "eligible_payout_cap": approved_payout,
            "incident_summary": incident_description,
            "attached_vault_documents": [d["original_filename"] for d in (twin.vault_documents or [])],
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

        explanation = (
            f"Matched '{benefit_type}' on {transaction.merchant_name} (${transaction.amount:,.2f}). "
            f"Eligible payout is up to ${approved_payout:,.2f}. "
            f"Claim Readiness Score: {readiness:.0f}/100 | Fraud Risk Score: {fraud_score:.0f}/100."
        )

        return {
            "benefit_type": benefit_type,
            "claim_readiness_score": readiness,
            "fraud_risk_score": fraud_score,
            "fraud_flags": fraud_flags,
            "approval_probability": approval_prob,
            "estimated_resolution_hours": est_hours,
            "prefilled_form": prefilled_form,
            "missing_documents": missing_docs,
            "ai_explanation": explanation,
        }

    def _match_incident_to_benefit(
        self,
        description: str,
        benefits: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        if not benefits:
            return None

        desc = description.lower()
        keyword_map = [
            (["delay", "flight", "airline", "layover", "missed connection"], "Travel-Delay Insurance"),
            (["warranty", "malfunction", "stopped working", "defect", "motherboard", "battery"], "Extended Warranty"),
            (["return", "refund", "store refused", "exchange"], "Return Protection"),
            (["dropped", "cracked", "damaged", "accidental", "stolen", "theft", "lost"], "Purchase Protection"),
        ]

        for keywords, target_type in keyword_map:
            if any(k in desc for k in keywords):
                for b in benefits:
                    if target_type.lower() in b["benefit_type"].lower():
                        return b

        # Default to the benefit with highest covered amount
        return max(benefits, key=lambda b: b.get("covered_amount", 0.0))

    def generate_appeal_letter(
        self,
        user: User,
        transaction: Transaction,
        benefit_type: str,
        incident_description: str,
        rejection_reason: str,
    ) -> str:
        fallback = (
            f"Subject: Formal Claim Reconsideration Request – {benefit_type} ({transaction.merchant_name})\n\n"
            f"Dear Card Benefits Claims Adjudication Team,\n\n"
            f"I am requesting a formal review of my {benefit_type} claim regarding my purchase at "
            f"{transaction.merchant_name} for ${transaction.amount:,.2f} on {transaction.transaction_time.date()}.\n\n"
            f"Incident Summary: {incident_description}\n"
            f"Addressed Issue ({rejection_reason}): Supporting itemized documentation and proof of incident "
            f"from my Digital Protection Twin have been attached for verification under my active policy terms.\n\n"
            f"Sincerely,\n{user.full_name}"
        )
        if not self.client:
            return fallback

        try:
            prompt = (
                f"Write a concise, persuasive credit card benefit claim appeal letter.\n"
                f"Cardholder: {user.full_name}\nMerchant: {transaction.merchant_name} (${transaction.amount:,.2f})\n"
                f"Benefit: {benefit_type}\nIncident: {incident_description}\n"
                f"Hold-up/Denial Reason: {rejection_reason}"
            )
            resp = self.client.chat.completions.create(
                model=settings.LLM_MODEL,
                messages=[
                    {"role": "system", "content": "You are an expert consumer financial advocate drafting clear claim appeals."},
                    {"role": "user", "content": prompt},
                ],
                max_completion_tokens=350,
            )
            return resp.choices[0].message.content or fallback
        except Exception as exc:
            logger.warning("Appeal generation failed, using fallback: %s", exc)
            return fallback


ai_copilot_engine = AICoPilotEngine()
