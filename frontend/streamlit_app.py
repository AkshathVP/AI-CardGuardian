import os
import httpx
import pandas as pd
import plotly.express as px
import streamlit as st

API_BASE = os.getenv("API_BASE_URL", "http://localhost:8000") + "/api/v1"

st.set_page_config(
    page_title="CardGuardian AI",
    page_icon="🛡️",
    layout="wide",
)

st.title("🛡️ CardGuardian AI")
st.caption("Every purchase protected. Every benefit activated. Every future decision made smarter.")


def api_get(path: str):
    with httpx.Client(timeout=20.0) as client:
        resp = client.get(f"{API_BASE}{path}")
        resp.raise_for_status()
        return resp.json()


def api_post(path: str, payload: dict):
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(f"{API_BASE}{path}", json=payload)
        resp.raise_for_status()
        return resp.json()


def api_patch(path: str, payload: dict):
    with httpx.Client(timeout=20.0) as client:
        resp = client.patch(f"{API_BASE}{path}", json=payload)
        resp.raise_for_status()
        return resp.json()


try:
    user = api_get("/users/default")
except Exception as exc:
    st.error(
        f"Cannot reach FastAPI backend at `{API_BASE}`. "
        f"Start the backend with `uvicorn app.main:app --reload` first.\n\nDetails: {exc}"
    )
    st.stop()

user_id = user["id"]
cards = user.get("cards", [])
card_lookup = {f"{c['card_name']} (•••• {c['last_four']})": c["id"] for c in cards}

# --- Sidebar: Live Transaction Swipe Simulator (Layer 1 Webhook Trigger) ---
with st.sidebar:
    st.header(f"👤 {user['full_name']}")
    st.write(f"Wallet: **{len(cards)} Active Cards**")
    st.divider()
    st.subheader("💳 Simulate Real-Time Purchase")
    with st.form("simulate_tx_form"):
        selected_card_label = st.selectbox("Card Used", list(card_lookup.keys()))
        merchant = st.text_input("Merchant Name", value="Apple Store Fifth Ave")
        category = st.selectbox(
            "Merchant Category",
            ["electronics", "airlines", "retail", "appliances", "dining"],
        )
        mcc_defaults = {
            "electronics": "5732",
            "airlines": "4511",
            "retail": "5651",
            "appliances": "5722",
            "dining": "5812",
        }
        mcc = st.text_input("MCC Code", value=mcc_defaults[category])
        amount = st.number_input("Purchase Amount ($)", min_value=1.0, value=1299.0, step=50.0)
        submitted_tx = st.form_submit_button("Trigger Purchase Event", use_container_width=True)

        if submitted_tx:
            res = api_post(
                "/transactions/ingest",
                {
                    "user_id": user_id,
                    "card_id": card_lookup[selected_card_label],
                    "merchant_name": merchant,
                    "merchant_category": category,
                    "mcc": mcc,
                    "amount": amount,
                },
            )
            twin = res.get("protection_twin") or {}
            st.success(twin.get("explainability_summary", "Transaction processed!"))
            st.rerun()

tabs = st.tabs(
    [
        "📊 Dashboard",
        "🤖 AI Card Advisor",
        "⏳ Protection Timeline & Vault",
        "📝 AI Claim Assistant",
        "⚙️ Admin / Issuer Console",
    ]
)

# ==========================================
# TAB 1: DASHBOARD
# ==========================================
with tabs[0]:
    dash = api_get(f"/dashboard/{user_id}")
    kpis = dash["kpis"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Benefits Auto-Activated", kpis["benefits_detected"])
    c2.metric("Total Protected Value", f"${kpis['total_protected_value']:,.2f}")
    c3.metric("Estimated Value Recovered", f"${kpis['estimated_value_recovered']:,.2f}")
    c4.metric("Active Claims in Progress", kpis["active_claims_in_progress"])

    st.subheader("Recent Protected Purchases & Active Windows")
    timelines = dash.get("timelines", [])
    if timelines:
        df_tl = pd.DataFrame(timelines)[
            [
                "merchant",
                "card",
                "amount",
                "benefit_type",
                "days_remaining",
                "total_window_days",
                "window_status",
            ]
        ]
        st.dataframe(df_tl, use_container_width=True, hide_index=True)

        fig = px.bar(
            df_tl,
            x="merchant",
            y="days_remaining",
            color="benefit_type",
            title="Remaining Protection Window (Days) by Purchase",
            labels={"days_remaining": "Days Remaining", "merchant": "Purchase"},
        )
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No active protection timelines yet. Simulate a purchase in the sidebar!")

# ==========================================
# TAB 2: AI CARD ADVISOR
# ==========================================
with tabs[1]:
    st.subheader("Pre-Purchase AI Card Decision Assistant")
    st.write("Compare protection coverage, coverage windows, and rewards across every card in your wallet before you buy.")

    col_a, col_b, col_c = st.columns([2, 1, 1])
    planned_item = col_a.text_input("Planned Purchase", value="MacBook Pro 14-inch")
    planned_cat = col_b.selectbox(
        "Category",
        ["electronics", "airlines", "retail", "appliances"],
        key="advisor_cat",
    )
    planned_amt = col_c.number_input("Estimated Price ($)", min_value=10.0, value=1200.0, step=50.0)
    user_q = st.text_input(
        "Ask a specific coverage question",
        value="Which of my cards gives the best protection coverage for this $1,200 laptop?",
    )

    if st.button("Analyze Best Card", type="primary"):
        rec = api_post(
            "/advisor/recommend",
            {
                "user_id": user_id,
                "planned_item": planned_item,
                "category": planned_cat,
                "estimated_amount": planned_amt,
                "user_question": user_q,
            },
        )
        st.success(f"**Recommended Card:** {rec['recommended_card_name']}")
        st.info(rec["explainable_reasoning"])

        st.markdown("#### Side-by-Side Wallet Comparison")
        opt_cols = st.columns(len(rec["options"]))
        for idx, opt in enumerate(rec["options"]):
            with opt_cols[idx]:
                badge = " ⭐ RECOMMENDED" if opt["card_id"] == rec["recommended_card_id"] else ""
                st.markdown(f"**{opt['card_name']}{badge}**")
                st.write(f"Protections: {', '.join(opt['matched_protections']) or 'None'}")
                st.write(f"Max Coverage: **${opt['max_protection_coverage']:,.2f}**")
                st.write(f"Coverage Window: **{opt['coverage_days']} days**")
                st.write(f"Est. Rewards: **${opt['estimated_rewards_value']:,.2f}**")

        if rec.get("policy_citations"):
            with st.expander("Verified Policy Excerpts (pgvector Semantic Search)"):
                for cite in rec["policy_citations"]:
                    st.caption(cite)

# ==========================================
# TAB 3: PROTECTION TIMELINE & DIGITAL VAULT
# ==========================================
with tabs[2]:
    st.subheader("Digital Protection Twins & Receipt Vault")
    txs = api_get(f"/transactions/{user_id}")

    for tx in txs:
        twin = tx.get("protection_twin")
        if not twin:
            continue
        header = (
            f"{tx['merchant_name']} — ${tx['amount']:,.2f} | "
            f"Status: {twin['activation_status']} | "
            f"Max Coverage: ${twin['max_protected_value']:,.2f}"
        )
        with st.expander(header):
            st.write(twin.get("explainability_summary", ""))
            if twin.get("timeline_milestones"):
                st.markdown("**Active Protection Countdown:**")
                for m in twin["timeline_milestones"]:
                    pct = min(1.0, max(0.0, m["days_remaining"] / max(1, m["total_window_days"])))
                    st.write(
                        f"- **{m['benefit_type']}**: `{m['days_remaining']}` of `{m['total_window_days']}` days remaining "
                        f"(Expires: {m['expires_on'][:10]})"
                    )
                    st.progress(pct)

            st.markdown("**Digital Vault Documents (Receipts / Invoices / Warranties):**")
            docs = twin.get("vault_documents", [])
            if docs:
                for d in docs:
                    st.caption(f"📄 {d['original_filename']} ({d['ocr_status']}) — Extracted: {d.get('extracted_fields', {})}")
            else:
                st.caption("No documents uploaded to this twin yet.")

            uploaded = st.file_uploader(
                f"Upload Receipt/Invoice for {tx['merchant_name']}",
                type=["pdf", "png", "jpg", "jpeg", "txt"],
                key=f"upload_{twin['id']}",
            )
            if uploaded and st.button("Parse & Attach to Digital Twin", key=f"btn_{twin['id']}"):
                with httpx.Client(timeout=30.0) as client:
                    files = {"file": (uploaded.name, uploaded.getvalue(), uploaded.type or "application/octet-stream")}
                    r = client.post(f"{API_BASE}/twins/{twin['id']}/documents", files=files)
                    r.raise_for_status()
                st.success("Receipt parsed and saved to Digital Protection Twin!")
                st.rerun()

# ==========================================
# TAB 4: AI CLAIM ASSISTANT
# ==========================================
with tabs[3]:
    st.subheader("Conversational AI Claim Co-Pilot")
    txs = api_get(f"/transactions/{user_id}")
    protected_txs = [t for t in txs if t.get("protection_twin") and t["protection_twin"].get("activated_benefits")]

    if protected_txs:
        tx_options = {
            f"{t['merchant_name']} (${t['amount']:,.2f})": t
            for t in protected_txs
        }
        chosen_label = st.selectbox("Select Protected Purchase", list(tx_options.keys()))
        chosen_tx = tx_options[chosen_label]
        chosen_twin = chosen_tx["protection_twin"]

        incident_desc = st.text_area(
            "Describe what happened in plain language",
            value="I accidentally dropped my laptop on the floor and the screen cracked completely.",
        )
        col_amt, col_delay = st.columns(2)
        claim_amt = col_amt.number_input(
            "Claimed Amount ($)",
            min_value=1.0,
            value=float(chosen_tx["amount"]),
        )
        delay_hrs = col_delay.number_input(
            "Flight Delay Hours (if travel claim, else 0)",
            min_value=0,
            value=0,
        )

        if st.button("Generate AI Pre-Filled Claim Draft", type="primary"):
            draft = api_post(
                "/claims/draft",
                {
                    "user_id": user_id,
                    "twin_id": chosen_twin["id"],
                    "incident_description": incident_desc,
                    "claimed_amount": claim_amt,
                    "delay_hours": delay_hrs if delay_hrs > 0 else None,
                },
            )
            st.success("AI Claim Draft generated!")
            st.rerun()

    st.divider()
    st.subheader("Your Claims & State Machine Tracker")
    claims = api_get(f"/claims/{user_id}")
    if not claims:
        st.info("No claims drafted yet.")
    for cl in claims:
        with st.expander(
            f"Claim #{cl['id'][:8]} | {cl['benefit_type']} — ${cl['claimed_amount']:,.2f} | State: {cl['state']}",
            expanded=True,
        ):
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("State", cl["state"])
            m2.metric("Claim Readiness", f"{cl['claim_readiness_score']:.0f}/100")
            m3.metric("Fraud Risk Score", f"{cl['fraud_risk_score']:.0f}/100")
            m4.metric("Approval Odds", f"{cl['approval_probability']:.1f}%")

            st.write(cl.get("ai_explanation", ""))
            if cl.get("missing_documents"):
                st.warning(f"Missing Evidence: {', '.join(cl['missing_documents'])}")
            if cl.get("fraud_flags"):
                st.error(f"Risk Flags: {', '.join(cl['fraud_flags'])}")

            st.json(cl.get("prefilled_form", {}), expanded=False)

            b1, b2, b3 = st.columns(3)
            if cl["state"] == "DRAFT":
                if b1.button("🚀 Submit Claim to Orchestrator", key=f"sub_{cl['id']}"):
                    api_post(f"/claims/{cl['id']}/action", {"action": "SUBMIT"})
                    st.rerun()
            if cl["state"] in {"REJECTED", "MANUAL_REVIEW"}:
                if b2.button("✍️ Generate AI Appeal Letter", key=f"app_{cl['id']}"):
                    api_post(
                        f"/claims/{cl['id']}/action",
                        {"action": "GENERATE_APPEAL", "reviewer_note": "Submitted additional vault proof"},
                    )
                    st.rerun()
            if cl["state"] == "APPROVED":
                if b3.button("✅ Settle & Close Claim", key=f"cls_{cl['id']}"):
                    api_post(f"/claims/{cl['id']}/action", {"action": "CLOSE"})
                    st.rerun()

            if cl.get("appeal_draft"):
                st.text_area("AI-Generated Appeal Letter", value=cl["appeal_draft"], height=180, key=f"ta_{cl['id']}")

# ==========================================
# TAB 5: ADMIN / ISSUER CONSOLE
# ==========================================
with tabs[4]:
    st.subheader("Issuer Operations & Live Benefit Rules Engine")
    metrics = api_get("/admin/metrics")

    a1, a2, a3, a4 = st.columns(4)
    a1.metric("Total Claims", metrics["total_claims"])
    a2.metric("Auto-Approval Rate", f"{metrics['auto_approval_rate_pct']}%")
    a3.metric("Avg Est. Processing", f"{metrics['avg_processing_hours']} hrs")
    a4.metric("Fraud Flags Raised", metrics["fraud_flags_raised"])

    if metrics["claims"]:
        st.markdown("#### Claims Adjudication Queue")
        for item in metrics["claims"]:
            qc1, qc2, qc3, qc4, qc5 = st.columns([2, 1, 1, 1, 2])
            qc1.write(f"**{item['benefit_type']}** (${item['claimed_amount']:,.2f})")
            qc2.write(f"Readiness: {item['readiness']:.0f}")
            qc3.write(f"Risk: {item['fraud_risk']:.0f}")
            qc4.write(f"`{item['state']}`")
            with qc5:
                if item["state"] == "MANUAL_REVIEW":
                    if st.button("Approve", key=f"adm_app_{item['id']}"):
                        api_post(f"/claims/{item['id']}/action", {"action": "APPROVE"})
                        st.rerun()
                    if st.button("Reject", key=f"adm_rej_{item['id']}"):
                        api_post(f"/claims/{item['id']}/action", {"action": "REJECT"})
                        st.rerun()

    st.divider()
    st.markdown("#### Editable PostgreSQL Benefit Rules")
    rules = api_get("/admin/rules")
    st.dataframe(
        pd.DataFrame(rules)[
            [
                "card_tier",
                "benefit_type",
                "eligible_categories",
                "max_coverage_per_claim",
                "coverage_window_days",
                "waiting_period_hours",
                "is_active",
            ]
        ],
        use_container_width=True,
        hide_index=True,
    )

    with st.expander("➕ Add New Benefit Rule to PostgreSQL"):
        with st.form("new_rule_form"):
            r_tier = st.selectbox("Card Tier", ["Platinum", "Gold", "Everyday"])
            r_type = st.text_input("Benefit Type", value="Price Protection")
            r_cats = st.text_input("Eligible Categories (comma-separated)", value="electronics, retail")
            r_cap = st.number_input("Max Coverage Per Claim ($)", min_value=50.0, value=500.0)
            r_ann = st.number_input("Annual Coverage Cap ($)", min_value=100.0, value=2500.0)
            r_days = st.number_input("Coverage Window (Days)", min_value=1, value=60)
            r_desc = st.text_area("Policy Summary", value="Refunds price drops within 60 days up to $500.")
            if st.form_submit_button("Save Rule"):
                api_post(
                    "/admin/rules",
                    {
                        "card_tier": r_tier,
                        "benefit_type": r_type,
                        "eligible_categories": [c.strip() for c in r_cats.split(",") if c.strip()],
                        "max_coverage_per_claim": r_cap,
                        "annual_coverage_cap": r_ann,
                        "coverage_window_days": int(r_days),
                        "policy_summary": r_desc,
                    },
                )
                st.success("New rule saved to PostgreSQL and Redis cache invalidated!")
                st.rerun()
