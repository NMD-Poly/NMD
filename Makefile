.PHONY: help install dev build test lint format clean

help:
	@echo "Polymarket Prediction System - Development Commands"
	@echo ""
	@echo "Setup:"
	@echo "  make install        - Install all dependencies (backend + frontend)"
	@echo ""
	@echo "Development:"
	@echo "  make dev            - Start backend and frontend dev servers"
	@echo "  make dev-backend    - Start FastAPI backend only"
	@echo "  make dev-frontend   - Start React frontend only"
	@echo ""
	@echo "Quality:"
	@echo "  make lint           - Run linters (backend + frontend)"
	@echo "  make format         - Auto-format code (backend + frontend)"
	@echo "  make test           - Run tests (backend + frontend)"
	@echo ""
	@echo "Docker:"
	@echo "  make docker-build   - Build Docker images"
	@echo "  make docker-up      - Start services with Docker Compose"
	@echo "  make docker-down    - Stop Docker services"
	@echo ""
	@echo "Cleanup:"
	@echo "  make clean          - Remove build artifacts and cache"

install:
	@echo "Installing backend dependencies..."
	pip install -r backend/requirements.txt
	@echo "Installing frontend dependencies..."
	cd frontend && npm install
	@echo "✅ All dependencies installed"

dev:
	@echo "Starting both backend and frontend..."
	@make -j2 dev-backend dev-frontend

dev-backend:
	@echo "Starting FastAPI backend..."
	python -m uvicorn backend.main:app --reload --port 8000

dev-frontend:
	@echo "Starting React frontend..."
	cd frontend && npm run dev

lint:
	@echo "Linting backend..."
	cd backend && black --check . && flake8 . && mypy .
	@echo "Linting frontend..."
	cd frontend && npm run lint

format:
	@echo "Formatting backend..."
	cd backend && black . && isort .
	@echo "Formatting frontend..."
	cd frontend && npm run format

test:
	@echo "Testing backend..."
	python -m pytest
	@echo "Testing frontend..."
	cd frontend && npm run test

docker-build:
	docker-compose build

docker-up:
	docker-compose up -d
	@echo "✅ Services running at:"
	@echo "  Backend: http://localhost:8000"
	@echo "  Frontend: http://localhost:5173"
	@echo "  API Docs: http://localhost:8000/docs"

docker-down:
	docker-compose down

clean:
	@echo "Cleaning up..."
	@rm -rf backend/__pycache__ backend/.pytest_cache backend/.mypy_cache
	@rm -rf frontend/node_modules frontend/dist frontend/.vite
	@rm -rf .DS_Store
	@echo "✅ Cleaned"

