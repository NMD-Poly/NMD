"""
Polymarket Prediction System - FastAPI Backend

Main entry point for the backend service.
"""

import os
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Load environment variables
load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifecycle management."""
    # TODO: Initialize database connection, fetch markets on startup
    logger.info("🚀 Backend starting up...")
    yield
    logger.info("🛑 Backend shutting down...")


# Create FastAPI app
app = FastAPI(
    title="Polymarket Prediction System",
    description="API for probability estimation and trading signal generation",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS middleware for frontend communication
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],  # Frontend origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "ok", "version": "0.1.0"}


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Polymarket Prediction System API",
        "docs": "/docs",
        "openapi": "/openapi.json",
    }


# TODO: Import and register route groups
# from backend.routes import markets, estimates, signals
# app.include_router(markets.router, prefix="/api", tags=["Markets"])
# app.include_router(estimates.router, prefix="/api", tags=["Estimates"])
# app.include_router(signals.router, prefix="/api", tags=["Signals"])


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=os.getenv("BACKEND_HOST", "127.0.0.1"),
        port=int(os.getenv("BACKEND_PORT", 8000)),
        reload=os.getenv("ENVIRONMENT") == "development",
    )

