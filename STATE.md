# STATE.md — Текущее состояние проекта

## Мета
- Последнее обновление: 2026-06-05 (Gemini Manager workflow + task-based commit policy)
- Владелец: Максым
- Текущая фаза: **Активная торговля / Режим B**

---

## 1. Текущая цель

Система работает в Режиме B. Последний блок работ закрыл paper trading cleanup, historical import, расширение prior data, chart history, bracket-level tradability и CLOB book gates. Текущий фокус:
- ✅ **ACC-01/02/03**: Activity profile + α₀/β₀ лог + h_eff в live предсказаниях
- ✅ **HT-01**: Kaggle CSV importer + 2024 Q4 / 2025 Q1 окна в `HISTORICAL_WINDOWS`
- ✅ **CALIB-03**: `historical_rates.py` очищен до 58 независимых окон (+10 excluded metadata); live `load_model()` на 2026-06-05 даёт α₀=6.4137 β₀=4.5933 E[λ]=1.3963
- ✅ **CHART-01a/b**: `signal_history` backend + LineChart p_model vs p_market
- ✅ **BUG-09**: Gamma discovery больше не зависит от `active=true`; fallback на `series_slug=elon-tweets`
- ✅ **BUG-10**: `elon-tweets` series primary discovery, bracket-level read-only status, CLOB book/depth gates in `/api/count-signals`
- 🔴 **BT-06 #78**: перепрогнать honest walk-forward replay после count fixes
- 🔴 **ALPHA-02 #70**: проверить alpha by window phase на реальной фикстуре
- 🟡 **CALIB-04 #79**: решение Gemini по prior/calibration, если replay/alpha требует математики
- 🔜 **SCHED-01 #71**: непрерывный live-paper scheduler после evidence path или по явному выбору forward-data
- 🤖 **AI workflow**: Gemini Gem "Polymarket Manager" формирует Codex-тикеты; Codex реализует, валидирует, обновляет контекст и делает task commit после зелёной проверки, если тикет разрешает.
- Ветка разработки: `feature/accuracy-improvements`

---

## 2. Снапшот статуса

| Слой | Статус | Примечания |
|------|--------|-----------|
| Gamma-Poisson модель | ✅ Обновлено | 58 независимых окон; live fit α₀=6.4137 β₀=4.5933 E[λ]=1.3963 твит/эфф-час — параметры логируются при старте |
| XTracker tweet count | ✅ Исправлено | DATA-09 подтвердил `len(/posts) == Post Counter` на resolved окнах; default correction=1.0 |
| Activity profile | ✅ Обновлено | EMA blend η=0.15 из 781 постов; mean=1.0 min=0.067 max=1.798 |
| Fees, Kelly, EV, Gamma | ✅ Готово | Все модули реализованы и протестированы |
| POST /api/count-signals | ✅ Готово | Полный пайплайн: count → p_model → signal |
| GET /api/markets | ✅ Исправлено | Gamma `series_slug=elon-tweets` primary; live check 2026-06-03: 3 events / 78 brackets / 7 read-only |
| POST /api/decisions | ✅ Исправлено | BUY/SKIP → DuckDB; p_market=null блокирует лог; summary возвращает записи |
| Фронтенд: EventPicker | ✅ Готово | Периоды + фильтр 2d/7d/8d/monthly |
| Фронтенд: BracketTable | ✅ Готово | p_model, edge, Kelly, direction |
| Фронтенд: LiveCountBar | ✅ Готово | Прогресс + CI + time bar |
| Фронтенд: AnalysisPanel | ✅ Готово | Probability bars + Recharts + BUY/SKIP |
| Paper Trading | ✅ Готово | DuckDB + API + Dashboard + Paper BUY кнопка |
| Adams Gap | ⚠️ Реализован | Не подключён (нет volume feed) |
| CLOB book gates | ✅ Подключено | `/api/count-signals` blocks book unavailable/thin/high-slippage signals without order execution |
| Brier α-коррекция | ⚠️ Структурно готово | Ждёт ≥ 50 разрешённых BUY |
| Backtesting | ⚠️ Верифицировано честным replay | 13 markets; normalized Brier 0.0343–0.0394; replay PnL -$115.68; старые ROI +400% claims сняты |
| historical_rates.py helper | ✅ Готово | 58 clean prior windows + 10 excluded metadata; add_resolved_market() + validation tests |
| Signal history chart | ✅ Готово | `GET /api/signal-history` + LineChart p_model vs p_market |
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
| BT-06 | Honest walk-forward replay после count fixes | 🔴 Высокий | Проверить, убрал ли count fix отрицательный PnL |
| ALPHA-02 | Стратифицированный alpha-test по фазе окна на реальной фикстуре | 🔴 Высокий | Go/no-go для торговой идеи |
| CALIB-04 | Gemini prior/calibration decision | 🟡 Средний | Нельзя менять математику без вердикта |
| SCHED-01 | Непрерывный live-paper scheduler | 🔴 Высокий | Накопление forward evidence; после BT/ALPHA или по явному выбору |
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
| Brier score (backtest, held-out) | ≤ 0.20 normalized/bracket | **0.0343–0.0394 ✅** на 25/50/75% |
| Replay PnL (backtest) | > 0 после fee/spread/delay | **-$115.68 ⚠️** |
| Процент побед на replay BUY | ≥ 58% | **1/13 ⚠️** |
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
