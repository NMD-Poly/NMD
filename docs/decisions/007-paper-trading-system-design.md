# Paper Trading System Design (PT-01 → PT-04)

**Status:** Implemented; design kept as historical reference
**Date:** 2026-05-13
**Tasks:** PT-01 through PT-10
**Branch:** `feature/paper-trading`

---

## 1. Goal

Дать возможность симулировать торговлю без реальных денег. Пользователь нажимает "Paper BUY"
вместо перехода на Polymarket — система записывает виртуальную позицию, отслеживает P&L и
накапливает данные для Brier α-коррекции (RISK-02).

> Implementation note (2026-06-05): paper trading is live with backend routes, dashboard, manual resolve, unresolve, auto-resolve, stale-missing-market void fallback, and `DELETE /api/paper-trades/{id}`. Some endpoint names below reflect the original PT-01..PT-04 design and are superseded by `backend/routes/paper_trades.py` as source of truth. Current count-signal edge/actionability uses `p_final - p_market`; older schema notes below are historical.

---

## 2. Functional Requirements

- Открыть paper-позицию на любом сигнале из AnalysisPanel
- Просмотреть портфель открытых и закрытых позиций
- Разрешить (resolve) позицию вручную — YES или NO
- Видеть текущий виртуальный баланс, total P&L, win rate
- Стартовый баланс задаётся пользователем один раз (сохраняется в DuckDB)

## 3. Non-Functional Requirements

- Solo пользователь, ≤ 50 сделок/день — без требований к масштабированию
- Latency POST /api/paper-trades < 200 ms
- Все данные локально в DuckDB — без внешних зависимостей
- Read-only к Polymarket (для mark-to-market open positions)

---

## 4. Data Model (PT-01)

### Миграция: `002_paper_trading.sql`

```sql
-- Виртуальный банкролл (одна строка на пользователя в MVP)
CREATE TABLE IF NOT EXISTS paper_bankroll (
    id          TEXT PRIMARY KEY DEFAULT 'default',
    amount      FLOAT NOT NULL CHECK (amount >= 0),
    updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Виртуальные сделки
CREATE TABLE IF NOT EXISTS paper_trades (
    id              TEXT PRIMARY KEY,
    market_id       TEXT NOT NULL,
    question        TEXT NOT NULL,           -- денормализовано для отображения
    direction       VARCHAR(3) CHECK (direction IN ('YES', 'NO')),
    p_model         FLOAT NOT NULL CHECK (p_model >= 0 AND p_model <= 1),
    p_market        FLOAT NOT NULL CHECK (p_market >= 0 AND p_market <= 1),
    edge            FLOAT NOT NULL,          -- historical PT design; current signal edge is p_final - p_market
    kelly_fraction  FLOAT NOT NULL,
    bankroll_before FLOAT NOT NULL,          -- баланс до сделки
    size            FLOAT NOT NULL CHECK (size > 0),   -- сумма ставки в $
    shares          FLOAT NOT NULL,          -- size / p_market
    entry_price     FLOAT NOT NULL,          -- = p_market при открытии
    status          VARCHAR(10) DEFAULT 'OPEN'
                      CHECK (status IN ('OPEN', 'RESOLVED')),
    resolved_yes    BOOLEAN,                 -- NULL до разрешения
    pnl             FLOAT,                   -- NULL до разрешения
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    resolved_at     TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_paper_trades_status     ON paper_trades(status);
CREATE INDEX IF NOT EXISTS idx_paper_trades_market_id  ON paper_trades(market_id);
CREATE INDEX IF NOT EXISTS idx_paper_trades_created_at ON paper_trades(created_at DESC);
```

### P&L формулы

```
shares     = size / entry_price
pnl_yes    = shares × 1.0 - size   =  size × (1 - entry_price) / entry_price
pnl_no     = 0 - size              = -size

unrealized_pnl = shares × current_price - size   (для OPEN позиций)
```

---

## 5. API Contract (PT-02)

### Эндпоинты

| Метод  | Путь                              | Описание                           |
|--------|-----------------------------------|------------------------------------|
| GET    | `/api/paper-trades`               | Список всех сделок + сводка        |
| POST   | `/api/paper-trades`               | Открыть новую позицию              |
| POST   | `/api/paper-trades/{id}/resolve`  | Разрешить позицию (YES / NO)       |
| GET    | `/api/paper-trades/stats`         | Агрегированная статистика          |
| GET    | `/api/paper-bankroll`             | Текущий баланс                     |
| PUT    | `/api/paper-bankroll`             | Установить/сбросить баланс         |

### Схемы Pydantic

```python
# POST /api/paper-trades
class PaperTradeRequest(BaseModel):
    market_id:      str
    question:       str
    direction:      Literal["YES", "NO"]
    p_model:        float = Field(ge=0, le=1)
    p_market:       float = Field(ge=0, le=1)
    edge:           float
    kelly_fraction: float = Field(ge=0, le=0.25)
    size:           float = Field(gt=0)          # рассчитан фронтендом

class PaperTradeResponse(BaseModel):
    id:             str
    market_id:      str
    question:       str
    direction:      str
    p_model:        float
    p_market:       float
    edge:           float
    size:           float
    shares:         float
    bankroll_after: float
    created_at:     datetime

# POST /api/paper-trades/{id}/resolve
class PaperResolveRequest(BaseModel):
    resolved_yes: bool

class PaperResolveResponse(BaseModel):
    id:           str
    resolved_yes: bool
    pnl:          float
    bankroll_after: float

# GET /api/paper-trades/stats
class PaperStatsResponse(BaseModel):
    total_trades:   int
    open_trades:    int
    resolved_trades: int
    wins:           int
    losses:         int
    win_rate:       float | None   # None если 0 разрешённых
    total_pnl:      float
    total_invested: float
    roi_pct:        float | None
    brier_score:    float | None   # None если < 5 разрешённых
    bankroll_current: float
    bankroll_initial: float

# GET /api/paper-bankroll
class PaperBankrollResponse(BaseModel):
    amount:     float
    updated_at: datetime
```

### Бизнес-логика POST /api/paper-trades

```
1. Прочитать paper_bankroll.amount
2. Проверить: amount >= size (иначе 422 "Insufficient paper bankroll")
3. Создать paper_trade с shares = size / p_market
4. Обновить paper_bankroll: amount -= size
5. Вернуть PaperTradeResponse с bankroll_after
```

### Бизнес-логика POST /api/paper-trades/{id}/resolve

```
1. Получить paper_trade по id (404 если нет, 409 если уже RESOLVED)
2. Рассчитать pnl:
   - resolved_yes=True:  pnl = shares × 1.0 - size
   - resolved_yes=False: pnl = -size
3. Обновить paper_trade: status=RESOLVED, resolved_yes, pnl, resolved_at
4. Обновить paper_bankroll: amount += (size + pnl)   -- возврат ставки + выигрыш
5. Вернуть PaperResolveResponse
```

---

## 6. Component Map

```
backend/
├── routes/
│   └── paper_trades.py        ← все 6 эндпоинтов
├── models/
│   └── schemas.py             ← добавить 6 Pydantic схем выше
├── engine/
│   └── paper_pnl.py           ← вычислить pnl, stats, brier (чистые функции)
└── db.py                      ← добавить init paper_trades таблиц

data/migrations/
└── 002_paper_trading.sql      ← схема выше

frontend/src/
├── components/
│   ├── AnalysisPanel.tsx      ← добавить кнопку "Paper BUY"
│   └── PaperDashboard.tsx     ← новый компонент (PT-03)
├── hooks/
│   └── usePaperTrades.ts      ← TanStack Query хуки
└── api/
    └── client.ts              ← добавить paper-trades API calls
```

---

## 7. Frontend Design (PT-03 + PT-04)

### PaperDashboard (новая вкладка)

```
┌─────────────────────────────────────────────────────────────┐
│  Virtual Bankroll: $847.30   (+$47.30 / +4.7% ROI)          │
│  Win rate: 64.3% (9/14)   Brier: 0.071   Open: 3            │
├─────────────────────────────────────────────────────────────┤
│  Open Positions                                              │
│  ┌──────────────────────────────────────────────────────┐   │
│  │ Question          │ Dir │ Size  │ Entry │ Curr │ P&L  │   │
│  │ 40-65 tweets...   │ YES │ $45   │ 0.32  │ 0.41 │+$12.7│  │
│  │ [Resolve YES] [Resolve NO]                           │   │
│  └──────────────────────────────────────────────────────┘   │
├─────────────────────────────────────────────────────────────┤
│  Closed Positions (last 20)                                  │
│  ┌──────────────────────────────────────────────────────┐   │
│  │ ✅ 40-65 tweets → YES  │ $45  │ +$31.2  │ 2026-05-10 │  │
│  │ ❌ 10-20 tweets → NO   │ $20  │ -$20.0  │ 2026-05-09 │  │
│  └──────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

### AnalysisPanel — Paper BUY кнопка (PT-04)

```
Текущие кнопки:     [✅ BUY]  [⏭ SKIP]
После изменения:    [✅ BUY]  [📋 Paper BUY]  [⏭ SKIP]
```

`Paper BUY` — синяя outline кнопка. При клике: POST /api/paper-trades с данными из текущего сигнала. Показать toast `"Paper position opened: $XX on YES"`.

---

## 8. Trade-off Notes

| Вопрос | Решение | Альтернатива |
|--------|---------|-------------|
| Mark-to-market | Фронтенд запрашивает p_market при загрузке позиций | Хранить в DuckDB — сложнее, избыточно |
| Bankroll хранение | Одна строка `id='default'` в paper_bankroll | Таблица транзакций — избыточно для MVP |
| Brier на paper trades | Считать в paper_pnl.py из paper_trades | Отдельная таблица calibration — после 50+ сделок |
| Size рассчитывается | На фронтенде (уже есть kelly × bankroll) | На бэкенде — нарушает принцип один файл |

---

## 9. Codex Tickets

---

### PT-01: DuckDB migration

```
ЗАДАЧА: Создать миграцию для paper trading таблиц
ФАЙЛ: data/migrations/002_paper_trading.sql
КОНТЕКСТ: Добавить таблицы paper_bankroll и paper_trades по схеме выше (раздел 4).
  Применить в db.py в функции init_db() через conn.execute(open("data/migrations/002_paper_trading.sql").read())
ОГРАНИЧЕНИЯ:
- Использовать IF NOT EXISTS везде
- paper_bankroll инициализировать строкой: INSERT OR IGNORE INTO paper_bankroll VALUES ('default', 1000.0, CURRENT_TIMESTAMP)
- Добавить вызов миграции в backend/db.py рядом с 001_init.sql
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: Таблицы создаются при запуске бэкенда; DuckDB не падает если уже существуют
ТЕСТ: python -c "from backend.db import get_db; db = get_db(); print(db.execute('SELECT * FROM paper_bankroll').fetchall())"
```

```
tm set-status PT-01 in-progress
# ... codex выполняет задачу ...
tm set-status PT-01 done
```

---

### PT-02: Backend API

```
ЗАДАЧА: Реализовать /api/paper-trades роутер
ФАЙЛЫ:
  - backend/routes/paper_trades.py  (создать)
  - backend/models/schemas.py       (добавить 6 схем)
  - backend/engine/paper_pnl.py     (создать)
  - backend/main.py                 (зарегистрировать роутер)
КОНТЕКСТ:
  Схемы Pydantic из раздела 5 документа 007-paper-trading-system-design.md.
  Бизнес-логика:
    - POST /paper-trades: читать bankroll, проверить size <= amount, создать trade (id=uuid4()), обновить bankroll
    - POST /paper-trades/{id}/resolve: pnl = shares-size если YES, pnl=-size если NO; bankroll += size + pnl
    - GET /paper-trades/stats: считать через paper_pnl.py
    paper_pnl.compute_stats(trades: list[dict]) -> PaperStatsResponse
    paper_pnl.compute_brier(trades: list[dict]) -> float | None  — только если ≥5 resolved
ОГРАНИЧЕНИЯ:
- 0 ≤ p_model ≤ 1 и 0 ≤ p_market ≤ 1 — валидировать через Pydantic Field(ge=0, le=1)
- 422 если size > bankroll
- 409 если trade уже RESOLVED при повторном resolve
- Не трогать другие роутеры
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: Все 6 эндпоинтов отвечают; bankroll корректно изменяется
ТЕСТ: pytest backend/tests/unit/test_paper_trades.py -v
```

```
tm set-status PT-02 in-progress
# ...
tm set-status PT-02 done
```

---

### PT-03: Frontend Dashboard

```
ЗАДАЧА: Создать компонент PaperDashboard
ФАЙЛЫ:
  - frontend/src/components/PaperDashboard.tsx  (создать)
  - frontend/src/hooks/usePaperTrades.ts        (создать)
  - frontend/src/api/client.ts                  (добавить вызовы)
  - frontend/src/App.tsx                        (добавить вкладку "Paper")
КОНТЕКСТ:
  Дизайн из раздела 7 документа 007-paper-trading-system-design.md.
  Хуки TanStack Query:
    usePaperTrades() → useQuery GET /api/paper-trades
    usePaperStats()  → useQuery GET /api/paper-trades/stats
    usePaperBankroll() → useQuery GET /api/paper-bankroll
    useResolveTrade() → useMutation POST /api/paper-trades/{id}/resolve
  Mark-to-market: unrealized_pnl = trade.shares × current_p_market - trade.size
    current_p_market берётся из маркетов, уже загруженных в EventPicker
ОГРАНИЧЕНИЯ:
- Tailwind CSS, без кастомных стилей
- Показывать "—" если brier_score = null (< 5 resolved)
- Resolved позиции: зелёный ✅ если pnl > 0, красный ❌ если pnl < 0
- Не удалять существующие компоненты
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: Вкладка "Paper" отображает портфель; кнопки Resolve работают
ТЕСТ: npm run dev → открыть вкладку Paper → проверить отображение
```

```
tm set-status PT-03 in-progress
# ...
tm set-status PT-03 done
```

---

### PT-04: Paper BUY button in AnalysisPanel

```
ЗАДАЧА: Добавить кнопку "Paper BUY" в AnalysisPanel
ФАЙЛ: frontend/src/components/AnalysisPanel.tsx
КОНТЕКСТ:
  Текущие кнопки: BUY, SKIP (логируют в /api/decisions).
  Новая кнопка "Paper BUY" — синяя outline, между BUY и SKIP.
  При клике:
    1. POST /api/paper-trades с полями из текущего сигнала:
       { market_id, question, direction, p_model, p_market, edge, kelly_fraction, size }
    2. size = kelly_fraction × bankroll (bankroll из пропса, уже есть в компоненте)
    3. Показать toast: "Paper position opened: $XX on YES"
    4. Инвалидировать usePaperTrades() query
  usePaperTrades mutation: добавить usePaperTradeOpen() в hooks/usePaperTrades.ts
ОГРАНИЧЕНИЯ:
- Кнопка активна только если direction !== "NONE" (аналогично BUY)
- Не менять логику существующих кнопок BUY и SKIP
- Один файл — только AnalysisPanel.tsx (кроме хука)
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: Кнопка "Paper BUY" открывает позицию и обновляет PaperDashboard
ТЕСТ: npm run dev → выбрать сигнал с direction=YES → нажать Paper BUY → проверить в /paper
```

```
tm set-status PT-04 in-progress
# ...
tm set-status PT-04 done
```

---

## 10. Implementation Order

```
PT-01 (schema) → PT-02 (backend) → PT-04 (button) → PT-03 (dashboard)
```

PT-04 раньше PT-03 потому что кнопка в AnalysisPanel не зависит от дашборда —
так быстрее начать накапливать paper trades для тестирования.
