# CONTEXT.md — Архитектура системы

## Мета
- Последнее обновление: 2026-06-05
- Владелец: Максым
- Статус: активен

---

## 1. Обзор системы
- **Предметная область:** Торговля брекет-рынками на количество твитов Маска — Gamma-Poisson сигналы + Режим B (ручное исполнение)
- **Высокоуровневая архитектура:** React SPA ↔ FastAPI REST-сервер ↔ Polymarket Gamma API + XTracker API (счётчик твитов)
- **Основные модули:**
  - `backend/data/polymarket.py` — Gamma API + XTracker: обнаружение tweet-count рынков + bracket-level tradability status
  - `backend/data/xtracker_count.py` — XTracker: live tweet count для периода
  - `backend/data/historical_rates.py` — разрешённые рынки для калибровки Gamma prior
  - `backend/data/import_historical.py` — CSV importer, печатает строки для `HISTORICAL_WINDOWS`
  - `backend/engine/rate_model.py` — GammaPoissonModel (ядро модели)
  - `backend/engine/tweet_count.py` — compute_bracket_probability()
  - `backend/engine/activity_profile.py` — часовые веса активности Маска
  - `backend/engine/fees.py`, `kelly.py`, `ev.py`, `gamma_reduction.py` — сигнальный пайплайн
  - `backend/routes/count_signals.py` — POST /api/count-signals (главный эндпоинт; `p_final` pooling + actionability gates)
  - `backend/routes/paper_trades.py` — paper trading API + auto-resolve/delete
  - `frontend/src/components/` — EventPicker, BracketTable, LiveCountBar, AnalysisPanel

---

## 2. Технологический стек

| Слой | Технология |
|---|---|
| Фронтенд | React 18 + TypeScript, Vite, TanStack Query, Recharts, Tailwind CSS |
| Бэкенд | Python 3.12, FastAPI, Uvicorn, httpx (async HTTP) |
| Скрапинг | httpx + BeautifulSoup4 (legacy tweet-feed modules only) |
| База данных | DuckDB (локальная разработка + история калибровки) |
| LLM | Legacy / secondary only; not in the active count-signal pipeline |
| Market API | Polymarket Gamma API (публичный, без auth) |
| Инфра | Docker Compose (локальная разработка); только локально для MVP |
| CI/CD | Не настроен в MVP — ручные прогоны тестов |

---

## 3. Карта репозитория
```
/
├── AI_CONTEXT.md       ← короткий актуальный AI context router
├── REQ.md              ← требования к продукту
├── CONTEXT.md          ← этот файл
├── STATE.md            ← статус задач и бэклог
├── STRATEGY.md         ← математика и торговая логика (ИСТОЧНИК ИСТИНЫ)
├── DESIGN.md           ← дизайн-система UI
├── AGENTS.md           ← инструкции для AI coding harnesses
├── .env                ← секреты (в gitignore)
├── backend/
│   ├── main.py             ← FastAPI + роуты + CORS
│   ├── db.py               ← DuckDB подключение + схема
│   ├── data/
│   │   ├── polymarket.py       ← Gamma API + XTracker: обнаружение рынков
│   │   ├── xtracker_count.py   ← live tweet count для периода
│   │   ├── historical_rates.py ← разрешённые рынки для prior calibration
│   │   ├── import_historical.py← CSV → HISTORICAL_WINDOWS stdout
│   │   └── llm.py              ← legacy LLM helper, не в count pipeline
│   ├── engine/
│   │   ├── rate_model.py       ← GammaPoissonModel (NegBin CDF, fit, posterior)
│   │   ├── tweet_count.py      ← compute_bracket_probability()
│   │   ├── activity_profile.py ← часовые веса активности Маска (UTC)
│   │   ├── fees.py             ← fee(q) = fee_rate·(q·(1-q))^exponent
│   │   ├── gamma_reduction.py  ← γ = √(T_rem / T_init)
│   │   ├── ev.py               ← EV-пороги + horizon_label + kelly_safety
│   │   ├── kelly.py            ← дробный Kelly
│   │   ├── anomaly.py          ← Adams Gap (реализован, не подключён)
│   │   ├── microstructure.py   ← OBI/VAMP (реализован, не подключён)
│   │   ├── bayesian.py         ← BF sentiment (legacy, не в count pipeline)
│   │   └── executor.py         ← заглушка для Режима AUTO
│   ├── models/
│   │   ├── schemas.py          ← Pydantic схемы всех эндпоинтов
│   │   └── thesis.py           ← LLM-оценка (legacy)
│   ├── routes/
│   │   ├── count_signals.py    ← POST /api/count-signals  ← ГЛАВНЫЙ
│   │   ├── markets.py          ← GET /api/markets (limit=200 для musk_only)
│   │   ├── decisions.py        ← POST /api/decisions, PATCH /resolve
│   │   ├── paper_trades.py     ← paper trading, summary, auto-resolve, delete
│   │   ├── signals.py          ← POST /api/signals (legacy)
│   │   ├── estimates.py        ← POST /api/estimates (legacy LLM)
│   │   └── tweets.py           ← GET /api/tweets/latest
│   ├── scripts/
│   │   └── policy_grid_search.py ← train/validation/OOS policy-gate validation + bootstrap PnL CI
│   └── tests/
│       ├── unit/               ← test_edge.py, test_kelly.py, test_fees.py, …
│       ├── integration/        ← API flow tests
│       └── backtest/           ← backtest_count_signals.py + fixtures
├── frontend/
│   ├── vite.config.ts          ← Vite proxy /api → :8000
│   └── src/
│       ├── App.tsx             ← Dashboard: header + EventPicker + EventDetail
│       ├── components/
│       │   ├── EventPicker.tsx     ← периоды + фильтр-табы (2d/7d/8d/monthly)
│       │   ├── EventDetail.tsx     ← LiveCountBar + BracketTable + AnalysisPanel
│       │   ├── BracketTable.tsx    ← таблица брекетов с p_model/edge/Kelly
│       │   ├── LiveCountBar.tsx    ← прогресс счётчика + CI + time bar
│       │   ├── AnalysisPanel.tsx   ← анализ брекета + Recharts + BUY/SKIP
│       │   └── PaperTradingPanel.tsx ← paper portfolio + resolve/delete
│       ├── hooks/
│       │   └── useCountSignal.ts   ← useQueries → POST /api/count-signals
│       └── api/
│           └── client.ts           ← axios client (baseURL = /api via Vite proxy)
├── data/
│   └── migrations/
│       └── 001_init.sql        ← схема DuckDB (markets, tweets, decisions)
└── docs/
    └── decisions/              ← ADR-файлы
```

---

## 4. Глобальные правила
- **Стандарты кода:** Python — PEP 8, обязательны type hints, форматер Black; TypeScript — ESLint + Prettier, strict mode
- **Стратегия веток:** `main` = стабильная; фичи = `feat/<name>`; фиксы = `fix/<name>`
- **Версионирование:** Семантическое версионирование; v0.x.x в фазе MVP
- **Обработка ошибок:** Бэкенд — бросать типизированный `HTTPException`; никогда не глотать исключения молча; Фронтенд — error boundaries + retry UI
- **Логирование:** Бэкенд — структурированный logging через Python `logging`; уровень через env `LOG_LEVEL`; Фронтенд — только `console.error` в dev
- **Секреты:** Все ключи в `.env` — `ANTHROPIC_API_KEY`; никогда в исходном коде или клиентских бандлах

---

## 5. Доменная модель

### Сущности
- **Market** — событие Polymarket: `id, question, yes_price, no_price, volume, close_date`
- **Tweet** — пост Маска: `id, text, timestamp, url, fetched_at`
- **Estimate** — оценка вероятности: `market_id, tweet_id (опционально), P_model, confidence_low, confidence_high, factors[], adversarial_counterpoint, created_at`
- **Signal** — торговый сигнал: `estimate_id, edge, direction (YES/NO/NONE), kelly_fraction, bankroll_input, recommended_size`
- **PaperTrade** — виртуальная позиция: `id, market_id, direction, size, status, resolved_yes, pnl, created_at`
- **SignalHistory** — временной ряд для графика: `market_id, bracket, recorded_at, p_model, p_market, tweets_so_far`

### Связи
- Один Market → много Estimates (история калибровки)
- Один Estimate → ноль или один Tweet (контекст твита опционален)
- Один Estimate → один Signal

### Инварианты (никогда не нарушать)
- `0 ≤ P_model ≤ 1` всегда — валидировать на входе
- `0 ≤ P_final ≤ 1` всегда — action probability после market pooling
- `0 ≤ P_market ≤ 1` всегда — из валидных цен Gamma API; malformed/missing
  `outcomePrices` не превращаются в synthetic `0.5/0.5`, а отбрасывают market row
- `kelly_fraction ≤ 0.25 × full_kelly` всегда (ограничение дробного Kelly)
- `direction = NONE` в count-signal pipeline если net EV ROI ниже horizon threshold или до закрытия < 6ч; legacy `edge.py` сохраняет порог `0.05` для старого `/api/signals`
- Автоматическое размещение ордеров — **никогда**

---

## 6. API-контракты

### Публичные эндпоинты (FastAPI → Фронтенд)

| Метод | Путь | Запрос | Ответ |
|---|---|---|---|
| GET | `/api/markets` | `?musk_only=true&limit=200&include_recent_closed=true&recent_closed_days=14` | `[Market]` — tweet-count рынки Маска; для `musk_only=true` лимит не режет последний event-slug group пополам, а `include_recent_closed` добавляет bounded readonly history |
| POST | `/api/count-signals` | `CountSignalRequest` | `CountSignalResponse` ← **ГЛАВНЫЙ** |
| GET | `/api/signal-history` | `?market_id=X&bracket=Y` | последние 200 `{recorded_at, p_model, p_market, tweets_so_far}` |
| POST | `/api/decisions` | `{market_id, direction, p_model, p_market, decision}` | `Decision` |
| PATCH | `/api/decisions/{id}/resolve` | `{resolved_yes, pnl}` | — |
| GET | `/api/decisions/summary` | — | `PnLSummary` |
| GET | `/api/decisions/history` | — | история решений |
| GET | `/api/paper-trades` | — | список paper trades |
| POST | `/api/paper-trades` | `PaperTradeCreate` | `PaperTradeRecord` |
| POST | `/api/paper-trades/{id}/resolve` | `{resolved_yes}` | `PaperTradeRecord` |
| POST | `/api/paper-trades/{id}/unresolve` | — | `PaperTradeRecord` |
| DELETE | `/api/paper-trades/{id}` | — | `{deleted: true, trade_id}` |
| POST | `/api/paper-trades/auto-resolve` | `?dry_run=true` for preview; omit/false only for reviewed apply | `{dry_run, resolved_count, skipped_count, voided_count, results, debug}` |
| GET | `/api/paper-trades/summary` | — | `PaperTradeSummary` with bankroll reconciliation, expired-open count, and duplicate-open groups |
| POST | `/api/signals` | `{p_model, p_market, bankroll}` | `SignalResponse` (legacy) |
| GET | `/health` | — | `{status, version}` |

### CountSignalRequest (тело POST /api/count-signals)
```json
{
  "market_id": "0xabc...",
  "question": "Will Elon Musk post 40-65 tweets from May 7 to May 9, 2026?",
  "close_date": "2026-05-09T16:00:00Z",
  "start_date": "2026-05-07T16:00:00Z",
  "p_market": 0.32,
  "polymarket_url": "https://polymarket.com/event/...",
  "slug": "elon-musk-of-tweets-may-7-may-9",
  "fee_rate": 0.05,
  "fee_exponent": 1.0,
  "best_bid": 0.30,
  "best_ask": 0.34,
  "volume_24h": 15200.0,
  "token_id": "1234567890",
  "bankroll": 1000
}
```

### CountSignalResponse (ключевые поля)
```json
{
  "bracket": "40-65",
  "bracket_min": 40, "bracket_max": 65,
  "tweets_so_far": 28,
  "rate_per_hour": 1.34, "expected_total": 52.3,
  "ci_low": 36.1, "ci_high": 70.8,
  "p_model": 0.41, "p_final": 0.37, "p_market": 0.32,
  "edge": 0.09, "direction": "YES",
  "fee": 0.0087, "net_edge": 0.0813,
  "ev_roi": 0.28, "ev_roi_net": 0.254,
  "ev_threshold": 0.09,
  "kelly_fraction": 0.10, "recommended_size": 100.0, "size_final": 70.7,
  "gamma_factor": 0.707, "horizon_hours": 24.0, "horizon_label": "24h",
  "count_source": "xtracker_posts",
  "count_quality": "ok",
  "degrade_reason": null,
  "window_status": "live",
  "hours_until_start": 0.0,
  "blocked_reasons": [],
  "is_actionable": true,
  "tradeability": {
    "spread_ok": true,
    "depth_ok": true,
    "liquidity_ok": true,
    "book_ok": true,
    "slippage_ok": true
  },
  "microstructure": {
    "obi": 0.0,
    "vamp": 0.5,
    "best_bid": 0.49,
    "best_ask": 0.51,
    "spread": 0.02,
    "bid_size": 500.0,
    "ask_size": 500.0,
    "is_thin": false,
    "slippage": 0.01
  }
}
```

`bracket` is the canonical backend key also stored in `signal_history.bracket`
and used for execution-evidence joins. Frontend display labels may use
friendlier formatting, but Paper BUY and scheduler-created paper trades must
persist the canonical key in `paper_trades.bracket`.

### Внешние API-вызовы (Бэкенд → Polymarket)
- `GET https://gamma-api.polymarket.com/events?series_slug=elon-tweets&closed=false&limit=200` — primary Gamma series discovery; backend дополнительно требует `close_date > now`, keeps bracket-level `closed` / `acceptingOrders`, and returns non-tradable brackets as read-only.
- `GET https://gamma-api.polymarket.com/events?tag=Elon+Musk&closed=false&limit=200` — fallback discovery when series search returns fewer than 3 usable tweet-count markets.
- `GET https://clob.polymarket.com/book?token_id=...` — read-only CLOB depth check for `/api/count-signals`; unavailable or thin books block action without placing orders.
- `GET https://xtracker.polymarket.com/api/users/elonmusk/posts?startDate=...&endDate=...` — tweet count

### Правила совместимости
- Ломающие изменения → повышать версию в префиксе (`/v2/...`)
- Фронтенд деградирует gracefully при отсутствии опциональных полей

### Count-signal action probability

`POST /api/count-signals` считает raw `p_model`, но fee/EV/Kelly/actionability применяются к `p_final`:

```text
p_final = w * p_model + (1 - w) * p_market
edge = p_final - p_market
```

Дополнительные live gates: price floor `0.12`, delta cap `0.15`, minimum observation `0.15` elapsed fraction or one tweet, book/spread/liquidity/depth/slippage, count quality, bracket status, and horizon block under 6h.

### Правила обратной совместимости
- Ломающие изменения внутреннего API требуют повышения версии в префиксе (`/v2/...`)
- Фронтенд деградирует gracefully при отсутствии опциональных полей (`adversarial_counterpoint`, `tweet_id`)

---

## 7. Данные и хранилище (DuckDB)

### Схема
```sql
-- markets: кеш снапшотов
CREATE TABLE markets (
  id TEXT PRIMARY KEY,
  question TEXT,
  yes_price FLOAT,
  no_price FLOAT,
  volume FLOAT,
  close_date DATE,
  fetched_at TIMESTAMP
);

-- tweets: кеш постов Маска (Фаза 3)
CREATE TABLE tweets (
  id TEXT PRIMARY KEY,
  text TEXT,
  timestamp TIMESTAMP,
  url TEXT,
  fetched_at TIMESTAMP
);

-- estimates: история калибровки (Фаза 3)
CREATE TABLE estimates (
  id TEXT PRIMARY KEY,
  market_id TEXT REFERENCES markets(id),
  tweet_id TEXT REFERENCES tweets(id),
  p_model FLOAT,
  confidence_low FLOAT,
  confidence_high FLOAT,
  factors JSON,
  adversarial_counterpoint TEXT,
  created_at TIMESTAMP,
  resolved_yes BOOLEAN  -- заполняется после закрытия рынка
);

-- signal_history: p_model/p_market time series plus evidence snapshot for analysis
CREATE TABLE signal_history (
  market_id TEXT,
  bracket TEXT,
  recorded_at TIMESTAMPTZ,
  observed_at TIMESTAMPTZ,
  collected_at TIMESTAMPTZ,
  collection_run_id TEXT,
  p_model FLOAT,
  p_final FLOAT,
  p_market FLOAT,
  tweets_so_far INTEGER,
  direction TEXT,
  edge FLOAT,
  fee FLOAT,
  ev_roi_net FLOAT,
  kelly_fraction FLOAT,
  size_final FLOAT,
  is_actionable BOOLEAN,
  blocked_reasons TEXT,
  best_bid FLOAT,
  best_ask FLOAT,
  spread FLOAT,
  slippage FLOAT,
  count_quality TEXT,
  window_status TEXT
);

-- signal_quote_snapshots: bounded CLOB quote/book evidence for count signals
CREATE TABLE signal_quote_snapshots (
  id TEXT PRIMARY KEY,
  market_id TEXT,
  bracket TEXT,
  token_id TEXT,
  side TEXT,
  signal_recorded_at TIMESTAMPTZ,
  book_timestamp TIMESTAMPTZ,
  collected_at TIMESTAMPTZ,
  collection_run_id TEXT,
  quote_age_ms BIGINT,
  best_bid FLOAT,
  best_ask FLOAT,
  spread FLOAT,
  slippage FLOAT,
  bid_levels_json TEXT,
  ask_levels_json TEXT,
  status TEXT,
  missing_reason TEXT
);

Evidence timestamp semantics:

- `signal_history.recorded_at` remains the durable signal-link timestamp used by paper-trade joins.
- `signal_history.observed_at` records when the count snapshot was observed from the source or local prior path; `signal_history.collected_at` records when the backend wrote the evidence row.
- `signal_quote_snapshots.book_timestamp` remains the upstream CLOB quote/source time when available; `signal_quote_snapshots.collected_at` records local backend collection/write time, so reports can compute source-to-collector lag.
- `collection_run_id` is nullable evidence linkage. Scheduler-owned cycles generate one id and store it as `scheduler_runs.id`; new signal history, quote snapshot, and manual execution journal rows created by that cycle carry the same id. Direct/UI legacy paths can remain null.
- Legacy rows can leave the newer timestamp/run-id fields null; do not fabricate backfills.

-- paper_trades: virtual positions for paper validation
CREATE TABLE paper_trades (
  id TEXT PRIMARY KEY,
  market_id TEXT,
  status TEXT,
  size FLOAT,
  bankroll_before FLOAT,
  resolved_yes BOOLEAN,
  pnl FLOAT,
  actual_bracket TEXT,
  tweets_so_far INTEGER,
  resolved_count INTEGER,
  resolved_count_source TEXT,
  resolved_count_recorded_at TIMESTAMPTZ,
  created_at TIMESTAMP,
  resolved_at TIMESTAMP
);
```

Paper-trade resolved count semantics:

- `actual_bracket` is bracket-level resolution evidence and can come from local winning paper rows or event-level Gamma fallback.
- `resolved_count`, `resolved_count_source`, and `resolved_count_recorded_at` are nullable exact close-count evidence. They are populated only when the resolver has an exact count source, currently the XTracker period-count auto-resolve path. Bracket-only/manual/Gamma-resolved legacy rows remain null and must not be treated as exact-count proof.

### TTL кешей
- Цены рынков: 2 минуты
- Count-signals: in-memory TTL 60 секунд (PERF-01)
- Signal history: 14 дней; cleanup примерно раз в 100 запросов
- Лента твитов: 15 минут (legacy tweet-feed modules)

### Политика миграций
- Схема DuckDB управляется через SQL-файлы миграций в `/data/migrations/`
- PostgreSQL через Alembic если понадобится мультипользовательский режим (не в скоупе MVP)

### Retention
- Твиты: 30 дней
- Оценки: бессрочно (данные калибровки)
- Снапшоты рынков: 90 дней

---

## 8. Модель затрат

| Статья | Стоимость | Примечания |
|---|---|---|
| Polymarket Gamma API | $0 | Публичный, auth не нужен |
| XTracker count API | $0 | Публичный endpoint, но возможны rate limits / availability issues |
| Legacy LLM endpoints | Низкая / optional | Не входит в основной count-signal pipeline |

Основной пайплайн `POST /api/count-signals` не требует LLM-вызова.

---

## 9. Безопасность и соответствие требованиям
- **Аутентификация / авторизация:** Optional Bearer token для `/api/*`: если backend `API_KEY` задан, frontend должен передать `Authorization: Bearer <VITE_API_KEY>`; если `API_KEY` пустой, локальный dev остаётся открытым.
- **Секреты:** `ANTHROPIC_API_KEY` в `.env` (в gitignore); никогда в исходном коде
- **Персональные данные:** Не собираются; все данные — публичные рыночные данные и публичные посты
- **ToS Polymarket:** Только read-only API; никакого автоматического размещения ордеров; никакой подписи кошелька ни в одной фазе MVP
- **Скрапинг:** Только публичные неаутентифицированные HTML-страницы; соблюдать `robots.txt`; минимальный интервал запросов 30 с

---

## 10. Ограничения производительности
- **Список рынков:** < 2 с ответа
- **Count-signal для одного bracket:** < 2 с при доступном XTracker
- **Параллельная загрузка signals для события:** < 10 с для типичного набора brackets
- **Обновление live count:** зависит от XTracker; fallback должен быть явным
- **Целевая пропускная способность:** Один пользователь, ~20 оценок/день — нет требований масштабирования в MVP

---

## 11. Журнал архитектурных решений (ADR-lite)

### ADR-001 — Стек: React + FastAPI
- **Контекст:** Нужен ML-friendly бэкенд + современный реактивный фронтенд
- **Выбор:** Python FastAPI (scipy, numpy, LLM-интеграция), React + TypeScript
- **Следствия:** Два отдельных процесса в dev; Docker Compose для единого локального запуска

### ADR-002 — База данных: DuckDB для MVP
- **Контекст:** Нужны быстрые аналитические запросы для калибровки; без накладных расходов отдельного DB-сервера
- **Выбор:** Встроенная база данных DuckDB
- **Следствия:** Простая локальная разработка; только один писатель; мигрировать на PostgreSQL при необходимости мультипользовательского режима

### ADR-003 — Без авто-исполнения ни в какой фазе
- **Контекст:** Исполнение на Polymarket ручное; регуляторный и риск безопасности
- **Выбор:** Read-only API; без подписи кошелька
- **Следствия:** Проще, безопаснее; подписание EIP-712 можно добавить как явный opt-in позже

### ADR-004 — Pivot: LLM interpretation → Gamma-Poisson count model
- **Контекст:** Для tweet-count bracket markets сигнал наблюдаем напрямую через live count; LLM-интерпретация намерения твита добавляет шум и latency.
- **Выбор:** Основной probability engine — Gamma-Poisson модель с activity-profile effective hours.
- **Следствия:** Основной pipeline дешевле, быстрее и проверяем через backtest; LLM endpoints остаются legacy / secondary.

### ADR-005 — Mode B manual execution
- **Контекст:** Полная автоматизация увеличивает регуляторный, технический и capital-risk профиль.
- **Выбор:** Dashboard даёт сигнал, пользователь вручную открывает Polymarket и вручную логирует BUY/SKIP.
- **Следствия:** Код не может сам разместить ордер; прибыльность доказывается через журнал решений.

---

## 12. Операционный runbook

### Запуск (dev)
```bash
# Бэкенд
cd backend && uvicorn main:app --reload --port 8000

# Фронтенд
cd frontend && npm run dev
```

### Тесты
```bash
# Unit-тесты бэкенда (API-ключи не нужны)
pytest backend/tests/unit/ -v

# Проверка типов фронтенда
cd frontend && npx tsc --noEmit
```

### Переменные окружения (.env)
```
ANTHROPIC_API_KEY=sk-ant-...
API_KEY=optional-local-api-password
VITE_API_KEY=optional-frontend-bearer-token
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8000
LOG_LEVEL=INFO
```

### Деплой
Не настроен в MVP — только локально. Docker Compose доступен для воспроизводимого локального окружения.

### Откат
`git checkout main` + перезапуск dev-серверов
