"""
Polymarket Prediction System - FastAPI Backend
"""

import os
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Backend starting up...")
    yield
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

app.include_router(markets.router, prefix="/api", tags=["Markets"])
app.include_router(estimates.router, prefix="/api", tags=["Estimates"])
app.include_router(signals.router, prefix="/api", tags=["Signals"])
app.include_router(tweets.router, prefix="/api", tags=["Tweets"])
app.include_router(decisions.router, prefix="/api", tags=["Decisions"])
app.include_router(count_signals.router, prefix="/api", tags=["Count Signals"])
app.include_router(paper_trades.router, prefix="/api", tags=["Paper Trades"])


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
