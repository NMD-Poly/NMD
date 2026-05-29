"""
Polymarket Prediction System - FastAPI Backend
"""

import os
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from dotenv import load_dotenv

from backend.db import close_db
from backend.routes import (
    count_signals,
    decisions,
    estimates,
    markets,
    paper_trades,
    signals,
    tweets,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

load_dotenv()

_security = HTTPBearer(auto_error=False)
_API_KEY = os.environ.get("API_KEY", "")


def verify_api_key(
    creds: HTTPAuthorizationCredentials | None = Security(_security),
) -> None:
    if not _API_KEY:
        return
    if creds is None or creds.credentials != _API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Backend starting up...")
    count_signals._RATE_MODEL = count_signals.load_model()
    yield
    close_db()
    logger.info("Backend shutting down...")


app = FastAPI(
    title="Polymarket Prediction System",
    description="Probability estimation and trading signal generation for Polymarket",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

api_auth = [Depends(verify_api_key)]

app.include_router(
    markets.router,
    prefix="/api",
    tags=["Markets"],
    dependencies=api_auth,
)
app.include_router(
    estimates.router,
    prefix="/api",
    tags=["Estimates"],
    dependencies=api_auth,
)
app.include_router(
    signals.router,
    prefix="/api",
    tags=["Signals"],
    dependencies=api_auth,
)
app.include_router(
    tweets.router,
    prefix="/api",
    tags=["Tweets"],
    dependencies=api_auth,
)
app.include_router(
    decisions.router,
    prefix="/api",
    tags=["Decisions"],
    dependencies=api_auth,
)
app.include_router(
    count_signals.router,
    prefix="/api",
    tags=["Count Signals"],
    dependencies=api_auth,
)
app.include_router(
    paper_trades.router,
    prefix="/api",
    tags=["Paper Trades"],
    dependencies=api_auth,
)


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": "0.1.0"}


@app.get("/")
async def root():
    return {
        "message": "Polymarket Prediction System API",
        "docs": "/docs",
        "openapi": "/openapi.json",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main:app",
        host=os.getenv("BACKEND_HOST", "127.0.0.1"),
        port=int(os.getenv("BACKEND_PORT", "8000")),
        reload=os.getenv("ENVIRONMENT") == "development",
    )
