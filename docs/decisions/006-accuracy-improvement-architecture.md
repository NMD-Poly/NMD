# ADR-006: Accuracy Improvement Architecture

**Status:** Superseded historical reference
**Date:** 2026-05-13
**Deciders:** Максым (владелец)
**Ветка:** `feature/accuracy-improvements`

> Superseded by later BT-06 / ALPHA-02 / policy-grid evidence. The current
> evidence status is `NO-ALPHA`, the live fitted prior is
> `alpha=6.4137 beta=4.5933`, and policy defaults are tested but not
> OOS-validated. Keep this ADR for design history; do not use its old positive
> backtest framing as current justification.

---

## Context

Система в Mode B работает и даёт backtest Brier 0.0161–0.0748 на ключевых elapsed checkpoints, positive-edge hit rate 64.4%. Это выше цели (≤ 0.20 Brier). Следующая цель — повысить точность p_model чтобы захватывать больше edge на рынках и увеличить прибыльность.

Основная проблема на момент ADR: prior (α₀, β₀) в GammaPoissonModel был откалиброван вручную на 10 разрешённых рынках. После HT-01 prior calibration расширен до 41 исторического окна; Activity profile также откалиброван из данных.

Второй вопрос: нужен ли Hawkes Process, чтобы моделировать burst-поведение Маска (он часто твитит кластерами)?

---

## Decision

**Трёхэтапный roadmap точности:**

1. **Фундамент данных (сейчас)** — собрать 20+ исторических точек, переоткалибровать prior из MLE
2. **Уточнение activity profile** — fitted hourly weights из реальных данных вместо предположений
3. **Hawkes Process (после ≥30 точек)** — добавить burst-modeling как второй сигнал, не замена основной модели

---

## Options Considered

### Option A: Recalibrate Gamma-Poisson (рекомендуется — текущий этап)

| Dimension | Assessment |
|-----------|------------|
| Complexity | Low |
| Data required | ≥ 20 resolved markets |
| Time to implement | 2–3 дня |
| Risk | Low |
| Expected Brier improvement | 15–30% |

**Что делать:**
- HT-01: скрипт для извлечения исторических tweet counts через XTracker за закрытые периоды
- ACC-01: MLE-фит α₀/β₀ из `historical_rates.py` вместо hardcoded prior
- ACC-02: откалибровать `activity_profile.py` из агрегированных данных Маска за 2025–2026

**Плюсы:**
- Не меняет архитектуру — только данные и параметры
- Немедленно улучшает все существующие estimates
- Проверяется через backtest (уже настроен)

**Минусы:**
- Ограничена выразительной силой Gamma-Poisson (статичная rate)
- Не моделирует burst-эффект

---

### Option B: Hawkes Process для burst modeling

| Dimension | Assessment |
|-----------|------------|
| Complexity | High |
| Data required | ≥ 30–50 точек с timestamps |
| Time to implement | 1–2 недели |
| Risk | Medium (overfitting при мало данных) |
| Expected Brier improvement | Высокий потенциал для коротких окон (2d) |

**Суть:** Hawkes Process — самовозбуждающийся пуассоновский процесс. Когда Маск твитнул сейчас, вероятность следующего твита в ближайший час возрастает. Это известный паттерн (burst behavior).

```
λ(t) = μ + Σ α·exp(-β·(t - tᵢ))
```

Где: μ — базовая rate, α — возбуждение от каждого предыдущего твита, β — decay rate.

**Плюсы:**
- Более точно для 2-дневных периодов с частичными данными
- Моделирует реальное поведение пользователей соцсетей

**Минусы:**
- Нужны timestamp'ы отдельных твитов (XTracker отдаёт только count)
- Требует fit на достаточном количестве периодов
- Добавляет сложность в production pipeline

---

### Option C: Ensemble — Gamma-Poisson + Hawkes + Microstructure

| Dimension | Assessment |
|-----------|------------|
| Complexity | Very High |
| Data required | ≥ 50+ точек |
| Time to implement | 3–4 недели |
| Risk | High (premature with 10 data points) |
| Expected Brier improvement | Максимальный в теории |

**Суть:** p_final = w₁·p_gamma_poisson + w₂·p_hawkes + w₃·p_market_adjusted

Adams Gap (уже реализован в `anomaly.py`) подключается как risk filter.

**Вывод:** Преждевременно. Нельзя правильно откалибровать веса на 10 точках. Этот вариант актуален после ≥ 50 разрешённых BUY-решений.

---

## Trade-off Analysis

```
Сейчас: 10 точек → только Option A имеет смысл
20–30 точек → добавить Hawkes для 2d-окон
50+ точек → ensemble с Brier-α коррекцией
```

Ключевой инсайт: **лучший следующий шаг — данные, не алгоритм.** С 10 точками любой более сложный алгоритм переобучится. Gamma-Poisson с хорошим prior на 20+ точках переиграет Hawkes Process на 10 точках.

---

## Implementation Plan

### Этап 1 — Данные (Фаза HT + ACC) — СЕЙЧАС

```
ЗАДАЧА: Скрипт исторических tweet counts
ФАЙЛ: backend/data/historical_tweet_collector.py
КОНТЕКСТ: Использует xtracker_count.py для запроса count за закрытые периоды
ОГРАНИЧЕНИЯ:
- Брать только разрешённые рынки из historical_rates.py
- Сохранять в DuckDB таблицу historical_counts
- Rate limit: 1 запрос / 2 сек к XTracker
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: 20+ записей с actual_count и period
ТЕСТ: python -m backend.data.historical_tweet_collector --dry-run
```

```
ЗАДАЧА: MLE-фит α₀/β₀ из исторических данных
ФАЙЛ: backend/engine/prior_calibration.py
КОНТЕКСТ: fit_gamma_prior(rates: list[float]) → (α₀, β₀) через scipy.optimize или момент-матчинг
ОГРАНИЧЕНИЯ:
- Не менять STRATEGY.md и rate_model.py без явного разрешения
- Добавить как отдельный утилитарный скрипт, не в основной pipeline
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: (α₀, β₀) готовы для вставки в GammaPoissonModel
ТЕСТ: python -m backend.engine.prior_calibration --validate
```

### Этап 2 — Activity Profile Calibration

```
ЗАДАЧА: Откалибровать часовые веса из агрегированных данных
ФАЙЛ: backend/engine/activity_profile_fit.py
КОНТЕКСТ: activity_profile.py сейчас имеет hardcoded UTC-веса; нужны fitted веса из tweet timestamps
ОГРАНИЧЕНИЯ:
- Output — JSON с 24 hourly weights нормализованными к 1.0
- Не менять текущий activity_profile.py — добавить as an update path
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: Новые веса снижают prediction error для частичных периодов
ТЕСТ: Сравнить backtest Brier до/после на те же 10 разрешённых рынков
```

### Этап 3 — Hawkes Process (после 30+ данных точек)

```
ЗАДАЧА: HawkesRateModel как альтернативный estimator
ФАЙЛ: backend/engine/hawkes_model.py
КОНТЕКСТ: Параллельно GammaPoissonModel; нужны timestamp'ы твитов за период (не только count)
ОГРАНИЧЕНИЯ:
- Не заменять GammaPoissonModel — добавить как опциональный сигнал
- hawkes_model.py должна иметь ту же сигнатуру: estimate(count_so_far, hours_elapsed, total_hours) → (p, ci_low, ci_high)
- Зависит от данных: если timestamps недоступны через XTracker — пропустить
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: p_hawkes как дополнительное поле в CountSignalResponse
ТЕСТ: pytest backend/tests/unit/test_hawkes_model.py
```

---

## Consequences

Что становится проще:
- Более точный prior → лучший edge на рынках с малым количеством твитов в период
- Calibrated activity profile → точнее для частичных периодов (2d-окна особенно)
- Данные в DuckDB → основа для Brier α-коррекции (RISK-02)

Что становится сложнее:
- HT-01 требует ручного запуска скрипта + верификации данных
- Hawkes Process требует timestamp API от XTracker — под вопросом доступность

Что нужно пересмотреть позже:
- Если XTracker не отдаёт timestamps → Hawkes не реализуем; оставаться на откалиброванном Gamma-Poisson
- При ≥ 50 BUY → включить Adams Gap + Brier α-correction (уже реализованы)

---

## Action Items

1. [x] **HT-01** — CSV importer + 41 historical windows in `historical_rates.py`
2. [x] **ACC-01/02** — α₀/β₀ логируются из fitted `GammaPoissonModel`
3. [x] **ACC-02 profile work** — fitted activity profile scripts committed
4. [x] Backtest command runs; latest headline is recorded in `STATE.md`
5. [ ] После 30+ точек — проверить доступность timestamp API в XTracker → решить по Hawkes
