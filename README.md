# 🎯 Polymarket Prediction System

A web application for predicting event probabilities on Polymarket, comparing estimated probability against market prices, and identifying optimal position entry points.

**Status:** 🔄 Early Development (v0.1.0)

---

## 📚 Quick Start

### 1. Read Documentation First
Before running any code, please read the project documentation in this order:

1. **REQ.md** — What we're building and why
2. **CONTEXT.md** — System architecture and API contracts
3. **STATE.md** — Current task status and backlog
4. **TDD.md** — Test strategy and test cases
5. **DESIGN.md** — UI design system

### 2. Setup Environment

```bash
# Create .env file from template
cp .env .env

# Fill in your API keys in .env
# - ANTHROPIC_API_KEY=sk-ant-v0-...
```

### 3. Install Dependencies

```bash
# Option A: Using Makefile (recommended)
make install

# Option B: Manual setup
cd backend && pip install -r requirements.txt
cd ../frontend && npm install
```

### 4. Start Development

```bash
# Option A: Both services with Makefile
make dev

# Option B: Start individually
make dev-backend    # Terminal 1: FastAPI at http://localhost:8000
make dev-frontend   # Terminal 2: React at http://localhost:5173
```

### 5. Access the Application

- **Frontend:** http://localhost:5173
- **Backend API:** http://localhost:8000
- **API Documentation:** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/health

---

## 🐳 Docker Setup (Alternative)

```bash
# Build and start services
make docker-build
make docker-up

# Access the same URLs as above

# Stop services
make docker-down
```

---

## 📋 Development Commands

```bash
# Code Quality
make lint       # Run linters and type checkers
make format     # Auto-format code

# Testing
make test       # Run all tests

# Cleanup
make clean      # Remove cache and artifacts
```

---

## 🏗️ Project Structure

```
/
├── REQ.md              ← Product requirements
├── CONTEXT.md          ← Architecture & API contracts
├── STATE.md            ← Current tasks & backlog
├── TDD.md              ← Test strategy
├── DESIGN.md           ← UI design system
├── PROJECT_ANALYSIS.md ← This document (recommendations)
│
├── backend/            ← FastAPI Python application
│   ├── main.py         ← FastAPI app entry point
│   ├── requirements.txt ← Python dependencies
│   ├── Dockerfile
│   ├── data/           ← API connectors
│   ├── models/         ← Business logic
│   ├── engine/         ← Calculations (edge, Kelly)
│   └── tests/          ← Unit tests
│
├── frontend/           ← React TypeScript application
│   ├── src/
│   │   ├── main.tsx
│   │   ├── App.tsx
│   │   ├── api/        ← API client
│   │   ├── components/ ← React components
│   │   └── providers/  ← Context providers
│   ├── package.json
│   ├── vite.config.ts
│   ├── tsconfig.json
│   └── index.html
│
├── data/
│   ├── migrations/     ← DuckDB schema (SQL)
│   ├── raw/            ← Raw data (gitignored)
│   └── processed/      ← Processed data
│
├── docker-compose.yml  ← Local dev environment
├── Makefile            ← Development commands
└── pyproject.toml      ← Python configuration
```

---

## 🎯 Current Phase: Documentation Done, Code Starting

### ✅ Completed
- Project documentation (REQ, CONTEXT, STATE, TDD, DESIGN)
- Tech stack decision: React + FastAPI + DuckDB
- Project analysis and recommendations
- Configuration files scaffolded

### 🔄 Next Priority (TASK-001)
1. **FastAPI Backend Scaffold** — `backend/main.py` structure + routes
2. **Polymarket CLOB Connector** — Fetch markets and prices
3. **LLM Probability Engine** — Claude API integration

### 📋 Full Roadmap
See **STATE.md** for complete task backlog and priorities.

---

## 🚨 Important Rules

### Code Standards
- **Python:** PEP 8, type hints required, Black formatter
- **TypeScript:** ESLint + Prettier, strict mode
- **All code:** English comments and docstrings

### Never Do
- ❌ Commit `.env` file
- ❌ Hard-code API keys
- ❌ Automate order execution (MVP read-only only)
- ❌ Break database schema without migration
- ❌ Deploy without running `make test`

### Always Do
- ✅ Read the docs before starting a task
- ✅ Update tests when changing code
- ✅ Update `STATE.md` when task completes
- ✅ Use `make lint` before committing

---

## 🐛 Troubleshooting

### Backend won't start
```bash
# Check Python version (should be 3.12+)
python --version

# Clear cache and reinstall
rm -rf backend/__pycache__ backend/.venv
make install
```

### Frontend won't compile
```bash
# Clear node_modules and reinstall
rm -rf frontend/node_modules frontend/package-lock.json
cd frontend && npm install
```

### TypeScript errors
```bash
# Run type checker
cd frontend && npm run typecheck
cd backend && mypy .
```

### Port already in use
```bash
# Backend port 8000
lsof -i :8000

# Frontend port 5173
lsof -i :5173
```

---

## 📞 Questions or Issues?

Refer to the documentation files or create an issue with:
- What you were trying to do
- Error message or unexpected behavior
- Environment (OS, Python version, Node version)

---

## 📄 License

Personal project. Not open source.

---

**Last Updated:** 2026-04-26  
**Owner:** Maksym  
**Status:** 🟡 In Development

