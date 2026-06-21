# STRATEGY — Система торговли на Polymarket по твитам Маска

> **Режим:** Ручной / Движок полуавтоматических сигналов (основной).
> **Долгосрочная цель:** Сохранить возможность перейти к полной автоматизации (авто-исполнение через CLOB) без переписывания математики и пайплайнов.

Этот документ — источник истины для намеренной торговой логики. Код, тесты и runtime output являются источником истины для фактической реализации. Если код расходится с этим документом — сначала зафиксировать drift и только затем менять код или стратегию.

---

## Содержание

1. [Математическое ядро — Gamma-Poisson модель](#1-математическое-ядро)
   1. [Целевые рынки: bracket markets на количество твитов](#11-целевые-рынки)
   2. [Байесовская Gamma-Poisson модель](#12-gamma-poisson-модель)
   3. [Профиль активности (эффективные часы)](#13-профиль-активности)
2. [Сигнальный пайплайн](#2-сигнальный-пайплайн)
   1. [Комиссия тейкера](#21-комиссия-тейкера)
   2. [Дробный Kelly](#22-дробный-kelly)
   3. [Гамма-редукция (распад терминального риска)](#23-гамма-редукция)
   4. [EV-пороги с учётом горизонта](#24-ev-пороги-с-учётом-горизонта)
3. [Управление риском](#3-управление-риском)
4. [Режимы торговли](#4-режимы-торговли)
5. [Архитектура системы](#5-архитектура-системы)
6. [Сквозной пайплайн (count-signals)](#6-сквозной-пайплайн)
7. [Калибровка и аудит модели](#7-калибровка-и-аудит-модели)
8. [Роадмап](#8-роадмап)

---

## 1. Математическое ядро

### 1.1 Целевые рынки

Система торгует исключительно **bracket-рынками на количество твитов Маска** — вопросы вида:

> «Will Elon Musk post **40–65** tweets from May 7 to May 9?»

Почему именно они:
- **Счётный сигнал наблюдаем в реальном времени** — XTracker даёт точное количество постов Маска в любой период.
- **Модель — Poisson, а не суждение** — мы не угадываем намерение твита; мы измеряем скорость публикации.
- **Рынки неэффективны на ранней стадии** — в начале окна маркетмейкер устанавливает прайсы по исторической базе; Gamma-Poisson обновление с наблюдаемым темпом быстро расходится с этим.

Источник данных: XTracker API (`/api/users/elonmusk/posts`) — считает оригинальные посты, цитаты и репосты (без ответов), как определено правилами Polymarket.
DATA-09 подтвердил на resolved окнах: `len(/posts)` совпадает с официальным `Post Counter`, поэтому в live-pipeline default correction фиксирован как `1.0` (без плоского множителя).

---

### 1.2 Gamma-Poisson модель

**Концепция.** Скорость публикации Маска λ (твитов в час) нестационарна: бывают периоды молчания и burst-всплески. Мы моделируем неизвестную λ распределением Gamma — что даёт аналитически трактуемую байесовскую систему.

#### Априорное распределение

```
λ ~ Gamma(α₀, β₀)
```

Гиперпараметры откалиброваны методом моментов по очищенному набору
из 58 независимых исторических окон с recency-весами (τ = 45 дней):

```
r_i = representative_count_i / hours_i
w_i = exp(-ln(2) * Δt_i / τ)
Δt_i = days(window_end_i, reference_date)
m_w = Σ w_i r_i / Σ w_i
v_w = Σ w_i (r_i - m_w)^2 / Σ w_i
α₀ = m_w² / v_w
β₀ = m_w / v_w
```

При `reference_date = 2026-06-21`:
```
α₀ = 6.3464,  β₀ = 4.5443
→ E[λ] = 1.3966 твит/эфф-час
→ σ[λ] = 0.551 твит/эфф-час
→ implied 48h mean = 67.0 твитов
→ параметры логируются при загрузке модели
```

Состав prior-набора в коде:
- 32 exact-count окна: 27 `kaggle_csv`, 4 `xtracker_count`, 1 `reviewed_exact_count`;
- 26 `polymarket_resolved_bracket` окон, помеченных как `interval_censored`;
- 10 кандидатов сохранены как excluded metadata: overlapping 48h/72h/168h/192h окна и один структурный DOGE-era outlier.

Для `interval_censored` строк код хранит `count_min/count_max`; midpoint
используется только как representative point estimate для текущего
method-of-moments fit с recency-взвешиванием.

Для walk-forward применяется правило `window.end <= reference_date`:
будущие окна исключаются из fit (без look-ahead).

Файл: `backend/engine/rate_model.py`, `backend/data/historical_rates.py`.

#### Апостериорное обновление

После наблюдения `k` твитов за `h_eff` эффективных часов:

```
λ | data ~ Gamma(α₀ + k, β₀ + h_eff)
```

Сопряжённое обновление — апостериор остаётся Gamma с параметрами:
```
α_post = α₀ + k
β_post = β₀ + h_eff
→ E[λ | data] = (α₀ + k) / (β₀ + h_eff)
```

#### Прогноз оставшихся твитов

Будущее количество твитов `X` за `T_eff` оставшихся эффективных часов, маргинализованное по апостериору λ:

```
X | data ~ NegativeBinomial(r = α_post, p = β_post / (β_post + T_eff))
```

NegBin принят вместо Poisson по трём причинам:
1. Правильно передаёт **неопределённость на ранней стадии** (широкий хвост при малом k).
2. Моделирует **burst-поведение** Маска без дополнительных параметров (overdispersion = автоматически).
3. **Сходится к Poisson** по мере накопления данных (k >> α₀).

#### Вероятность попадания в брекет

```
P(final_count ∈ [a, b]) = P(X ≥ a − k) − P(X ≥ b − k + 1)
                        = NegBin.CDF(b − k, r, p) − NegBin.CDF(a − k − 1, r, p)
```

Для открытых брекетов (тип «300+»):
```
P(final_count ≥ a) = 1 − NegBin.CDF(a − k − 1, r, p)
```

Детерминистично при `T_eff = 0` (окно закрыто).

**Реализация:** без scipy — NegBin CDF через логарифмическую суммацию + Normal-аппроксимацию для больших параметров. Файл: `backend/engine/rate_model.py`.

---

### 1.3 Профиль активности

Маск находится в Austin TX (CDT = UTC−5). Его активность в X сильно зависит от времени суток: пик ~20:00−22:00 CDT, нулевая активность ~03:00−05:00 CDT.

Мы заменяем сырые часы **эффективными часами** (`h_eff`):

```python
h_eff = ∫ hourly_profile(t) dt   # по UTC-часам в интервале
```

`hourly_profile[h]` — нормированный вес (среднее = 1.0). Тихий час ≈ 0.04; пиковый ≈ 1.55.

Это означает, что модель не переоценивает темп в ночное время и не недооценивает в дневное. **Файл:** `backend/engine/activity_profile.py`.

**Профиль (UTC 0–23):**

| UTC | CDT | Вес |
|-----|-----|-----|
| 00–02 | 19–21pm | 1.20–1.55 (пик вечером) |
| 03–04 | 22–23pm | 0.85–1.20 |
| 05–11 | 00–06am | 0.04–0.40 (ночь/сон) |
| 12–17 | 07am–12pm | 0.12–1.35 (утро) |
| 18–23 | 13–18pm | 1.00–1.25 (день) |

---

## 2. Сигнальный пайплайн

После получения `p_model` из Gamma-Poisson:

### 2.1 Комиссия тейкера

Polymarket берёт динамическую комиссию тейкера из per-market `feeSchedule`.
Для live Musk tweet-count markets, проверенных 2026-05-30, Gamma отдаёт
`feeSchedule.rate = 0.05`, `exponent = 1`, то есть максимум 1.25% при `q = 0.5`.
Если market-level schedule недоступен, backend использует этот fallback.

```
fee(q) = fee_rate · (q · (1 − q))^exponent
```

В live `count-signals` сначала считается action probability `p_final` через market pooling (§2.5), затем комиссия вычитается **до** проверки EV-порога:

```
gross_edge = p_final − p_market
net_edge   = abs(gross_edge) − fee(p_market)
ev_roi_net = net_edge / p_market        # для YES-покупки
```

Сырой эдж 2% → реально ≤ 0.2% net после комиссии при `q ≈ 0.5`. **Файл:** `backend/engine/fees.py`.

---

### 2.2 Дробный Kelly

Имея `p_final = p`, котировку `p_market = q`:

**Полная доля Kelly:**
```
f* = (p − q) / (1 − q)    при покупке YES
f* = (q − p) / q          при покупке NO
```

Если `f* ≤ 0` → эджа нет → `f = 0` → SKIP.

**Коэффициент безопасности `α`** зависит от горизонта рынка:

| Горизонт | α | Логика |
|----------|---|--------|
| < 6 ч | 0 | Нет времени для возврата; жёсткий запрет |
| 6–48 ч | 0.15 | Короткое окно; ставка маленькая |
| 48–168 ч | 0.20 | Средний горизонт |
| ≥ 168 ч | 0.25 | Полный дробный Kelly |

```
f_safe = α · f*
size   = bankroll · f_safe
```

**После гамма-редукции** (§2.3):
```
size_final = bankroll · f_safe · √(T_remaining / T_initial)
```

**Файл:** `backend/engine/kelly.py`, `backend/engine/ev.py`.

---

### 2.3 Гамма-редукция

Чем ближе к разрешению, тем один всплеск активности сильнее меняет исход. Позиция уменьшается:

```
γ(t) = √(T_remaining / T_initial)
size_final = initial_size · γ(t)
```

Пример: рынок на $100 при T_initial = 48ч → при 6ч до конца `size = 100 · √(6/48) ≈ $35`.

**Жёсткая блокировка:** никогда не открываем новую позицию при `T_remaining < 6 ч`. Существующие позиции не закрываются автоматически; дашборд показывает предупреждение. **Файл:** `backend/engine/gamma_reduction.py`.

---

### 2.4 EV-пороги с учётом горизонта

| Горизонт | EV_ROI_net порог | α (Kelly) |
|----------|-----------------|-----------|
| < 6 ч | ∞ (заблокировано) | 0 |
| 6–48 ч | 12% | 0.15 |
| 48–168 ч | 9% | 0.20 |
| ≥ 168 ч | 7% | 0.25 |

Порог применяется к **net EV ROI** (после вычета комиссии). Сигнал `NONE`, если порог не достигнут.

### 2.5 Market pooling и actionability gates

Текущий live-пайплайн не торгует напрямую от raw `p_model`. Перед fee/EV/Kelly применяется линейный opinion pool:

```
w = effective_elapsed / (effective_elapsed + effective_remaining)
p_final = w · p_model + (1 − w) · p_market
edge = p_final − p_market
```

В начале окна `w` близок к 0, поэтому модель почти не спорит с рынком. По мере накопления effective-time `p_final` приближается к `p_model`.

После BT-06 / ALPHA-02 / policy-grid статус системы — `NO-ALPHA /
NO_VALIDATED_POLICY`. Поэтому `p_final` и `size_final` трактуются как
paper/simulation evidence, а не как live order instruction. `/api/count-signals`
явно возвращает:

```
execution_mode = "paper_only"
sizing_mode = "simulation"
```

Interval-censored MLE, logit pooling, posterior-precision pooling и
Beta-Transformed Linear Pool рассматриваются только через offline promotion
report (`backend/scripts/offline_candidate_math.py`). Они не являются live
runtime defaults до прохождения OOS evidence gates.

Сигнал разрешён только если одновременно выполняются:

- `raw_direction != NONE`;
- `net_ev_roi >= ev_threshold`;
- `0.12 <= p_market <= 0.88` (`P_FLOOR`);
- `abs(p_final - p_market) <= 0.15` (`DELTA_MAX`);
- `hours_remaining >= 6`;
- `elapsed_fraction >= 0.15` или `tweets_so_far >= 1` (`MIN_OBSERVED`);
- book/spread/liquidity/depth/slippage gates проходят;
- `count_quality == "ok"`;
- market/bracket tradable;
- Adams Gap неактивен.

---

## 3. Управление риском

### 3.1 Инварианты (никогда не нарушать)

- `p_model ∈ [0.01, 0.99]` — обрезать при вычислении
- `p_final ∈ [0.001, 0.999]` — action probability после pooling
- `p_market ∈ [0.001, 0.999]` — защита от деления на ноль
- `kelly_fraction ≤ 0.25 × f*` — дробный Kelly max
- `size_final ≤ bankroll × 0.10` — абсолютный кап на позицию в 10% банкролла
- Никаких новых позиций при `T_remaining < 6 ч`
- Никакого автоматического исполнения ордеров (только Режим B)

### 3.2 Разрыв Адамса (Adams Gap — резерв)

Если объём торгов на рынке за 10 мин превышает **5×** базовую линию (предыдущие 50 мин), и при этом нет публичного твита Маска — подозреваем инсайдера, приостанавливаем рекомендации на 30 мин.

```
v_short    = объём за последние 10 мин
v_baseline = объём за предыдущие 50 мин
spike = v_short / (v_baseline × 10/50)
adams_gap_active = spike ≥ 5 AND нет_твита_за_15_мин
```

**Статус:** модуль `backend/engine/anomaly.py` реализован; в count-signals pipeline не включён (нужен real-time volume feed).

### 3.3 Калибровка Kelly по Brier Score (резерв)

После ≥ 50 разрешённых решений:

```
brier = mean((p_model − outcome)²)
α_brier = clip(0.40 − brier, 0.10, 0.40)
α = min(α_horizon, α_brier)
```

**Статус:** механика реализована в `engine/kelly.py`; активируется при накоплении истории.

### 3.4 Go/No-Go gates для возврата к capital risk

Real-money sizing не считается допустимым, пока read-only evaluator
`backend/scripts/evaluate_gonogo.py` не вернёт `GO`.

Минимальные критерии:

- `N >= 50` resolved paper trades;
- actionable-subset `p_final` beats `p_market` on Brier;
- normalized Brier `<= 0.20`;
- net simulated PnL positive after fee and slippage penalties;
- market-level bootstrap PnL CI lower bound `> 0`;
- directional hit rate `>= 55%`;
- evidence remains stable for at least 4 weeks.

Если выборка меньше 50, evaluator обязан вернуть `INSUFFICIENT_DATA`. Если
выборка достаточная, но gates не пройдены, статус `NO_GO`; следующий шаг —
документированный stop/pivot decision, а не автоматическое продолжение сбора
данных без нового тезиса.

---

## 4. Режимы торговли

### Режим B — Ручной (ТЕКУЩИЙ, ОСНОВНОЙ)

- Фронтенд получает `CountSignalResponse` для каждого брекета.
- Пользователь изучает `BracketTable` + `AnalysisPanel`.
- Нажимает **«Open in Polymarket ↗»** → deeplink на официальный UI.
- Размещает сделку вручную, возвращается, нажимает **LOG BUY** или **SKIP**.
- `POST /api/decisions` фиксирует решение в DuckDB.
- После разрешения рынка: `PATCH /api/decisions/{id}/resolve` фиксирует исход.
- Для dry-run validation пользователь может открыть **Paper BUY**: сделка пишется в `paper_trades`, bankroll уменьшается на размер позиции, затем возвращается при resolve/delete/void.
- `GET /api/signal-history` и LineChart в `AnalysisPanel` показывают историю `p_model` против `p_market`.

**Почему:** нулевой риск авто-исполнения; полный аудит каждого решения; ошибка в коде никогда не опустошит кошелёк.

### Режим A — Полуавтоматический (будущее)

Фронтенд открывает MetaMask, пользователь вручную подписывает EIP-712 ордер, подписанный ордер идёт в CLOB через бэкенд. Экономит навигацию; пользователь всё равно подтверждает.

### Режим AUTO — Полная автоматизация (долгосрок)

**Критерии активации:**
- ≥ 50 разрешённых BUY в Режиме B
- Out-of-sample Brier score ≤ 0.20
- `p_final` beats `p_market` on actionable paper subset
- Net simulated PnL positive after realistic costs
- Market-level PnL CI lower bound > 0
- Процент побед ≥ 55% на закрытых BUY
- Все риск-модули работают ≥ 4 недель без override

---

## 5. Архитектура системы

```
XTracker API ─────────────┐
(/api/users/elonmusk/posts)│  реальный счётчик твитов
                           │
Polymarket Gamma API ──────┤  маркет-данные + брекеты
(/events?tag=Elon+Musk)   │
                           ▼
                  ┌─────────────────────┐
                  │  FastAPI Backend     │
│  POST /count-signals │
│  GET /signal-history │
                  │  ─────────────────── │
                  │  Gamma-Poisson model │
                  │  fees · kelly · gamma│
                  └──────────┬──────────┘
                             │
                  ┌──────────▼──────────┐
                  │  React Dashboard    │
                  │  EventPicker        │
                  │  BracketTable       │
                  │  LiveCountBar       │
│  AnalysisPanel      │
│  PaperTradingPanel  │
                  └──────────┬──────────┘
                             │ Режим B
                             ▼
                  Polymarket UI (ручной ввод)
```

### 5.1 Бэкенд (ключевые файлы)

```
backend/
├── data/
│   ├── polymarket.py           ← Gamma API: обнаружение рынков
│   ├── xtracker_count.py       ← XTracker: live tweet count
│   ├── historical_rates.py     ← Разрешённые окна: данные для prior
│   └── import_historical.py    ← CSV → строки HISTORICAL_WINDOWS
├── engine/
│   ├── rate_model.py           ← GammaPoissonModel (ядро)
│   ├── tweet_count.py          ← compute_bracket_probability()
│   ├── activity_profile.py     ← Часовые веса активности Маска
│   ├── fees.py                 ← Polymarket fee curve ✓
│   ├── gamma_reduction.py      ← sqrt-затухание размера ✓
│   ├── ev.py                   ← EV пороги по горизонту ✓
│   ├── kelly.py                ← Дробный Kelly ✓
│   ├── anomaly.py              ← Adams Gap (реализован, не подключён)
│   └── microstructure.py       ← OBI/VAMP/slippage (подключён через CLOB /book при token_id)
├── routes/
│   ├── count_signals.py        ← POST /api/count-signals  ← ГЛАВНЫЙ
│   ├── markets.py              ← GET /api/markets
│   ├── decisions.py            ← POST/PATCH /api/decisions
│   ├── paper_trades.py         ← paper trading + auto-resolve/delete
│   └── ...
└── models/
    └── schemas.py
```

### 5.2 Фронтенд (ключевые компоненты)

```
frontend/src/
├── components/
│   ├── EventPicker.tsx      ← Выбор периода + фильтр 2d/7d/8d/monthly
│   ├── EventDetail.tsx      ← Центр: LiveCountBar + BracketTable
│   ├── BracketTable.tsx     ← Все брекеты: p_model, edge, Kelly, direction
│   ├── LiveCountBar.tsx     ← Прогресс-бар твитов + CI + гамма
│   ├── AnalysisPanel.tsx    ← Выбранный брекет: probability bars + p_model/p_market chart + LOG BUY/SKIP
│   └── PaperTradingPanel.tsx← Paper portfolio + resolve/delete/auto-resolve
├── hooks/
│   └── useCountSignal.ts    ← useQueries → POST /api/count-signals
└── api/
    └── client.ts            ← Typed API client (Vite proxy /api → :8000)
```

---

## 6. Сквозной пайплайн (count-signals)

1. **Обнаружение рынков** — `polymarket.py` запрашивает Gamma `/events?tag=Elon+Musk&closed=false`; если usable tweet-count markets мало, использует fallback `/events?series_slug=elon-tweets&closed=false`; XTracker trackings остаётся дополнительным источником slug-ов.
2. **Группировка** — `EventPicker.tsx` группирует брекеты по периоду (2d / 7d / 8d / monthly).
3. **Для каждого брекета → POST /api/count-signals:**
   a. Парсинг брекета из текста вопроса (`<40`, `40-65`, `240+`).
   b. Парсинг `period_start` из `start_date` (event startTime из Gamma).
   c. Fetch tweet count: `xtracker_count.fetch_tweet_count(period_start, now)`.
   d. Compute: `compute_bracket_probability(tweets_so_far, bracket, period_start, now, period_end, model)` → `p_model`.
   e. Linear market pooling: `p_final = w*p_model + (1-w)*p_market`.
   f. Tradeability/actionability gates: price floor, delta cap, minimum observation, spread/liquidity/depth/slippage + count quality.
   g. Edge → fee adjustment → EV gate → Kelly → gamma reduction.
   h. Return `CountSignalResponse` с полным payload (включая `p_model`, `p_final`, `count_source`, `count_quality`, `degrade_reason`, `tradeability`).
4. **BracketTable** отображает все брекеты параллельно (useQueries).
5. **LiveCountBar** показывает текущий счёт, проекцию и CI.
6. **AnalysisPanel** — выбранный брекет: probability bars, p_model vs p_market history chart, метрики, LOG BUY/SKIP.
7. **Решение** — пользователь нажимает LOG BUY/SKIP → `POST /api/decisions`.
8. **Разрешение** — `PATCH /api/decisions/{id}/resolve` после закрытия рынка.
9. **Paper validation** — `POST /api/paper-trades`, manual/auto resolve, delete open/resolved trades.

---

## 7. Калибровка и аудит модели

**Дата аудита:** 2026-05-30. Сравнение кода с данным документом.

| Раздел | Компонент | Статус | Файл |
|--------|-----------|--------|------|
| 1.2 Gamma-Poisson модель | GammaPoissonModel | ✅ | `engine/rate_model.py` |
| 1.2 Байесовское обновление | posterior(k, h_eff) | ✅ | `engine/rate_model.py` |
| 1.2 NegBin CDF | без scipy | ✅ | `engine/rate_model.py` |
| 1.3 Профиль активности | effective_hours() | ✅ | `engine/activity_profile.py` |
| 2.1 Комиссии | fee(q) из market `feeSchedule` | ✅ | `engine/fees.py` |
| 2.2 Kelly | f_safe = α·f* | ✅ | `engine/kelly.py` |
| 2.2 Kelly α-горизонт | 0.15/0.20/0.25 | ✅ | `engine/ev.py` |
| 2.3 Гамма-редукция | √(T_rem/T_init) | ✅ | `engine/gamma_reduction.py` |
| 2.4 EV-пороги | 12%/9%/7% net | ✅ | `engine/ev.py` |
| 2.5 Market pooling | `p_final` from model/market blend | ✅ | `routes/count_signals.py` |
| 2.5 Actionability gates | floor/delta/min-observed/tradeability | ✅ | `routes/count_signals.py` |
| 3.2 Adams Gap | детектор всплеска | ⚠️ реализован, не подключён | `engine/anomaly.py` |
| 3.3 Brier α-коррекция | α_brier | ⚠️ структурно готово, нет данных | — |
| 4 Режим B | BUY/SKIP логирование | ✅ | `routes/decisions.py` |
| 4 Режим B | deeplink Polymarket | ✅ | `AnalysisPanel.tsx` |
| 5 Обнаружение рынков | Gamma tag + series fallback + XTracker slugs | ✅ | `data/polymarket.py` |
| 5 XTracker count | live tweet count | ✅ | `data/xtracker_count.py` |
| 6 Пайплайн | сквозное исполнение | ✅ | `routes/count_signals.py` |
| Signal history | p_model/p_market chart data | ✅ | `routes/count_signals.py` |
| Paper trading | виртуальные позиции + auto-resolve/delete | ✅ | `routes/paper_trades.py` |
| Фронтенд | EventPicker/BracketTable/AnalysisPanel | ✅ | `frontend/src/components/` |

### Топ приоритеты до следующей версии

1. **CALIB-04 decision** — решить, есть ли смысл продвигать offline prior/pooling candidates.
2. **SCHED-01** — включать continuous live-paper scheduler только как paper-only forward evidence.
3. **GONOGO-01** — оценивать resolved paper trades через `evaluate_gonogo.py`.
4. **STOP/PIVOT** — если gates не пройдены на достаточной выборке, зафиксировать stop/pivot decision.
5. **Execution realism** — учитывать manual delay/slippage в live gating и weekly recalibration порогов.

---

## 8. Роадмап

### Шаг 1 — Backtesting / Alpha Test ⚠️ (profitability не доказана)
`backend/tests/backtest/backtest_count_signals.py` — leave-one-out оценка Gamma-Poisson на разрешённых рынках. `backend/scripts/alpha_test.py` — stratified alpha check by window phase на реальной фикстуре. `backend/scripts/policy_grid_search.py` — train/validation/OOS policy proof with bootstrap CI. Текущий статус: `NO-ALPHA / NO_VALIDATED_POLICY`, поэтому backtest нельзя использовать как доказательство прибыльности.

### Шаг 2 — Расширение исторических данных
Ежегодно при разрешении рынков добавлять в `historical_rates.py` запись `(count, hours)`. Цель: 20+ записей для стабильной калибровки prior.

### Шаг 3 — Adams Gap подключение
Подключить `engine/anomaly.py` к `/count-signals` при добавлении volume feed (CLOB WebSocket или polling).

### Шаг 4 — Brier α-коррекция (≥ 50 BUY)
После 50 разрешённых BUY-решений включить `α = min(α_horizon, α_brier)` в Kelly расчёт.

### Шаг 5 — Режим A (полуавтоматический)
MetaMask интеграция для подписи EIP-712 без навигации на Polymarket UI.

### Шаг 6 — Режим AUTO
Только после выполнения всех критериев из §4. Изменяется только `engine/executor.py`.

### Вне скоупа (бессрочно отложено)
- Сентимент-анализ твитов как сигнал (заменён счётным подходом)
- WebSocket CLOB для live-обновлений цен (только для Режима AUTO)
- Telegram-бот (опционально)
