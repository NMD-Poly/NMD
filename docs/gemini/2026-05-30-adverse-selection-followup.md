# Gemini follow-up: τ не помог, проблема в отборе сделок (adverse selection)

> Historical Gemini follow-up snapshot. It preserves the 2026-05-30 adverse
> selection diagnosis for audit history only. Current code uses `p_final`, live
> XTracker correction `1.0`, and the latest local alpha evidence remains
> `NO-ALPHA`.

> Продолжение запроса `2026-05-30-regime-prior-question.md`. Вставить в Gem Polymarket Architect.

## Что сделали по твоим рекомендациям

MODEL-01 (recency-weighted MoM prior, τ=45) и MODEL-02 (linear pooling p_final) внедрены.
Honest backtest PnL улучшился −115.68 → −50.07, но **остался отрицательным** (твой обязательный
критерий Net PnL > 0 не выполнен). Улучшение дал MODEL-02 (shrinkage), не prior.

## Свип τ (walk-forward, 13 рынков, leave-one-out)

| τ (дней) | net PnL | norm Brier | ECE | hit rate | trades |
|---|---|---|---|---|---|
| 7  | −84.23 | 0.0361 | 0.0337 | 7.7% | 13 |
| 14 | −98.61 | 0.0348 | 0.0249 | 0.0% | 13 |
| 21 | −98.98 | 0.0335 | 0.0216 | 0.0% | 13 |
| 30 | −55.92 | 0.0330 | 0.0214 | 7.7% | 13 |
| 45 | −76.03 | 0.0327 | 0.0189 | 7.7% | 13 |

E[λ](τ): τ=7→0.95, τ=14→1.13, τ=30→1.31, τ=45→1.40 (твит/эфф-час).
**Ни один τ не даёт PnL>0; зависимость немонотонна. τ — не рычаг.**

## Детализация 13 сделок (всё, что прошло гейт)

Все 13 — направление YES. Выиграла 1 из 13 (hit 8%) при средней «уверенности» модели в своей
ставке 25%. Примеры (bracket, p_model, p_market, entry, outcome):
- 260-279: p_model 0.47, p_market 0.21, entry 0.24 → NO (−22.0)
- 360-379: p_model 0.18, p_market 0.02, entry 0.02 → NO
- 80-99:   p_model 0.19, p_market 0.00, entry 0.01 → NO
- 160-179: p_model 0.37, p_market 0.17, entry 0.18 → YES (+42.1) — единственная победа
Входные цены 0.01-0.24 — лонгшоты; рынок прайсит их низко и оказывается прав.

## Парадокс и гипотеза (прошу подтвердить)

Агрегатная калибровка отличная (Brier 0.033, ECE 0.019) — по ВСЕМ брекетам модель хороша.
Но гейт торгует только подмножество с максимальным `p_model − p_market`, а это ровно те брекеты,
где модель переоценивает относительно (правого) рынка. Итог: хорошая агрегатная калибровка +
~0% hit rate на торгуемом подмножестве.

Гипотеза: **adverse selection + longshot bias встроены в само правило отбора** («max edge vs
market» = «max ошибка модели»). Поэтому никакой уровень prior (τ) не спасает: модель всегда
найдёт брекет, где она завышает вероятность относительно рынка, и именно его поставит.

## Вопросы к тебе

1. Подтверди/опровергни: это adverse selection, и хорошая-агрегатная-калибровка-при-плохом-
   торгуемом-подмножестве — её сигнатура?
2. Как чинить ПРАВИЛО ОТБОРА (не prior)? Оцени варианты:
   - пол на цену: не торговать YES при p_market < p_floor (напр. 0.15) — отсечь лонгшот-ловушки;
   - кап на отклонение: |p_final − p_market| ≤ δ — ограничить агрессию против рынка;
   - calibrated-edge gating: торговать только после доказанной калибровки именно ТОРГУЕМОГО
     подмножества (а не агрегата);
   - комбинация.
3. Сколько сделок N минимально нужно, чтобы оценка матожидания была значимой? (сейчас 13/1 победа)
4. Есть ли принципиальный тест «имеет ли модель ВООБЩЕ эксплуатируемое преимущество над этим
   рынком», который стоит прогнать до любой дальнейшей оптимизации?

Код не пиши — нужна математика/критерии. Реализация — Codex.

## Файлы для Gem (в дополнение к уже загруженным)
- этот файл
- `backend/tests/backtest/backtest_count_signals.py` (логика отбора `_best_trade_for_checkpoint`, replay PnL)
- ранее загруженные: `STRATEGY.md`, `rate_model.py`, `historical_rates.py`, первый запрос
# Historical Gemini Follow-Up Snapshot

> Historical snapshot from 2026-05-30. Use `AI_CONTEXT.md` and
> `SYSTEM_DESCRIPTION_FOR_GEMINI.md` for current live prior, p_final pooling,
> and task priority. This file is kept as audit history.
