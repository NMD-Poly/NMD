# Polymarket Prediction System — полное описание для независимой проверки (Gemini)

> **Назначение этого файла.** Дать аудитору (Gemini) точное, нейтральное описание того, как система
> работает **на самом деле — по коду**, а не только по проектным документам. Везде, где код расходится
> с `STRATEGY.md` / `GEM_PROMPT.md` / `STATE.md`, расхождение помечено явно (раздел 9). Эмпирические
> результаты (что получается / что не получается) вынесены в раздел 8 без приукрашивания.
>
> Дата сборки описания: **2026-06-21**. Источник истины — код в `backend/`, перепроверенный запуском.
> Числа prior подтверждены прогоном `load_model()` (см. раздел 4.1).

---

## 0. TL;DR для аудитора

- **Что система делает:** для bracket-рынков Polymarket «сколько твитов Маск напишет за период N–M»
  оценивает истинную вероятность брекета байесовской **Gamma-Poisson** моделью на основе живого счётчика
  твитов (XTracker), сравнивает с ценой рынка и выдаёт сигнал BUY/SKIP. Исполнение **ручное** (Режим B),
  ордера автоматически **не** размещаются.
- **Что технически работает:** count-signal pipeline, live correction=1.0, p_final pooling, fee/EV/Kelly
  gates, CLOB book gates, backtest, alpha-test и expanded evidence logging реализованы; focused backend
  validation passed.
- **Что не работает:** **прибыльность/alpha**. BT-06 backtest с live correction=1.000:
  **64 trades, 29/64 wins, net PnL −$173.45**. Legacy diagnostic correction=0.932 даёт **−$312.31**.
  ALPHA-02: `p_final` лучше raw `p_model`, но хуже `p_market`; итог **FINAL VERDICT: NO-ALPHA**.
  Policy-grid validation also fails OOS proof: current defaults and the train-screened validation-selected
  policy both have bootstrap PnL confidence intervals crossing zero.
- **Главная гипотеза проблемы (требует подтверждения/опровержения от аудитора):** *adverse selection* —
  правило отбора торгует ровно те брекеты, где модель сильнее всего завышает вероятность относительно
  (более информированного) рынка; плюс **переоценка темпа** (prior из высокоактивных 2024–2025 периодов).

---

## 1. Предметная область и режим работы

Целевые рынки — **только** «tweet-count bracket markets» вида:

> «Will Elon Musk post **40–65** tweets from May 7 to May 9, 2026?»

Логика выбора именно этих рынков:
- сигнал (число постов) **наблюдаем напрямую** в реальном времени через XTracker;
- задача сводится к оценке **скорости публикации**, а не к суждению о намерении/тональности твита;
- в начале окна маркетмейкер прайсит по исторической базе, и байесовское обновление по наблюдаемому
  темпу может расходиться с этой ценой.

Режимы исполнения:
- **Режим B (текущий, единственный активный):** дашборд показывает сигнал → пользователь вручную
  открывает Polymarket, вручную ставит/пропускает, вручную логирует решение. Код физически не может
  разместить ордер.
- Режим A (полуавтомат, MetaMask/EIP-712) и Режим AUTO (полный автомат) — в будущем, не реализованы.

---

## 2. Высокоуровневая архитектура

```
XTracker API  ──/api/users/elonmusk/posts──┐  (живой счётчик твитов за период)
                                            │
Polymarket Gamma API ──/events──────────────┤  (обнаружение рынков, цены, feeSchedule)
                                            ▼
                                ┌──────────────────────────┐
                                │       FastAPI backend     │
                                │  POST /api/count-signals  │  ← главный эндпоинт
                                │  GET  /api/signal-history │
                                │  ───────────────────────  │
                                │  Gamma-Poisson модель     │
                                │  fees · EV · Kelly · gamma│
                                │  + гейты отбора сигнала    │
                                └────────────┬─────────────┘
                                             ▼
                                ┌──────────────────────────┐
                                │      React dashboard      │
                                │  EventPicker / BracketTable│
                                │  LiveCountBar / AnalysisPanel│
                                │  PaperTradingPanel        │
                                └────────────┬─────────────┘
                                             ▼  Режим B (ручной ввод)
                                       Polymarket UI
```

Стек: **бэкенд** FastAPI / Uvicorn / httpx (async), хранилище **DuckDB** (локально);
**фронтенд** React 18 + TypeScript / Vite / TanStack Query / Recharts / Tailwind. Legacy LLM endpoints —
optional/низкий приоритет, **в основном count-signal пайплайне не используются**.
Целевой runbook использует Python 3.12; локально на 2026-06-21 наблюдалось два runtime: project
`.venv` = Python 3.12.10 / DuckDB 1.2.2, global `python3` = Python 3.14.4 / DuckDB 1.5.2.

Важная архитектурная деталь: данные рынка (`question`, `close_date`, `p_market`, `feeSchedule`,
`best_bid/ask`, `volume_24h`, `token_id`) фронтенд берёт из `/api/markets` и **передаёт телом** в
`POST /api/count-signals`. Это сделано, чтобы избежать повторного обращения к Gamma и ошибок
conditionId-lookup. При расчёте сигнала бэкенд ходит в XTracker за счётчиком и, когда передан
`token_id`, в CLOB `/book` за order-book snapshot для OBI/VAMP/spread/slippage gates. В Gamma повторно
он не ходит.

---

## 3. Источники данных

### 3.1 Обнаружение рынков (Gamma)
`backend/data/polymarket.py`. Primary: `GET /events?series_slug=elon-tweets&closed=false&limit=200`, плюс
бэкенд-фильтры `close_date > now` и `resolved=false`. **Fallback** (если usable tweet-count рынков < 3):
`GET /events?tag=Elon+Musk&closed=false&limit=200`. На 2026-05-30 tag-поиск возвращал 0
пригодных событий, а `series_slug=elon-tweets` — 3 открытых события. Поэтому series стал
основным путём обнаружения, tag — fallback. Market rows с malformed/missing `outcomePrices` отбрасываются; парсер больше
не подставляет synthetic `0.5/0.5`, чтобы `p_market` не возникал из fallback-допущения.

### 3.2 Живой счётчик твитов (XTracker)
`backend/data/xtracker_count.py`. `GET https://xtracker.polymarket.com/api/users/elonmusk/posts?startDate=…&endDate=…`.
- `effective_end = min(period_end, now)` — будущие твиты не считаются.
- Считаются оригинальные посты, цитаты, репосты; **прямые ответы исключаются** (`_is_countable_post()` —
  защитный слой; при неоднозначности пост **включается**, чтобы не занижать).
- **Корректирующий коэффициент = 1.0** (`TWEET_COUNT_CORRECTION`). Это решение DATA-09/DATA-10: на 14/14
  resolved-окнах `len(/posts)` совпало с официальным `Post Counter`, поэтому плоский множитель отключён
  (ранее был 0.932, теперь живёт только в held-out скрипте проверки).
- Кеш счётчика в `/api/count-signals`: in-memory, TTL = 60 c.

### 3.3 Исторические окна для prior
`backend/data/historical_rates.py`. 58 включённых датированных окон (+10 исключённых как metadata).
Состав: 32 «exact-count» окна (27 `kaggle_csv` + 4 `xtracker_count` + 1 `reviewed_exact_count`) и 26
`polymarket_resolved_bracket`, помеченных `interval_censored` (для них хранится `count_min/count_max`,
а в текущем фите используется midpoint как точечная оценка). Live-калибровочные окна из фита исключены.

---

## 4. Математическое ядро (как реализовано в коде)

Файлы: `backend/engine/rate_model.py`, `backend/engine/tweet_count.py`, `backend/engine/activity_profile.py`.

### 4.1 Prior: Gamma(α₀, β₀) на скорость λ (твитов в эффективный час)

Подбор — **method of moments с экспоненциальным recency-весом** (`fit_recency_weighted`):

```
r_i = count_i / hours_i                         # темп в окне i
w_i = exp(−ln(2) · Δt_i / τ),  τ = 45 дней      # вес по давности окна
Δt_i = (reference_date − window_end_i) в днях
m_w = Σ w_i r_i / Σ w_i
v_w = Σ w_i (r_i − m_w)² / Σ w_i                 # взвешенная дисперсия (без поправки Бесселя)
α₀ = m_w² / v_w
β₀ = m_w / v_w
```

Правило walk-forward: окна с `window_end > reference_date` исключаются (нет look-ahead).
`reference_date` по умолчанию = **сегодня** (`date.today()`), то есть live-prior пересчитывается при
старте процесса.

**Подтверждённые прогоном значения live-prior** (`load_model()`, n=58, τ=45, `reference_date=2026-06-21`):

| Параметр | Значение |
|---|---|
| α₀ | **6.3464** |
| β₀ | **4.5443** |
| E[λ] = α₀/β₀ | **1.3966** твит/эфф-час |
| σ[λ] = √α₀/β₀ | 0.551 твит/эфф-час |
| implied среднее за 48ч (flat) | ≈ **67.0** твитов |
| implied среднее за 168ч (нед.) | ≈ **234** твита |

> ⚠️ **Важно:** в `rate_model.py` константы
> `DEFAULT_ALPHA=5.2082, DEFAULT_BETA=3.8610` (E[λ]=1.349) — это **только fallback** при недостатке данных;
> реально загружаемая модель на 2026-06-21 — **6.3464 / 4.5443 (E[λ]=1.3966)**.
> Значения **6.4137 / 4.5933** относятся к историческому snapshot на 2026-06-05.

### 4.2 Posterior (сопряжённое обновление)
После наблюдения `k = tweets_so_far` за `h_eff` эффективных часов:
```
λ | data ~ Gamma(α₀ + k, β₀ + h_eff)
α_post = α₀ + k,  β_post = β₀ + h_eff
E[λ | data] = (α₀ + k) / (β₀ + h_eff)
```
`rate_per_hour` в ответе API = это апостериорное среднее (в коде свойство названо `prior_mean_rate`,
но вызывается на posterior-объекте).

### 4.3 Проекция остатка: NegativeBinomial
Будущее число твитов `X` за `T_eff` оставшихся эффективных часов, маргинализованное по posterior:
```
X | data ~ NegBin(r = α_post, p = β_post / (β_post + T_eff))
```
NegBin (а не Poisson) выбран ради корректной неопределённости на ранней стадии, моделирования
overdispersion («burst»-поведение Маска) и сходимости к Poisson при k ≫ α₀.
CDF считается **без scipy**: log-sum-exp по pmf для малых параметров, нормальная аппроксимация при
`r > 200` или `mean > 150`.

### 4.4 Вероятность брекета
`remaining_min = max(0, bracket_min − k)`; `remaining_max = bracket_max − k`.
```
если T_eff ≤ 0 (окно закрыто):  p = 1, если k попал в [min,max] (или ≥ min для «N+»), иначе 0
открытый брекет «N+»:           p = 1 − CDF(remaining_min − 1)
закрытый брекет [a,b]:          p = CDF(remaining_max) − CDF(remaining_min − 1)
```
`p_model` клиппится в [0,1]. CI = `k + mean_future ± std_future`, где `mean_future = r(1−p)/p`,
`std_future = √(mean_future / p)`.

### 4.5 Профиль активности → эффективные часы
`activity_profile.py`. Маск в Остине (CDT = UTC−5); активность сильно зависит от часа. Сырые часы
заменяются **эффективными**: `h_eff = ∫ hourly_profile(t) dt` по UTC-часам интервала.
Профиль нормирован (среднее = 1.0, сумма = 24). Минимум ≈ **0.067** (UTC 10 = 05:00 CDT, сон),
максимум ≈ **1.798** (UTC 1 = 20:00 CDT, вечерний пик). Источник профиля — EMA-смесь ручного профиля
и 30-дневного распределения таймстемпов XTracker (η=0.15).

> Следствие: эффективное время «течёт» неравномерно. Ночью posterior почти не обновляется (h_eff мал),
> а EV-/gamma-гейты считаются от **сырых** часов до закрытия (`hours_remaining`), не от эффективных.

---

## 5. Сигнальный пайплайн — как он реально работает (`routes/count_signals.py`)

Это самый важный раздел для аудита, потому что **здесь код опережает `STRATEGY.md`**. Последовательность
внутри `POST /api/count-signals`:

1. **Парсинг брекета** из текста вопроса регексами: `40-65`, `240+`, `<40` (→ `[0, 39]`).
2. **Начало периода**: если есть `start_date` (event startTime) — берётся он; иначе парсится из текста
   вопроса и выставляется `count_quality="degraded", degrade_reason="missing_window_bounds"`.
   Если `period_start ≥ close_dt` → `degraded/invalid_window_bounds`, период форсится в `close − 24h`.
3. **Счётчик**: `fetch_tweet_count(period_start, now)` (или из кеша) → `apply_count_correction(×1.0)`
   → `tweets_so_far`.
4. **Tradeability-гейты** (`_tradeability_status`):
   - `spread_ok` = `(best_ask − best_bid) ≤ 0.05` (и `best_ask ≥ best_bid`);
   - `liquidity_ok` = `volume_24h ≥ $1000`;
   - `depth_ok = liquidity_ok` (полного L2-стакана нет; 24h-оборот используется как **прокси глубины**).
5. **p_model** = `compute_bracket_probability(...)` (раздел 4).
6. **gamma_factor** `g = √(hours_remaining / total_hours)`; `elapsed_fraction = hours_elapsed/total_hours`.
7. Если `p_market > 0`:

   **(a) Linear opinion pool — shrinkage к рынку (MODEL-02, есть в коде, НЕТ в `STRATEGY.md`):**
   ```
   p_market   = min(0.999, body.p_market)
   pool_weight = effective_elapsed / (effective_elapsed + effective_remaining)   # ∈ [0,1]
   p_final    = pool_weight · p_model + (1 − pool_weight) · p_market
   edge       = p_final − p_market
   raw_direction = YES если edge>0, NO если edge<0, иначе NONE
   ```
   То есть **весь нижеследующий пайплайн (edge, fee, EV, Kelly) считается от `p_final`, а не от
   «чистого» `p_model`.** В начале окна `pool_weight → 0` (мало эффективного времени прошло), и `p_final`
   почти равен рынку → edge≈0 → сигнала нет. К концу окна `pool_weight → 1`, и `p_final → p_model`.

   **(b) Комиссии** (`apply_fees`): `fee(q) = fee_rate·(q·(1−q))^exponent`, по умолчанию `rate=0.05,
   exponent=1` (макс 1.25% при q=0.5). `net_edge = |gross_edge| − fee` (учёт стороны), вычитается
   **до** EV-гейта.

   **(c) EV** (`compute_ev`): `ev_roi = edge / стоимость_позиции`. Порог по горизонту (от **сырых**
   `hours_remaining`):

   | Горизонт | EV_ROI порог (к **net** ROI) | Kelly safety α |
   |---|---|---|
   | < 6 ч | ∞ (блок) | 0 |
   | 6–48 ч | 0.12 | 0.15 |
   | 48–168 ч | 0.09 | 0.20 |
   | ≥ 168 ч | 0.07 | 0.25 |

   **(d) Гейт отбора сигнала** — сигнал разрешён, только если выполнено **всё** одновременно:
   ```
   raw_direction != NONE
   net_ev_roi ≥ ev_threshold                      # порог по горизонту
   P_FLOOR ≤ p_market ≤ 1−P_FLOOR                  # P_FLOOR = 0.12  (не торговать лонгшоты)
   |p_final − p_market| ≤ DELTA_MAX               # DELTA_MAX = 0.15 (кап агрессии против рынка)
   hours_remaining ≥ 6.0
   elapsed_fraction ≥ 0.15  ИЛИ  tweets_so_far ≥ 1 # MIN_OBSERVED — не ставить на голый prior
   not adams_gap.active                            # сейчас всегда True: volume_history пуст
   spread_ok И depth_ok И liquidity_ok
   count_quality == "ok"
   ```
   > Пункты `P_FLOOR`, `DELTA_MAX`, `MIN_OBSERVED` — это мand мitigations против adverse selection,
   > добавленные в код, но **отсутствующие в `STRATEGY.md §2.4`**.

   **(e) Kelly** (`compute_kelly`, side-aware):
   ```
   YES: f* = net_edge / (1 − p_market)
   NO:  f* = net_edge / p_market
   kelly_fraction = f* · min(safety, 0.25)
   recommended_size = bankroll · kelly_fraction
   ```
   **(f) Gamma-редукция и кап:**
   ```
   size_final = recommended_size · √(hours_remaining / total_hours)
   size_final = min(size_final, 0.10 · bankroll)     # абсолютный кап 10%
   ```
   Сигнал эмитится, только если `size_final > 0`.

8. Если `direction == NONE` → `kelly_fraction = recommended_size = size_final = 0`.
9. В фоне логируется `signal_history`: `p_model`, `p_final`, `p_market`, `tweets_so_far` плюс evidence
   snapshot (`direction`, `edge`, fee/EV/Kelly/size, `is_actionable`, `blocked_reasons`, best bid/ask,
   spread, slippage, volume, count/window quality, timing fields). Дедуп по 5 мин / Δ>0.005,
   retention 14 дней. Старый `GET /api/signal-history` остаётся chart-compatible. Raw L2 order-book levels
   **не сохраняются** в `signal_history`; сохраняются top-of-book и derived metrics.

`microstructure` (OBI/VAMP/spread/slippage) подключён к `/api/count-signals`, когда есть `token_id` и CLOB
`/book` доступен. `adams_gap` (детектор аномального объёма) реализован, но фактически **не подключён**:
нет live volume-history feed; `adams_gap` всегда возвращает неактивное состояние.

---

## 6. Инварианты (обязаны соблюдаться)

- `0 ≤ p_model ≤ 1`, `0 ≤ p_final ≤ 1`, `0 < p_market < 1` (валидация на входе/в движках).
- Применённый Kelly safety `≤ 0.25` (квартал-Kelly как максимум).
- `size_final ≤ 0.10 · bankroll` (абсолютный кап позиции).
- Никаких новых позиций при `hours_remaining < 6`.
- Никакого автоматического исполнения ордеров (read-only API).

---

## 7. Фронтенд, хранилище, тесты (кратко)

**Фронтенд.** `EventPicker` группирует брекеты по периодам (2d/7d/8d/monthly); `EventDetail` →
`LiveCountBar` (счёт + проекция + CI), `BracketTable` (p_model/edge/Kelly/direction по всем брекетам
через `useQueries`), `AnalysisPanel` (probability bars + LineChart `p_model` vs `p_market` + кнопки
BUY/SKIP и Paper BUY), `PaperTradingPanel` (виртуальный портфель, resolve/delete/auto-resolve).
Vite-proxy `/api → :8000` (без CORS).

**DuckDB** (`data/migrations/`): таблицы `markets`, `tweets`, `estimates`, `signal_history`,
`paper_trades` (+ bankroll). Paper-trade при покупке уменьшает банкролл на размер позиции и возвращает
его при resolve/void/delete. Auto-resolve дёргает Polymarket API; трейды старше 7 дней без рынка → void
(pnl=0, возврат банкролла).

**Тесты/верификация (последний прогон в репо):**
- `pytest backend/tests/unit backend/tests/integration -q` → **316 passed**.
- `frontend: npx tsc --noEmit` → чисто.
- Backtest: `backtest_count_signals.py` — 13 рынков (см. раздел 8).

---

## 8. Что получается и что НЕ получается (эмпирика, без приукрашивания)

### 8.1 Что работает (подтверждено)
- **Инженерия конвейера**: обнаружение рынков (после фикса series-fallback), счёт, модель, гейты,
  paper trading, график истории и evidence snapshot logging — реализованы.
- **Паритет счётчика**: `len(/posts) == Post Counter` на 14/14 resolved-окнах (DATA-09); correction=1.0.
- **BT-06 validation drift исправлен**: default backtest больше не использует stale `0.932`; live default
  берётся из `backend.data.xtracker_count.TWEET_COUNT_CORRECTION = 1.0`.
- **Focused validation passed**: `py_compile` для изменённых Python-файлов; `pytest`
  `backend/tests/backtest/backtest_count_signals.py -q` → 8 passed; `pytest`
  `test_db_schema.py`, `test_xtracker_count.py`, `test_signal_flow.py` → 34 passed.

### 8.2 Что не работает (главное)
**Прибыльность не доказана; на имеющихся данных — стабильный минус.**

BT-06 default walk-forward backtest (67 markets, real XTracker timestamps, correction=1.000, CLOB hourly
price snapshots, 15-minute execution delay):

| Метрика | Значение |
|---|---|
| Replay PnL | **−$173.45** |
| Trades / win rate | **64 trades, 29/64 wins = 45.3%** |
| Fees / spread | **$16.36 fees, $56.40 spread** |
| Market-total Brier | **1.0070** across 201 market-checkpoints |
| Normalized per-bracket Brier | **0.0450** |
| Checkpoint normalized Brier | **0.0409 / 0.0442 / 0.0500** at 25/50/75% |

Correction comparison on the same fixture:

| Correction | Net PnL | Normalized Brier | Hit rate | Trades |
|---|---:|---:|---:|---:|
| 1.000 live | **−$173.45** | 0.0450 | 0.453 | 64 |
| 0.932 legacy diagnostic | **−$312.31** | 0.0447 | 0.262 | 65 |

ALPHA-02 stratified alpha test (`tau_days=45`, 4314 comparable bracket samples):

| Metric | Value |
|---|---:|
| Brier_market | **0.038889** |
| Brier_model | **0.052782** |
| Brier_final | **0.043999** |
| Actionable bracket-points | **179** (YES=96, NO=83) |
| Actionable Brier_market | **0.158009** |
| Actionable Brier_final | **0.165234** |
| Actionable realized edge | **−0.0018** |
| Final verdict | **NO-ALPHA** |

Policy-grid validation (`policy_grid_search.py`, 3000 configs, train=40 / validation=13 / OOS=14):

| Policy | OOS net PnL | OOS bootstrap CI | OOS Brier_market | OOS Brier_final | Verdict |
|---|---:|---:|---:|---:|---|
| Current defaults (`floor=0.12, delta=0.15, obs=0.15, spread=0.05, slip/edge=0.50`) | **−$53.79** | **[−$161.39, +$70.62]** | 0.1601 | 0.1653 | **DEFAULT_POLICY_UNVALIDATED** |
| Train-screened validation-selected (`floor=0.12, delta=0.08, obs=0.00, spread=0.03, slip/edge=0.50`) | **−$1.54** | **[−$72.02, +$93.21]** | 0.1889 | 0.1831 | **NO_VALIDATED_POLICY** |

Therefore the policy gates are no longer only undocumented manual numbers, but they are **not validated** as
profitable or alpha-producing. Runtime thresholds should not be changed from this grid until a future OOS run
has a positive PnL CI lower bound and `p_final` beats `p_market` on the tradable subset.

Paper trading historical note remains negative: prior closed sample had **0 wins / 9**, Net PnL **−$279**,
Brier **0.29**, ECE **0.49**.

### 8.3 Рабочая гипотеза проблемы (требует вердикта аудитора)
1. **Переоценка темпа / нестационарность prior.** E[λ]=1.396 твит/эфф-час откалиброван по 58 окнам,
   многие из 2024–2025 (выборы, DOGE — высокая активность). За неделю prior ожидает ≈234 твита,
   P(итог ≥ 200/нед) ≈ 0.61 по голому prior. Темп Маска в мае 2026 заметно ниже → завышены вероятности
   верхних брекетов.
2. **Adverse selection в правиле отбора.** Сигнал срабатывает только при `p_final ≫ p_market` — а это
   ровно те брекеты, где модель ошибается сильнее всего относительно (лучше информированного) рынка.
   Парадокс-сигнатура: **отличная агрегатная калибровка (Brier 0.033) при ~0% hit rate на торгуемом
   подмножестве**.
3. **Усугубление:** часть сделок сделана при `tweets_so_far ≈ 0` — фактически ставка на голый prior до
   того, как байес-обновление успело скорректировать (частично адресовано гейтом `MIN_OBSERVED`).

---

## 9. Расхождения «код ↔ документация» (критично для непредвзятой проверки)

| # | Тема | Документ говорит | Код делает | Влияние |
|---|---|---|---|---|
| 1 | **p_final pooling** | Теперь зафиксировано в `STRATEGY.md` и `GEM_PROMPT.md` | `count_signals.py`: `p_final = w·p_model + (1−w)·p_market`, edge/fee/EV/Kelly считаются от **p_final** | Высокое: меняет и edge, и размер; рано в окне edge≈0 |
| 2 | **Гейты отбора** | Теперь зафиксированы в `STRATEGY.md` и `GEM_PROMPT.md` | В коде есть `P_FLOOR=0.12`, `DELTA_MAX=0.15`, `MIN_OBSERVED=0.15`, spread≤0.05, vol≥$1000, count_quality | Высокое: резко сужает множество сделок |
| 3 | **Параметры prior** | `rate_model.py` fallback: α₀=5.208, β₀=3.861, E[λ]=1.349 | `load_model()` на 2026-06-21 реально даёт α₀=**6.3464**, β₀=**4.5443**, E[λ]=**1.3966** | Среднее: fallback, старый 2026-06-05 fit и live fit нельзя смешивать |
| 4 | **Метки горизонта** | `STRATEGY.md`: пороги на 6/48/168ч | `ev.horizon_label()` использует другие границы для текстовой метки (24/72/336ч) | Низкое: косметика, на логику не влияет (пороги берутся из `ev_threshold_for_horizon`) |
| 5 | **Adams Gap / microstructure** | Перечислены как часть риск-слоя | CLOB microstructure подключён через `/book`; Adams Gap **не подключён** (нет volume feed) | Среднее: book/slippage gates уже действуют, но anomaly-volume защита отсутствует |
| 6 | **rate_per_hour** | подаётся как «темп» | Возвращается апостериорное среднее α_post/β_post; свойство названо `prior_mean_rate`, вызвано на posterior | Низкое: смысловая путаница в именах |

`docs/audits/2026-05-30-system-audit.md` уже зафиксировал часть рассинхрона (fee 0.018→0.05/exp,
backtest-цифры, auth, legacy-правило edge<0.05). Раздел 9 — текущий срез на 2026-06-01.

---

## 10. Открытые вопросы к аудитору (то, что НЕ решено)

Из `docs/gemini/2026-05-30-regime-prior-question.md` и `…-adverse-selection-followup.md` — остаются
открытыми:

1. **Диагноз.** Подтвердить/опровергнуть: это adverse selection, и «хорошая агрегатная калибровка при
   плохом торгуемом подмножестве» — её сигнатура? Есть ли «голый» prior overprojection поверх этого?
2. **Чинить ПРАВИЛО ОТБОРА, а не prior.** Достаточны ли уже внедрённые `P_FLOOR=0.12` и `DELTA_MAX=0.15`?
   Нужен ли calibrated-edge gating (торговать только после доказанной калибровки именно торгуемого
   подмножества)? Какая комбинация?
3. **Pooling: линейный или logit?** Корректна ли байесовски линейная свёртка `p_final`, или нужен
   log-odds пул? Как задавать вес `w` (через observed_fraction vs posterior precision), чтобы не было
   **double-counting** неопределённости вместе с regime-prior?
4. **Regime-prior.** При ~58 окнах и нестационарности — какой подход (recency-MoM / regime-multiplier /
   иерархический) даёт лучший баланс bias/variance без переобучения на шум? (Свип τ показал, что τ сам
   по себе не помогает.)
5. **Статистика принятия решений.** Сколько минимум сделок N нужно, чтобы оценка матожидания была
   значимой (сейчас 13/1 и 9/0)? Есть ли принципиальный тест «есть ли у модели ВООБЩЕ эксплуатируемое
   преимущество над этим рынком», который стоит прогнать до любой дальнейшей оптимизации?
6. **Калибровка на profit, а не только Brier.** Как пересобрать EV/edge-пороги по live-PnL после
   накопления ≥50 resolved BUY?

---

## 11. Карта файлов для проверки

| Что | Путь |
|---|---|
| Главный эндпоинт / гейт отбора | `backend/routes/count_signals.py` |
| Ядро Gamma-Poisson | `backend/engine/rate_model.py` |
| Обёртка вероятности брекета | `backend/engine/tweet_count.py` |
| Профиль активности (эфф. часы) | `backend/engine/activity_profile.py` |
| Комиссии / EV / Kelly / gamma | `backend/engine/fees.py`, `ev.py`, `kelly.py`, `gamma_reduction.py` |
| Prior + load_model | `backend/data/historical_rates.py` |
| Счётчик XTracker | `backend/data/xtracker_count.py` |
| Обнаружение рынков | `backend/data/polymarket.py` |
| Backtest + логика отбора сделки | `backend/tests/backtest/backtest_count_signals.py` |
| Источники истины (могут быть устаревшими) | `STRATEGY.md`, `CONTEXT.md`, `STATE.md`, `GEM_PROMPT.md` |
| Аудит 2026-05-30 | `docs/audits/2026-05-30-system-audit.md` |
| Запросы к Gemini (диагноз) | `docs/gemini/2026-05-30-*.md` |

> Рекомендация для непредвзятого аудита: при противоречии между этим файлом, `STRATEGY.md` и кодом —
> **истина в коде** (`backend/`). Этот документ описывает именно поведение кода на 2026-06-01.
