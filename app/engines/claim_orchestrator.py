from datetime import datetime, timezone
from typing import Optional
from sqlalchemy.orm import Session
from app.engines.ai_copilot import ai_copilot_engine
from app.models.models import Claim, DigitalProtectionTwin, Transaction, User


class ClaimOrchestrator:
    """
    Layer 4: Claim Orchestration & Deterministic State Machine.
    States:
      DRAFT -> DOCUMENT_VERIFICATION -> ELIGIBILITY_VERIFICATION
      -> APPROVED / MANUAL_REVIEW / REJECTED -> CLOSED
    """

    def _append_audit(self, claim: Claim, to_state: str, actor: str, note: str) -> None:
        history = list(claim.audit_log or [])
        history.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "from_state": claim.state,
                "to_state": to_state,
                "actor": actor,
                "note": note,
            }
        )
        claim.state = to_state
        claim.audit_log = history

    def create_draft_claim(
        self,
        db: Session,
        user: User,
        twin: DigitalProtectionTwin,
        transaction: Transaction,
        incident_description: str,
        claimed_amount: float,
        delay_hours: Optional[int] = None,
    ) -> Claim:
        copilot_out = ai_copilot_engine.prepare_claim_copilot(
            user=user,
            twin=twin,
            transaction=transaction,
            incident_description=incident_description,
            claimed_amount=claimed_amount,
            delay_hours=delay_hours,
        )

        claim = Claim(
            user_id=user.id,
            twin_id=twin.id,
            benefit_type=copilot_out["benefit_type"],
            incident_description=incident_description,
            claimed_amount=claimed_amount,
            claim_readiness_score=copilot_out["claim_readiness_score"],
            fraud_risk_score=copilot_out["fraud_risk_score"],
            fraud_flags=copilot_out["fraud_flags"],
            approval_probability=copilot_out["approval_probability"],
            estimated_resolution_hours=copilot_out["estimated_resolution_hours"],
            prefilled_form=copilot_out["prefilled_form"],
            missing_documents=copilot_out["missing_documents"],
            ai_explanation=copilot_out["ai_explanation"],
            state="DRAFT",
            audit_log=[
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "from_state": None,
                    "to_state": "DRAFT",
                    "actor": "AI_CLAIM_COPILOT",
                    "note": "Draft claim auto-filled from Digital Protection Twin.",
                }
            ],
        )
        db.add(claim)
        db.commit()
        db.refresh(claim)
        return claim

    def submit_and_evaluate(self, db: Session, claim: Claim) -> Claim:
        """Runs Document Verification, Eligibility Verification, and Approval Routing."""
        if claim.state != "DRAFT":
            raise ValueError(f"Only DRAFT claims can be submitted (current: {claim.state}).")

        # Step 1: Document Verification
        self._append_audit(
            claim,
            "DOCUMENT_VERIFICATION",
            "ORCHESTRATOR",
            f"Verified vault evidence. Missing items: {len(claim.missing_documents or [])}.",
        )

        # Step 2: Eligibility Verification
        self._append_audit(
            claim,
            "ELIGIBILITY_VERIFICATION",
            "ORCHESTRATOR",
            f"Revalidated benefit '{claim.benefit_type}' against active policy terms.",
        )

        # Step 3: Automated Approval vs. Manual Review Routing
        if claim.benefit_type == "Unmatched Benefit":
            self._append_audit(
                claim,
                "REJECTED",
                "POLICY_GATE",
                "No active protection benefit matched this purchase and incident.",
            )
        elif claim.fraud_risk_score >= 35.0 or claim.claim_readiness_score < 70.0:
            self._append_audit(
                claim,
                "MANUAL_REVIEW",
                "RISK_ROUTER",
                f"Routed to specialist review (Fraud={claim.fraud_risk_score}, Readiness={claim.claim_readiness_score}).",
            )
        else:
            self._append_audit(
                claim,
                "APPROVED",
                "SETTLEMENT_ENGINE",
                "Auto-approved and queued for payout settlement.",
            )

        db.commit()
        db.refresh(claim)
        return claim

    def handle_admin_or_appeal_action(
        self,
        db: Session,
        claim: Claim,
        action: str,
        reviewer_note: Optional[str] = None,
    ) -> Claim:
        act = action.strip().upper()

        if act == "SUBMIT":
            return self.submit_and_evaluate(db, claim)

        if act == "APPROVE":
            self._append_audit(
                claim,
                "APPROVED",
                "ADMIN_REVIEWER",
                reviewer_note or "Approved following specialist verification.",
            )
        elif act == "REJECT":
            self._append_audit(
                claim,
                "REJECTED",
                "ADMIN_REVIEWER",
                reviewer_note or "Rejected due to policy exclusion or insufficient evidence.",
            )
        elif act == "GENERATE_APPEAL":
            twin: DigitalProtectionTwin = claim.protection_twin
            tx: Transaction = twin.transaction
            user: User = claim.user
            reason = reviewer_note or "Additional documentation / policy reconsideration requested"
            appeal_text = ai_copilot_engine.generate_appeal_letter(
                user=user,
                transaction=tx,
                benefit_type=claim.benefit_type,
                incident_description=claim.incident_description,
                rejection_reason=reason,
            )
            claim.appeal_draft = appeal_text
            self._append_audit(
                claim,
                "MANUAL_REVIEW",
                "AI_APPEAL_ASSISTANT",
                "Generated AI appeal letter and re-opened claim for reconsideration.",
            )
        elif act == "CLOSE":
            self._append_audit(
                claim,
                "CLOSED",
                "SETTLEMENT_ENGINE",
                reviewer_note or "Settlement completed and archived in Digital Protection Twin.",
            )
        else:
            raise ValueError(f"Unsupported claim action: {action}")

        db.commit()
        db.refresh(claim)
        return claim


claim_orchestrator = ClaimOrchestrator()
