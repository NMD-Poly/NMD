# Группа 1 — Корректность: тикеты (#80, #61, #79)

> Historical ticket snapshot. Use Linear plus current `AI_CONTEXT.md` and
> `STATE.md` for live priority/status; old Task Master references below are
> preserved only as historical labels. Current verified facts moved on after
> this snapshot: live XTracker correction is `1.0`, the current fitted prior is
> in `AI_CONTEXT.md`, BT-06/ALPHA-02 local evidence is `NO-ALPHA`, and CALIB-04
> remains a Gemini/math decision.

Порядок: **#80 → #61 (быстрая проверка) → #79 (Gemini)**. Делать до Группы 2 — иначе alpha-тест/backtest считаются на неверных данных.

---

## #80 — BUG-10: месячные «All of May» трейды воидятся ($0) вместо резолва

> ⚠️ Фикс УЖЕ начат в незакоммиченном дифе другой сессии (`polymarket.py` + `paper_trades.py`). Задача — **доревьюить, проверить и закоммитить**, НЕ переписывать с нуля.

```
tm set-status --id=80 --status=in-progress

ЗАДАЧА: Довести до конца in-flight фикс резолва месячных paper-трейдов и убедиться, что они резолвятся, а не воидятся.
ФАЙЛ: backend/data/polymarket.py, backend/routes/paper_trades.py  (уже изменены — не закоммичены)
КОНТЕКСТ:
- Корень: месячные трейды хранят market_id как 0x-conditionId. Старый fetch_market_by_id брал results[0] при limit=1 → мог не совпасть/вернуть None → void по close_date (resolved_yes=NULL, pnl=0, ставка возвращена; paper_trades.py ~432-501).
- Уже в дифе: fetch_market_by_id тянет limit=100 и матчит по нормализованному conditionId; _parse_period_end_date понимает "All of May 2026" (последний день месяца).
- Факт мая 2026 ≈ 829 твитов → брекет 800-839 должен резолвнуться YES; YES-ставка @31¢ выигрывает (сейчас показывает $0).
ОГРАНИЧЕНИЯ:
- Сверить, что диф не конфликтует с другими правками в этих файлах; не трогать backend/engine/*.py.
- Read-only к Polymarket; никакого размещения ордеров.
- Не менять формулу pnl (_calculate_pnl) и инварианты.
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: после auto-resolve трейды "All of May 2026" получают resolved_yes ∈ {True,False} и реальный pnl (брекет 800-839 → YES-выигрыш), voided_count по ним = 0.
ТЕСТ:
- Регресс-юнит в backend/tests/unit/test_polymarket.py: Gamma вернул несколько market rows → fetch_market_by_id выбирает строку с совпадающим conditionId (а не первую).
- Ручной прогон auto-resolve на текущей БД: SELECT period_label, resolved_yes, pnl FROM paper_trades WHERE period_label='All of May 2026' → resolved_yes не NULL.
- pytest зелёный.
КОММИТ: после зелёных тестов — git add -A && git commit -m "BUG-10: resolve monthly tweet markets by conditionId (fix premature void)"

tm set-status --id=80 --status=done
```

---

## #61 — DATA-03: подтвердить снятие XTRACKER_CORRECTION=0.932 и закрыть

> Скорее всего уже закрыт по сути коммитом `9574707` (#77/DATA-10). Задача — верифицировать, не переоткрывать работу.

```
tm set-status --id=61 --status=in-progress

ЗАДАЧА: Подтвердить, что живой пайплайн не применяет множитель 0.932, и закрыть тикет (или удалить мёртвые ссылки).
ФАЙЛ: backend/data/xtracker_count.py, backend/routes/count_signals.py  (проверка, правок может не быть)
КОНТЕКСТ:
- backend/data/xtracker_count.py:19 → TWEET_COUNT_CORRECTION = 1.0 (коррекция = no-op).
- count_signals.py:398 → tweets_so_far = apply_count_correction(raw_count) с дефолтом 1.0.
- verify_count_semantics.py (скрипт) держит CORRECTION_CANDIDATES=(1.0, 0.932) только для held-out проверки — это ок, оставить.
ОГРАНИЧЕНИЯ:
- Если 1.0 уже эффективен — НЕ менять код, только закрыть таск.
- Если где-то 0.932 всё ещё применяется в live-пути — убрать (схлопнуть до raw count), engine не трогать.
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: подтверждено, что live count == raw count; в STATE.md §4 #61 помечен done.
ТЕСТ: python3 -c "from backend.data.xtracker_count import apply_count_correction as f; assert f(100)==100; print('ok')"; существующие тесты зелёные.
КОММИТ: только если были правки кода — git add -A && git commit -m "DATA-03: confirm XTracker correction collapsed to 1.0"

tm set-status --id=61 --status=done
```

---

## #79 — CALIB-04: перекалибровка prior α0/β0  →  **[Gemini, НЕ Codex]**

> Формульный таск. По `GEM_PROMPT.md` / `WORKFLOW.md` изменения математического ядра — только через Gemini Gem. Ниже — бриф для вставки в Gem (вместе с загруженными `AI_CONTEXT.md`, `SYSTEM_DESCRIPTION_FOR_GEMINI.md`, `CONTEXT.md`, `STATE.md`, `STRATEGY.md`). Codex код НЕ пишет, пока Gemini не утвердит формулу/числа.

```
БРИФ ДЛЯ GEMINI (Gem: Polymarket Architect)

ВОПРОС: Prior Gamma(α0=5.208, β0=3.861), E[λ]=1.349 твит/эфф-час, систематически
завышает будущую часть окна. Проекция ~227 твит/нед и ~1004 за 31 день против
факта мая 2026: ~187 твит/нед и ~829 за месяц (~20% завышение).

ДАНО:
- Fit: recency-weighted method-of-moments по 58 независимым окнам
  (backend/data/historical_rates.py, load_model, tau_days=45).
- Окна — смесь exact (kaggle/xtracker) и interval-censored (resolved-брекеты, midpoint).
- Режим сменился: DOGE-era burst (2025 Q1, до 750+/нед) → текущая норма ~150-200/нед.

ТРЕБУЕТСЯ ОТ GEMINI (только математика, без кода):
1. Причина завышения: тяжёлый вклад старых high-activity окон? Слишком большой tau?
   Midpoint-смещение interval-censored окон? Method-of-moments vs MLE на censored data?
2. Рекомендация: новые α0/β0 ИЛИ изменённый tau_days ИЛИ смена схемы взвешивания/фита,
   чтобы E[будущей λ] совпадала с текущим режимом (~187/нед), без переобучения на майском шуме.
3. Как удержать инвариант 0 ≤ P_model ≤ 1 и не сломать NegBin-CDF брекета.
4. Метрика приёмки: на каком held-out наборе и по какому Brier подтверждать улучшение.

ВЫХОД GEMINI: конкретные числа/формула + критерий валидации. После утверждения —
отдельный Codex-тикет на правку historical_rates.py строго по решению Gemini.
```

(Этот таск НЕ закрывается коммитом Codex. Закрывать `tm set-status --id=79 --status=done` только после применения утверждённой Gemini правки отдельным тикетом.)
# Historical Ticket Snapshot

> Historical snapshot generated before the 2026-06-05 AI context cleanup. Use
> Linear plus current `AI_CONTEXT.md` and `STATE.md` for live priority/status.
> Task Master references in this file are historical labels only.
