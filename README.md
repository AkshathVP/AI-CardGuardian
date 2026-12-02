# 🛡️ CardGuardian AI

**An AI-Powered Financial Protection & Benefit Activation Platform**  
*"Every purchase protected. Every benefit activated. Every future decision made smarter."*

CardGuardian AI transforms passive credit card protections (Purchase Protection, Extended Warranty, Return Protection, and Travel-Delay Insurance) into an active, automated financial safety net. By combining a **deterministic PostgreSQL rules engine** with an **explainable AI Co-Pilot**, it detects eligible benefits at purchase time, maintains a **Digital Protection Twin** for every item, tracks coverage expiration countdowns, and automates claims from incident description to appeal drafting.

---

## 🏗️ 4-Layer System Architecture

1. **Layer 1 — Data Ingestion & Event Streaming:** Captures real-time card transaction webhooks (`POST /api/v1/transactions/ingest`) and publishes events to a Redis Stream.
2. **Layer 2 — Core Rules, Benefit Engine & Digital Protection Twin:** Evaluates transactions against auditable, editable PostgreSQL rules cached in Redis, activates eligible protections, calculates deadline milestones, and initializes a Digital Protection Twin with a receipt/invoice vault.
3. **Layer 3 — AI Co-Pilot & Asynchronous Workers:**
   * **AI Card Decision Assistant:** Uses `pgvector` semantic search over card policy documents plus deterministic coverage scoring to recommend the best card before purchase.
   * **Pre-Claim Fraud & Risk Scoring:** Evaluates claim anomalies, waiting periods, and documentation completeness prior to draft generation.
   * **AI Claim Co-Pilot & Appeal Assistant:** Parses uploaded receipts via PyMuPDF, calculates a Claim Readiness Score, pre-fills claim forms, and drafts reconsideration appeals if a claim is held up or denied.
4. **Layer 4 — Claim Orchestration & State Machine:** Moves claims through `DRAFT` $\rightarrow$ `DOCUMENT_VERIFICATION` $\rightarrow$ `ELIGIBILITY_VERIFICATION` $\rightarrow$ `APPROVED` / `MANUAL_REVIEW` / `REJECTED` $\rightarrow$ `CLOSED` with an immutable audit log.

---

## 📂 Repository Structure

```text
cardguardian-ai/
├── app/
│   ├── api/routes.py               # FastAPI endpoints (Layers 1–4 & Admin Console)
│   ├── core/config.py              # Pydantic environment configuration
│   ├── core/database.py            # SQLAlchemy + pgvector setup
│   ├── engines/
│   │   ├── benefit_engine.py       # Layer 2 deterministic rules & Digital Twin generator
│   │   ├── ai_copilot.py           # Layer 3 pgvector RAG, fraud scoring & claim pre-fill
│   │   └── claim_orchestrator.py   # Layer 4 deterministic claim state machine
│   ├── models/
│   │   ├── models.py               # SQLAlchemy + pgvector tables
│   │   └── schemas.py              # Pydantic request/response schemas
│   ├── services/
│   │   ├── cache_service.py        # Redis rule caching & transaction event stream
│   │   ├── ocr_service.py          # PyMuPDF receipt & invoice parser
│   │   └── seed_service.py         # Demo wallet, rules, policy vectors & transactions
│   └── main.py                     # FastAPI entry point
├── frontend/
│   └── streamlit_app.py            # 5-screen interactive UI + live swipe simulator
├── tests/
│   └── test_engines.py             # Pytest suite for rules engine & claim state machine
├── docker-compose.yml              # PostgreSQL (pgvector) + Redis services
├── Dockerfile                      # Application container build
├── requirements.txt                # Python dependencies
└── .env.example                    # Environment variable template
