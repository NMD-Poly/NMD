# STATE.md — Текущее состояние проекта

## Мета
- Последнее обновление: 2026-07-08 (TEE-103 local gap-repricing scheduler support)
- Владелец: Максым
- Текущая фаза: **Активная торговля / Режим B**

---

## 1. Текущая цель

Система работает в Режиме B. Последний блок работ закрыл paper trading cleanup, historical import, расширение prior data, chart history, bracket-level tradability и CLOB book gates. Текущий фокус:
- ✅ **ACC-01/02/03**: Activity profile + α₀/β₀ лог + h_eff в live предсказаниях
- ✅ **HT-01**: Kaggle CSV importer + 2024 Q4 / 2025 Q1 окна в `HISTORICAL_WINDOWS`
- ✅ **CALIB-03**: `historical_rates.py` очищен до 58 независимых окон (+10 excluded metadata); live `load_model()` на 2026-06-21 даёт α₀=6.3464 β₀=4.5443 E[λ]=1.3966
- ✅ **CHART-01a/b**: `signal_history` backend + LineChart p_model vs p_market
- ✅ **BUG-09**: Gamma discovery больше не зависит от `active=true`; fallback на `series_slug=elon-tweets`
- ✅ **BUG-10**: `elon-tweets` series primary discovery, bracket-level read-only status, CLOB book/depth gates in `/api/count-signals`
- ✅ **BT-06 #78 local**: backtest default aligned to live correction=1.000; Brier is still computed from real midpoint history; PnL replay now requires explicit historical bid/ask and is not inferred from midpoint-only CLOB rows
- ✅ **ALPHA-02 #70 local**: stratified alpha test now reports `p_market`/`p_model`/`p_final` and tradable subset; verdict `NO-ALPHA`
- ⚠️ **POLICY-GRID local**: policy gates still split train/validation/OOS, but current historical fixture has midpoint-only CLOB prices, so executable PnL validation is `INSUFFICIENT_EXECUTION_DATA`
- ✅ **DIAG recovery tooling**: `alpha_test.py` now prints deep segment
  diagnostics; `policy_grid_search.py` now prints selected/default OOS segment
  diagnostics.
- ✅ **CALIB offline candidate harness**: `offline_candidate_math.py` compares
  interval-censored prior and pooling candidates without changing live defaults.
- ✅ **SAFE/PAPER boundary**: count-signals responses expose
  `execution_mode=paper_only` and `sizing_mode=simulation`; paper trades can
  persist `p_final`.
- ✅ **GONOGO evaluator**: `evaluate_gonogo.py` provides read-only paper evidence
  gates with `GO` / `NO_GO` / `INSUFFICIENT_DATA`; it now fails closed unless
  execution evidence is complete enough and profitable after actual fill costs.
- 🔴 **CALIB-04 #79**: Gemini decision on whether to stop, redesign prior/pooling, or collect forward evidence
- 🟡 **SCHED-01 / TEE-24 local**: repo-side scheduler готов; локальный dry-run
  scheduler loop восстановлен под `screen` без остановки backend listener.
  `/api/scheduler-health.scheduler.fresh=true`, последний verified scheduler
  run `2026-06-26T17:47:08.769325+00:00` advanced across a 300-second loop
  interval. Latest inspected cycle was dry-run with `markets_seen=72`,
  `signals_seen=72`, `actionable=1`, `paper_trades_written=0`, `errors=[]`.
  Общий статус всё ещё `degraded`, потому что paper accounting unreconciled
  (`bankroll_delta=-27.70`) и текущие expired open rows требуют gated apply.
- 🟡 **TEE-25 paper state**: summary diagnostics expose
  current expired/open drift again after the June 19-June 26 rows aged.
  Current live summary: `expired_open_count=4`, `open_count=5`,
  `resolved_count=53`,
  `duplicate_open_group_count=1`, `duplicate_open_trade_count=2`,
  `paper_bankroll=1172.48`, `expected_bankroll=1200.18`,
  `bankroll_delta=-27.70`. New duplicate open `(market_id, direction)` rows are
  rejected at the API boundary. Read-only auto-resolve preview returned
  `resolved_count=4`, `skipped_count=1`, `voided_count=0`; no apply was
  performed because mutating current DuckDB paper rows is a gated operator
  decision.
- 🟡 **TEE-26 backup snapshot**: local `POST /api/admin/duckdb-backup` now writes
  backend-owned DuckDB snapshots to `.scratch/backups` when
  `DUCKDB_BACKUP_DIR` is unset outside production. `/api/scheduler-health` now
  reports `backup.fresh=true` after a backup. `evaluate_gonogo.py
  --use-backend-backup` runs while the backend owns the live DB and currently
  returns `NO_GO` on 53 samples. Overall health remains `degraded` because
  paper accounting is unreconciled. A same-second backup path-collision
  hardening is implemented locally but not committed/restarted yet.
- 🟡 **TEE-20 accounting drift**: `paper_accounting_report.py
  --use-backend-backup` attributes the remaining `bankroll_delta=-27.70` to an
  unreconciled legacy/manual/deleted-row gap. Current rows imply
  `expected_bankroll=1200.18` from `initial_bankroll + realized_pnl -
  open_stakes`, while `paper_config` stores `1172.48`; without an immutable
  paper ledger or deleted-row history the exact missing row/event cannot be
  proven. No repair was applied.
- ✅ **TEE-5 manual fill evidence**: paper trades now carry optional manual
  execution metadata (`manual_opened_at`, `manual_submitted_at`,
  `manual_filled_at`, intended/filled size, actual fill price, fill status, and
  no-fill reason). `PATCH /api/paper-trades/{id}/fill` updates this metadata
  after manual execution; `filled` and `no_fill` states fail closed when
  required evidence is missing. No wallet/order path was added.
- ✅ **TEE-6 signal-trade links**: new count-signal responses expose
  `signal_recorded_at` and `quote_snapshot_id`; frontend Paper BUY and the
  paper scheduler pass them into new paper trades. `paper_trades` stores both
  as nullable legacy-safe link fields, enabling joins to `signal_history` and
  `signal_quote_snapshots` while leaving old rows explicitly unlinked.
- ✅ **TEE-102 paper strategy/exit schema local**: `paper_trades` now stores
  `strategy_id`, `entry_reason`, virtual exit evidence, and `round_trip_pnl`.
  Legacy rows default to `count_signal_hold_to_resolution`; duplicate open
  guards now apply per `(market_id, direction, strategy_id)`. This does not
  enable scheduler gap entries, repricing exits, real-money execution, or any
  formula change.
- ✅ **TEE-103 gap-repricing scheduler support local**: paper scheduler
  candidates, persisted dry-run manual-execution journal rows, and apply
  payloads now carry `strategy_id=gap_repricing` and
  `entry_reason=gap_entry`. Existing open trade checks now use
  `(market_id, direction, strategy_id)` so legacy
  hold-to-resolution rows do not block bounded gap-repricing paper candidates,
  while same-strategy duplicates are skipped explicitly. This reuses existing
  count-signal gates and still refuses `EXECUTION_MODE=AUTO`; it does not add
  repricing exits, reports, UI, real-money execution, or formula changes.
- ✅ **TEE-107 auto-paper operating gate docs local**: runbook/TDD now separate
  `gap_repricing` dry-run evidence, controlled paper apply, repricing exit
  monitor, repricing report, and live-money states. Docs preserve the current
  hard gates: no stale scheduler, no unreviewed apply loop, no missing quote
  evidence, no live approval from ordinary paper PnL, no `EXECUTION_MODE=AUTO`,
  and no wallet/signing/order path.
- ✅ **TEE-8 execution realism report**: `execution_realism_report.py` is
  read-only and marks current paper evidence incomplete:
  `total_trades=58`, `resolved_trades=53`, `complete_execution_count=0`,
  `execution_completeness=0.0`, missing source links on all 58 rows, missing
  fill metadata on all 58 rows, `quote_snapshot` missing on 57 rows,
  `idealized_pnl=207.88`, `execution_net_pnl=null`.
- ✅ **TEE-9 Go/No-Go execution gate**: `evaluate_gonogo.py` no longer promotes
  idealized paper entry prices. `GO` requires source signal links, bid/ask quote
  evidence, actual fill metadata and latency, execution completeness `>=95%`,
  positive execution PnL after costs, positive market-level bootstrap lower
  bound, and the existing Brier/hit-rate gates. Explicit `no_fill` reasons are
  evidence for reporting but do not count as execution PnL samples. Latest
  backend-created snapshot: `NO_GO`, `Samples=53`,
  `Execution completeness=0/53`, missing source/quote/fill/latency evidence on
  all 53 resolved samples, execution PnL unavailable.
- ✅ **TEE-28 event grouping API**: `GET /api/markets?musk_only=true` now keeps
  event-slug bracket groups complete when applying `limit`. The row count may
  exceed the numeric limit to finish the group that crosses the cutoff. Latest
  local smoke check: default response `62` rows / `3` slugs, `limit=500`
  response `88` rows / `4` slugs, `0` partial default groups vs `limit=500`.
- ✅ **TEE-27 recent closed events**: EventPicker's Musk market request now asks
  for `include_recent_closed=true&recent_closed_days=14`. Backend discovery
  keeps scheduler/direct callers opt-in, filters XTracker closed trackings to
  the bounded window, sorts active/future events first, then recent closed
  events for readonly review. Latest local API smoke: active-only `limit=500`
  returned `88` rows / `4` slugs; recent-closed mode returned `252` rows /
  `14` slugs, including June 22-24, June 16-23, and June 20-22 closed events.
- ✅ **TEE-30 EventPicker grouping**: EventPicker now groups markets by
  `market.slug` first and derives labels/window days from `start_date` /
  `close_date` when available, with question parsing kept as fallback. Older
  closed-style rows like `Will Elon tweet less than 40 times?` now stay in one
  event row when they share an event slug.
- ✅ **TEE-29 EventPicker tab reset**: EventPicker now derives an effective
  visible tab when the previous tab disappears after refetch, so stale filters
  like `2d` no longer show `No active markets` while `All` or `7d` has events.
  If the selected event vanished, the first filtered event is selected.
- 🤖 **AI workflow**: Gemini Gem "Polymarket Manager" формирует Codex-тикеты; Codex реализует, валидирует, обновляет контекст и делает task commit после зелёной проверки, если тикет разрешает.
- Ветка разработки: `feature/accuracy-improvements`

---

## 2. Снапшот статуса

| Слой | Статус | Примечания |
|------|--------|-----------|
| Gamma-Poisson модель | ✅ Обновлено | 58 независимых окон; live fit на 2026-06-21: α₀=6.3464 β₀=4.5443 E[λ]=1.3966 твит/эфф-час — параметры логируются при старте |
| XTracker tweet count | ✅ Исправлено | DATA-09 подтвердил `len(/posts) == Post Counter` на resolved окнах; default correction=1.0 |
| Activity profile | ✅ Обновлено | EMA blend η=0.15 из 781 постов; mean=1.0 min=0.067 max=1.798 |
| Fees, Kelly, EV, Gamma | ✅ Готово | Все модули реализованы и протестированы |
| POST /api/count-signals | ✅ Готово | Полный пайплайн: count → p_model → signal |
| GET /api/markets | ✅ Исправлено | Gamma `series_slug=elon-tweets` primary; invalid/missing `outcomePrices` are skipped, not defaulted to synthetic `0.5/0.5` |
| POST /api/decisions | ✅ Исправлено | BUY/SKIP → DuckDB; p_market=null блокирует лог; summary возвращает записи |
| Фронтенд: EventPicker | ✅ Готово | Периоды + фильтр 2d/7d/8d/monthly |
| Фронтенд: BracketTable | ✅ Готово | p_model, edge, Kelly, direction |
| Фронтенд: LiveCountBar | ✅ Готово | Прогресс + CI + time bar |
| Фронтенд: AnalysisPanel | ✅ Готово | Probability bars + Recharts + BUY/SKIP |
| Paper Trading | ⚠️ Degraded evidence mode | DuckDB + API + Dashboard + Paper BUY кнопка готовы; scheduler API cycle + health + systemd templates готовы. Локальный dry-run scheduler loop fresh под `screen`; backend backup is fresh after TEE-26. TEE-5 records paper-only manual fill metadata, TEE-6 links new paper trades to signal/quote evidence, TEE-102 adds strategy/virtual-exit schema, and TEE-103 makes scheduler gap-repricing metadata/open-key handling strategy-aware. Общий health остаётся `degraded`: TEE-20 attributes paper accounting drift to an unreconciled legacy gap (`bankroll_delta=-27.70`), summary reports 4 expired open rows and 1 duplicate open group, paper trades не пишутся без `--apply`. |
| Adams Gap | ⚠️ Реализован | Не подключён (нет volume feed) |
| CLOB book gates | ✅ Подключено | `/api/count-signals` fetches CLOB `/book` when `token_id` exists and uses OBI/VAMP/spread/depth/slippage gates without order execution; new calls persist bounded bid/ask quote evidence or explicit missing-book reason in `signal_quote_snapshots` |
| Policy gate validation | ⚠️ Insufficient execution data | `policy_grid_search.py`: train=40/validation=13/OOS=14, but current historical fixture has no explicit bid/ask rows, so PnL/trade validation is blocked instead of simulated from midpoint-only prices |
| Recovery diagnostics | ✅ Ready | Deep alpha segments + policy OOS segment diagnostics are read-only and do not mutate runtime defaults |
| Offline candidate math | ✅ Ready | `offline_candidate_math.py` evaluates interval prior and pooling candidates as promotion candidates only |
| Paper-only boundary | ✅ Ready | Count signals explicitly return `paper_only` / `simulation`; UI labels size as simulated |
| Execution realism report | ✅ Ready; evidence incomplete | `execution_realism_report.py --use-backend-backup` reports missing source links, quote snapshots, fill metadata, latency, execution PnL, and slices; current evidence is `INCOMPLETE_EXECUTION_EVIDENCE`. |
| Go/No-Go evaluator | ✅ Ready; current result NO_GO | `evaluate_gonogo.py` requires ≥50 resolved paper trades, execution completeness `>=95%`, source/quote/fill/latency evidence, positive execution PnL after actual fill costs, positive market-level bootstrap lower bound, and existing calibration gates. Current backend-created snapshot fails closed with `0/53` complete execution samples. |
| Brier α-коррекция | ⚠️ Структурно готово | Ждёт ≥ 50 разрешённых BUY |
| Backtesting | ⚠️ Brier verified; execution replay blocked | BT-06 default: 67 markets, correction=1.000, normalized Brier ≈0.0450. Historical PnL/trades are not reported from midpoint-only CLOB prices; execution replay requires explicit bid/ask snapshots |
| historical_rates.py helper | ✅ Готово | 58 clean prior windows + 10 excluded metadata; add_resolved_market() + validation tests |
| Signal history chart | ✅ Timestamp fixed | `GET /api/signal-history` + LineChart p_model vs p_market; `signal_history` keeps chart/signal diagnostics, while `signal_quote_snapshots` owns bounded execution quote evidence. New history/health timestamps are `TIMESTAMPTZ`; scheduler health handles legacy naive rows as local process time before UTC age calculations. |
| BUG-02: MARKET=0¢ / ложные YES | ✅ Исправлено | p_market=null → "—" в UI; 239 тестов ✅; TS чистый |

---

## 3. Завершённые фазы

### Фаза 1 — Ядро бэкенда ✅

| Задача | Статус |
|--------|--------|
| FastAPI scaffold | ✅ |
| Polymarket Gamma коннектор | ✅ |
| Движок Kelly | ✅ |
| Движок EV / fees / gamma | ✅ |
| Pydantic схемы | ✅ |
| DuckDB + схема | ✅ |
| Unit-тесты | ✅ |

### Фаза 2 — Фронтенд ✅

| Задача | Статус |
|--------|--------|
| React + Vite scaffold | ✅ |
| TanStack Query | ✅ |
| EventPicker + период-группировка | ✅ |
| BracketTable | ✅ |
| LiveCountBar + CI визуализация | ✅ |
| AnalysisPanel + Recharts | ✅ |
| Vite proxy (нет CORS) | ✅ |
| Bankroll input | ✅ |

### Фаза 3 — Gamma-Poisson модель ✅ (Пивот от сентимент-Байеса)

**Пивот (2026-05-07):** Вместо сентимент-анализа твитов (BF × sentiment × entity_match × recency) — прямой Gamma-Poisson учёт количества твитов для bracket markets.

| Задача | Статус |
|--------|--------|
| GammaPoissonModel (rate_model.py) | ✅ |
| NegBin CDF без scipy | ✅ |
| Activity profile (activity_profile.py) | ✅ |
| compute_bracket_probability() | ✅ |
| POST /api/count-signals | ✅ |
| Historical resolved windows (historical_rates.py) | ✅ 58 clean + 10 excluded metadata |
| XTracker tweet count (xtracker_count.py) | ✅ |
| Market discovery: Gamma tag + XTracker slugs | ✅ |
| Параллельный fetch (asyncio.gather) | ✅ |
| token_id parsing fix | ✅ |

---

## 4. Активный бэклог (приоритет ↓)

| ID | Задача | Приоритет | Влияние |
|----|--------|-----------|---------|
| ~~BT-01~~ | ~~Запустить backtest_count_signals.py~~ | ✅ Готово | Заменено BT-03 walk-forward replay; текущий replay PnL -$115.68 |
| ~~BT-02~~ | ~~Helper add_resolved_market()~~ | ✅ Готово | 8 тестов пройдено |
| ~~BUG-01~~ | ~~XTracker: исправить _is_countable_post()~~ | ✅ Готово | 46→113 твитов; delta 14% — API не отдаёт reply metadata |
| ~~BUG-02~~ | ~~MARKET=0¢ / ложные YES сигналы~~ | ✅ Готово | nullable p_market → "—" в UI |
| ~~BUG-03~~ | ~~Auto-resolve: логировать market_removed, использовать Gamma resolved/winner~~ | ✅ Готово | skipped_count в ответе; 5 тестов ✅ |
| ~~BUG-04~~ | ~~Auto-resolve не резолвил закрытые рынки — Gamma API fallback с closed=true~~ | ✅ Готово | fetch_market_by_id: 2-шаговый lookup; regression test ✅; 240 тестов ✅ |
| ~~BUG-05~~ | ~~Auto-resolve void по close_date если market=None~~ | ✅ Готово | market_close_date в paper_trades; void немедленно; 241 тест ✅ |
| ~~BUG-06~~ | ~~Bankroll сбрасывается между сессиями — абсолютный DB path + yield~~ | ✅ Готово | get_db() generator + parents[1] path; 243 теста ✅ |
| ~~BUG-07~~ | ~~Auto-resolve — парсить period_label для fallback + debug output~~ | ✅ Готово | _parse_period_end_date() + 24h grace; debug[] в ответе; 246 тестов ✅ |
| ~~FEAT-02~~ | ~~Alert-баннер для bracket с edge > 15%~~ | ✅ Готово | sticky баннер + dismiss sessionStorage + View scroll; build ✅ |
| ~~BUG-08~~ | ~~DuckDB WAL corruption — singleton + Lock + CHECKPOINT~~ | ✅ Готово | threading.Lock + close_db() в lifespan; WAL исчезает после shutdown ✅ |
| ~~FEAT-01~~ | ~~PRICE HISTORY area chart в AnalysisPanel~~ | ✅ Готово | AreaChart p_market + p_model, 50% ReferenceLine, placeholder < 2 точек ✅ |
| ~~PT-09~~ | ~~Auto-resolve void: трейды старше 7 дней без рынка → pnl=0, bankroll возврат~~ | ✅ Готово | voided_count в ответе; resolved_yes=NULL; 5 тестов ✅ |
| BT-06 | Honest walk-forward replay после count fixes | ✅ Локально выполнено | Count/Brier path aligned; historical PnL replay is now blocked until bid/ask data exists instead of using synthetic spread |
| ALPHA-02 | Стратифицированный alpha-test по фазе окна на реальной фикстуре | ✅ Локально выполнено | `p_final` лучше raw `p_model`, но хуже рынка; `FINAL VERDICT: NO-ALPHA` |
| CALIB-04 | Gemini prior/calibration decision | 🔴 Следующий | Нельзя менять математику без вердикта; текущие данные не дают Go |
| DIAG-01 | Deep alpha stratification | ✅ Готово | Price/direction/horizon/bracket/spread/slippage segment report |
| DIAG-02 | Policy OOS segment diagnostics | ✅ Готово | Selected/default OOS breakdown by price/direction/phase/spread |
| CALIB-04A/B/C | Offline candidate math report | ✅ Готово | Prior/pooling candidates are evaluated without live runtime mutation |
| SAFE-01 | Paper-only API/UI boundary | ✅ Готово | `execution_mode=paper_only`; `LOG BUY`; simulated size labels |
| UI-01 | Paper table clarity | ✅ Готово | `Actual bracket` нейтрален; WIN/LOSS отдельно по PnL, корректно для NO-сделок |
| SCHED-01 | Непрерывный live-paper scheduler | 🟡 Fresh dry-run locally; degraded health | Repo-side готов; TEE-24 восстановил supervised local dry-run loop под `screen` и доказал `scheduler.fresh=true` + advancement across repeated 300s intervals. Backup и paper accounting остаются degraded follow-ups before healthy collection. |
| SCHED-01a | Scheduler cycle primitive | ✅ Готово | Injectable dry-run cycle for future cron wrapper; no exchange execution path |
| SCHED-01b | Backend API scheduler cycle | ✅ Готово | FastAPI writer boundary; dry-run default; `--apply` writes paper trades; duplicate-open guard; structured scheduler errors |
| SCHED-01c | Scheduler health surface | ✅ Готово | `POST /api/scheduler-runs` + `GET /api/scheduler-health`; freshness and latest error visibility |
| SCHED-01d | 24/7 operational templates | ✅ Готово | systemd backend/scheduler/timer templates + runbook with preflight, health, rollback, Go/No-Go gates |
| GONOGO-01 | Paper evidence evaluator | ✅ Готово | Read-only evaluator with GO/NO_GO/INSUFFICIENT_DATA |
| LOG-01 | Накопить ≥50 разрешённых BUY/SKIP решений через AnalysisPanel | 🔴 Высокий | База для Brier α-коррекции |
| UX-01 | Error detail in EventPicker — показывать текст ошибки (уже добавлен) | ✅ Готово | |
| ~~UX-02~~ | ~~Автоматический выбор первого события при загрузке~~ | ✅ Готово | EventPicker.tsx:135 useEffect уже реализован |
| ~~UX-03~~ | ~~Период "закрыт" — показывать итог, не скрывать~~ | ✅ Готово | EventDetail.tsx:isClosed → PnL + Resolved + Readonly |
| ~~UX-04~~ | ~~Показывать все brackets, eager загрузка сигналов без cap~~ | ✅ Готово | 9eaff3f |
| RISK-01 | Подключить Adams Gap к /count-signals (нужен volume feed) | 🟡 Средний | Риск |
| RISK-02 | Brier α-коррекция Kelly при ≥ 50 BUY | 🟡 Средний | Риск |
| ~~PERF-01~~ | ~~Кеш count-signals в памяти (60с TTL) — избежать лишних XTracker запросов~~ | ✅ Готово | 595a3aa |
| AUTO-01 | Режим A: MetaMask подпись EIP-712 | 🟢 Низкий | Удобство |
| ~~PT-01~~ | ~~DuckDB схема paper_trades + paper_bankroll~~ | ✅ Готово | 329a12e |
| ~~PT-02~~ | ~~Backend API /api/paper-trades~~ | ✅ Готово | 6b7a5cf |
| ~~PT-03~~ | ~~Frontend Paper Trading Dashboard~~ | ✅ Готово | b98d75c |
| ~~PT-04~~ | ~~AnalysisPanel — кнопка Paper BUY~~ | ✅ Готово | 2fafefa |
| ~~ACC-02~~ | ~~Логировать α₀/β₀/E[λ] при старте модели~~ | ✅ Готово | 601e3b1 |
| ~~PT-05~~ | ~~Авторезолв paper trades через Polymarket API (backend)~~ | ✅ Готово | 0baf585 |
| ~~PT-06~~ | ~~Кнопка "Auto-Resolve All" в PaperTradingPanel~~ | ✅ Готово | UI кнопка реализована |
| ~~PT-10~~ | ~~Удаление paper trade: DELETE /api/paper-trades/{id} + кнопка в UI~~ | ✅ Готово | 8 тестов ✅; bankroll возврат для open; 404 для missing |
| ~~ACC-03~~ | ~~h_eff (activity-weighted hours) в live предсказаниях~~ | ✅ Готово | committed |
| ~~SECURITY-01~~ | ~~Bearer token auth для всех API endpoints~~ | ✅ Готово | f19ca26 |
| ~~HT-01a~~ | ~~Скрипт import_historical.py из Kaggle CSV~~ | ✅ Готово | backend/data/import_historical.py; 38 окон рассчитаны |
| ~~HT-01b~~ | ~~Вставить 26 окон (Q4 2024 + Q1 2025) в HISTORICAL_WINDOWS~~ | ✅ Готово | 41 окно; E[λ]=1.338 т/ч (было 1.509) |
| ~~CHART-01a~~ | ~~Backend: signal_history таблица + логирование + GET endpoint~~ | ✅ Готово | p_model vs p_market во времени |
| ~~CHART-01b~~ | ~~Frontend: LineChart p_model vs p_market в AnalysisPanel~~ | ✅ Готово | визуализация точности модели |
| ~~CALIB-01~~ | ~~tweets_so_far в paper_trades + calibration_report.py~~ | ✅ Готово | 251 тест ✅; ratio = tweets_so_far / midpoint(actual_bracket) |
| ~~CALIB-02~~ | ~~xtracker_ratio.py — 14 сэмплов апр-май 2026~~ | ✅ Готово | median ratio=1.073 → CORRECTION=0.932 |
| ~~FIX-01~~ | ~~XTracker correction factor 0.932 в count_signals.py~~ | ✅ Готово | 261 тест ✅; raw/corrected в API ответе |
| ~~DATA-03~~ | ~~Пересмотреть XTRACKER_CORRECTION=0.932 (DATA-02 показал raw точнее)~~ | ✅ Готово | Live-путь подтверждён как no-op: `TWEET_COUNT_CORRECTION=1.0`, `apply_count_correction(100)==100`; 0.932 оставлен только в held-out скрипте `verify_count_semantics.py` |
| ~~DATA-09~~ | ~~Диагностика API-count vs официальный Post Counter~~ | ✅ Готово | 14/14 окон: `stats.total == len(/posts)`; reply metadata в payload отсутствуют |
| ~~DATA-10~~ | ~~Убрать плоский коэффициент 0.932 из live-пайплайна~~ | ✅ Готово | единый source of truth в `xtracker_count.py`, default correction=1.0 |
| ~~BUG-09~~ | ~~Weekly markets June 2+ не появляются — убрать active=true из Gamma discovery~~ | ✅ Готово | `active=true` убран; fallback `series_slug=elon-tweets`; live Gamma вернул June 2+ |
| ~~BUG-10~~ | ~~Closed sub-brackets и CLOB depth для Elon tweet markets~~ | ✅ Готово | Series primary; closed/acceptingOrders read-only; CLOB book gates; 316 backend tests ✅; TS чистый |
| DEPLOY-01 | Docker Compose + Cloudflare Tunnel (хост найден) | 🟡 Средний | Продакшн |

---

## 5. Ключевые технические решения

| Дата | Решение | Причина |
|------|---------|---------|
| 2026-04-26 | Стек: React + FastAPI | ML-friendly бэкенд + реактивный фронтенд |
| 2026-04-30 | Пивот: Sonnet → не в основном пайплайне | Счётная модель не требует LLM |
| 2026-05-07 | **Пивот: сентимент BF → Gamma-Poisson tweet count** | Сигнал наблюдаем напрямую; модель не требует суждения о намерении |
| 2026-05-07 | Цель: только tweet-count bracket markets | Наибольшая информационная асимметрия при известном live count |
| 2026-05-09 | Vite proxy вместо прямых CORS-запросов | Убирает CORS-проблемы; cleanер архитектура |
| 2026-05-09 | limit=200 для musk_only markets | 164 рынка не влезали в старый лимит 50 |
| 2026-05-09 | token_id: json.loads(clobTokenIds) | clobTokenIds была JSON-строкой, не списком |
| 2026-05-09 | asyncio.gather для 35 XTracker slug-запросов | Снизил latency с ~350s до ~3s |
| 2026-05-30 | Gamma discovery: `active=true` → `closed=false` + series fallback | Tag search не возвращал tweet-count events; `elon-tweets` series вернул 3 open events |

---

## 6. Запуск (dev)

```bash
# Бэкенд
cd "Prediction system for Polymarket"
python3 -m uvicorn backend.main:app --reload --port 8000

# Фронтенд
cd frontend
npm run dev          # http://localhost:5173
```

### Переменные окружения (.env в корне проекта)
```
ANTHROPIC_API_KEY=sk-ant-...   # нужен только для legacy /estimates
BACKEND_HOST=127.0.0.1
BACKEND_PORT=8000
LOG_LEVEL=INFO
```

---

## 7. Метрики прогресса

| Метрика | Цель | Текущее |
|---------|------|---------|
| Окон в historical_rates.py | ≥ 20 | 58 clean + 10 excluded metadata ✅ |
| Разрешённых BUY-решений | ≥ 50 (для Brier α) | 0 (начало) |
| Brier score (BT-06, held-out) | ≤ 0.20 normalized/bracket | **0.0409 / 0.0442 / 0.0500 ✅** на 25/50/75%; overall 0.0450 |
| Replay PnL (BT-06 default) | > 0 после fee/spread/delay | **INSUFFICIENT_EXECUTION_DATA ⚠️**: current fixture has CLOB midpoint history only, no explicit historical bid/ask |
| Процент побед на replay trades | ≥ 55% | **INSUFFICIENT_EXECUTION_DATA ⚠️**: 0 executable historical trades without bid/ask |
| Alpha test | `p_final` beats `p_market` on tradable subset | **NO-ALPHA ⚠️**: Brier_market=0.038889, Brier_final=0.043999; actionable realized edge=-0.0018 |
| Policy grid OOS proof | PnL CI lower > 0 and `p_final` beats `p_market` | **INSUFFICIENT_EXECUTION_DATA ⚠️**: no historical bid/ask-backed executable trades |
| % active событий с signal NONE | < 40% | TBD (бага в XTracker) |
| XTracker / Post Counter parity | 1.0 (точность) | **1.00 ✅** (14/14 resolved окон в DATA-09) |

---

## 8. Риски

| Риск | Вероятность | Митигация |
|------|-------------|-----------|
| Gamma tag search не возвращает tweet-count events | Средняя | `series_slug=elon-tweets` fallback включён |
| XTracker geo-blocking | Средняя | Gamma/series discovery — основной путь; XTracker — дополнение |
| XTracker считает посты иначе чем Polymarket | Низкая | DATA-09: `len(/posts)` совпадает с официальным Post Counter; мониторинг еженедельно |
| Периоды с аномальной активностью Маска | Высокая | ANOMALY-метка в historical_rates.py; prior учитывает дисперсию |
| Медленный XTracker count (>15s) | Низкая | Кеш с TTL; fallback на prior-прогноз |
| Polymarket меняет структуру bracket-вопросов | Низкая | Регексы в _parse_bracket() покрывают форматы 2025-2026 |

## 9. Remaining Challenges (для edge на tweet-count рынках)

| Вызов | Почему важно | Что уже сделано | Следующий шаг |
|-------|--------------|-----------------|---------------|
| Исполнимость edge (spread/depth/liquidity) | Модельный edge может исчезать в стакане | В `POST /api/count-signals` добавлены `tradeability`-гейты | Протянуть L2-depth из CLOB в count-signal path и откалибровать пороги на фактических fill-логах |
| Manual execution delay | Задержка между сигналом и входом съедает EV | Replay уже учитывает fees/spread | Добавить явный delay-penalty в live сигнал и логировать quote-to-fill latency |
| Калибровка profit, а не только Brier | Хороший Brier не гарантирует PnL | Brier/replay отчёты есть | После ≥50 resolved BUY обновлять EV/edge thresholds по live PnL |
