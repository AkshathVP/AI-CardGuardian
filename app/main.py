from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.routes import router
from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.services.seed_service import seed_initial_data

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: initialize pgvector + tables and seed demo data
    init_db()
    db = SessionLocal()
    try:
        seed_initial_data(db)
    finally:
        db.close()
    yield
    # Shutdown: clean teardown hook


app = FastAPI(
    title=settings.APP_NAME,
    description="An AI-Powered Financial Protection & Benefit Activation Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1", tags=["CardGuardian AI"])


@app.get("/")
def root():
    return {
        "message": "Welcome to CardGuardian AI",
        "docs_url": "/docs",
        "api_prefix": "/api/v1",
    }
