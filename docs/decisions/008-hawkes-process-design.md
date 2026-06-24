# Hawkes Process System Design (HAWK-01)

**Status:** Deferred design reference; implementation not started
**Date:** 2026-05-13
**Branch:** `feature/accuracy-improvements`
**Prerequisite:** HT-01 and ACC-01/02 are complete; next blocker is deciding whether Hawkes improves held-out Brier enough to justify production complexity.

> Current docs/code sync note (2026-06-07): do not implement Hawkes from this
> design alone. Current local evidence is `NO-ALPHA`, and CALIB-04/Gemini should
> decide whether to change prior/pooling or test Hawkes as a challenger.

---

## 1. Key Discovery

`fetch_tweet_details()` в `backend/data/xtracker_count.py` **уже возвращает полные объекты постов**,
включая поля `created_at` / `createdAt` / `timestamp` / `date`.

Timestamps не нужно добывать отдельно — разблокировано.

---

## 2. Why Hawkes Process on Top of Gamma-Poisson

Gamma-Poisson отвечает на вопрос: *«при среднем темпе Маска, какова вероятность брекета?»*

Hawkes отвечает на вопрос: *«Маск прямо сейчас в активной сессии — сколько твитов ждать в ближайшие часы?»*

```
Gamma-Poisson: λ = (α + k_total) / (β + h_elapsed)   — статичная posterior rate
Hawkes:        λ(t) = μ + Σᵢ α·exp(-β·(t - tᵢ))     — динамически зависит от recency
```

Пример, где Hawkes лучше:
- 2-дневное окно, прошло 4 часа
- Маск написал 8 твитов ЗА ПОСЛЕДНИЕ 30 МИНУТ
- Gamma-Poisson: видит rate 2 твита/ч → 40% на брекет 40-65
- Hawkes: видит burst → λ(t) ≈ 4.8 твита/ч → 65% на брекет 40-65

---

## 3. Mathematical Foundation

### Intensity function

```
λ(t) = μ + Σᵢ α · exp(−β · (t − τᵢ))
```

Все величины в **effective-hours** (через `activity_profile.effective_hours()`):
- `μ` — фоновая rate (твиты/effective-hour в отсутствие недавней активности)
- `α` — возбуждение от одного твита
- `β` — скорость затухания (1/β = временно́й масштаб памяти)
- `τᵢ` — effective-hour timestamp каждого наблюдённого твита

### Expected remaining tweets (аналитически)

```
E[N(t_now → t_end)] = μ · T_rem
                     + Σᵢ (α/β) · exp(−β · (t_now − τᵢ)) · (1 − exp(−β · T_rem))
```

где `T_rem = eff_end − eff_now`.

### Bracket probability

Аппроксимируем N_remaining ~ NegBin(μ̂, overdispersion) где:
- `mean = E[N_remaining]` — из формулы выше
- `overdispersion` берём из posterior Gamma-Poisson (β_posterior / (α_posterior - 1))

Это сохраняет совместимость с существующим `_negbin_cdf()`.

### Default parameters (до MLE-фита)

Из литературы по Twitter/социальные сети Hawkes процессам:

| Параметр | Значение | Интерпретация |
|----------|----------|---------------|
| `μ` | 0.8 | ~0.8 твита/effective-hour фоново |
| `α` | 0.6 | каждый твит добавляет 0.6 к rate |
| `β` | 3.0 | half-life ≈ 0.23 effective-часа (~14 мин реального времени) |
| `α/β` | 0.2 | branching ratio: каждый твит порождает 0.2 follow-on |

Условие устойчивости процесса: `α/β < 1` (иначе взрыв). Проверять при фите.

### MLE fitting (после ≥ 15 последовательностей)

Log-likelihood Hawkes process:
```
log L(μ, α, β) = −∫₀ᵀ λ(t)dt + Σᵢ log λ(τᵢ)
```

Интеграл:
```
∫₀ᵀ λ(t)dt = μ·T + (α/β) · Σᵢ (1 − exp(−β·(T − τᵢ)))
```

Оптимизация через `scipy.optimize.minimize(method='L-BFGS-B')` с ограничениями
μ > 0, α > 0, β > 0, α/β < 0.95.

---

## 4. Data Flow

```
POST /api/count-signals (запрос с market data)
    │
    ├─→ fetch_tweet_count()        ← уже есть, возвращает int
    │
    └─→ fetch_tweet_details()      ← уже есть, возвращает list[dict]
            │
            ▼
        parse_timestamps(posts)     ← новая функция в hawkes_model.py
            │
            ▼
        HawkesModel.estimate(
            timestamps,
            period_start,
            now,
            period_end,
            bracket_min,
            bracket_max,
            tweets_so_far
        )
            │
            ▼
        HawkesResult(
            p_hawkes,
            lambda_now,
            expected_remaining_hawkes,
            burst_score        ← λ(t_now) / μ  (>1 = в burst, <1 = тихо)
        )
```

---

## 5. Component Map

```
backend/
├── engine/
│   ├── hawkes_model.py          ← НОВЫЙ (основная реализация)
│   ├── rate_model.py            ← БЕЗ ИЗМЕНЕНИЙ
│   └── tweet_count.py           ← добавить опциональный hawkes вызов
├── models/
│   └── schemas.py               ← добавить опциональные Hawkes поля
└── routes/
    └── count_signals.py         ← вызвать hawkes, если timestamps доступны
```

---

## 6. `hawkes_model.py` — публичный интерфейс

```python
@dataclass
class HawkesParams:
    mu: float   = 0.8   # background rate (eff-hr⁻¹)
    alpha: float = 0.6  # excitation amplitude
    beta: float  = 3.0  # decay rate (eff-hr⁻¹)

    def branching_ratio(self) -> float:
        return self.alpha / self.beta  # должно быть < 1


@dataclass
class HawkesResult:
    p_hawkes:              float         # P(count ∈ bracket)
    lambda_now:            float         # λ(t_now) в eff-hr⁻¹
    burst_score:           float         # λ(t_now) / μ  (1.0 = нейтрально)
    expected_remaining:    float         # E[N_remaining] по Hawkes
    confidence:            str           # "high" | "low" (low = < 5 твитов для фита)


class HawkesModel:
    def __init__(self, params: HawkesParams | None = None): ...

    def parse_timestamps(
        self,
        posts: list[dict],
        period_start: datetime,
        period_end: datetime
    ) -> list[float]:
        """
        Извлечь effective-hour timestamps из raw XTracker posts.
        Применить _is_countable_post() фильтр.
        Конвертировать каждый timestamp в effective-hours от period_start.
        Вернуть sorted list[float].
        """
        ...

    def lambda_at(self, t_eff: float, timestamps: list[float]) -> float:
        """λ(t_eff) по формуле интенсивности."""
        ...

    def expected_remaining(
        self,
        timestamps: list[float],
        t_now_eff: float,
        t_end_eff: float,
    ) -> float:
        """E[N(t_now → t_end)] аналитически."""
        ...

    def bracket_probability(
        self,
        tweets_so_far: int,
        timestamps: list[float],
        t_now_eff: float,
        t_end_eff: float,
        bracket_min: int,
        bracket_max: int | None,
        posterior_alpha: float,   # из Gamma-Poisson для overdispersion
        posterior_beta: float,
    ) -> float:
        """
        E_rem = expected_remaining(...)
        Использовать NegBin(mean=E_rem, overdispersion из Gamma-Poisson)
        через существующий _negbin_cdf() из rate_model.py
        """
        ...

    def estimate(
        self,
        posts: list[dict],
        period_start: datetime,
        now: datetime,
        period_end: datetime,
        bracket_min: int,
        bracket_max: int | None,
        tweets_so_far: int,
        posterior_alpha: float,
        posterior_beta: float,
    ) -> HawkesResult:
        """Главный метод: posts → HawkesResult. Вызывается из count_signals.py."""
        ...

    @classmethod
    def fit(cls, sequences: list[list[float]]) -> "HawkesModel":
        """
        MLE на исторических последовательностях.
        sequences: list of sorted effective-hour timestamp lists
        Вернуть HawkesModel с откалиброванными params.
        Проверить α/β < 0.95, иначе raise ValueError.
        """
        ...
```

---

## 7. Изменения в существующих файлах

### `backend/models/schemas.py` — добавить поля в CountSignalResponse

```python
# Добавить опциональные поля (не меняют существующих)
p_hawkes:            float | None = None   # None если timestamps недоступны
hawkes_burst_score:  float | None = None   # λ_now / μ
hawkes_lambda_now:   float | None = None
hawkes_expected:     float | None = None
```

### `backend/routes/count_signals.py` — вызвать HawkesModel

```python
# После существующего compute_bracket_probability:
hawkes_result: HawkesResult | None = None
try:
    posts = await fetch_tweet_details(period_start, period_end)
    if posts:
        model_h = HawkesModel()
        hawkes_result = model_h.estimate(
            posts, period_start, now, period_end,
            bracket_min, bracket_max, tweets_so_far,
            posterior_alpha=result.model_alpha,
            posterior_beta=result.model_beta,
        )
except Exception as e:
    logger.warning("Hawkes model failed (non-critical): %s", e)
    # Падение Hawkes не должно ронять весь запрос
```

### `backend/engine/tweet_count.py`

Без изменений — Hawkes работает параллельно, не вместо.

---

## 8. Frontend — отображение (минимальное)

В `BracketTable.tsx` добавить колонку `p_hawkes` (если поле не null):

```
| Bracket    | p_model | p_hawkes | edge  | Kelly |
| 40-65 twt  |  0.41   |  0.58 ↑  | +0.09 | 5.4%  |
```

Стрелка ↑/↓ если `p_hawkes > p_model + 0.05` / `< p_model - 0.05`.

`burst_score` показывать в `LiveCountBar.tsx`:
```
Burst: 2.4×  (Musk is in an active session)
```

---

## 9. Trade-off Analysis

| Вопрос | Решение | Почему |
|--------|---------|--------|
| Hawkes vs. Gamma-Poisson replacement | Additive — оба показываем | Не хватает данных для ensemble весов |
| timestamps из отдельного запроса? | Нет — переиспользуем `fetch_tweet_details()` | Уже существует, дополнительный latency ~0 |
| NegBin vs. Poisson для p_hawkes | NegBin с Gamma overdispersion | Консистентно с основной моделью; Poisson недооценивает дисперсию |
| Fallback если XTracker недоступен | `p_hawkes = None` | Hawkes некритичен; не ронять запрос |
| MLE fit сейчас vs. позже | Defaults сейчас, fit после 15+ последовательностей | Нет смысла фитить на < 10 данных точек |

---

## 10. Когда Hawkes помогает vs. не помогает

| Ситуация | Gamma-Poisson | Hawkes | Что делать |
|----------|--------------|--------|-----------|
| Начало окна, 0-5 твитов | Доминирует prior | Почти нет сигнала | Верить GP |
| Середина окна, burst прямо сейчас | Не видит burst | Видит → ↑ rate | Верить Hawkes |
| Конец окна, всё уже ясно | Converged к Poisson | Мало значения | Оба сходятся |
| Тихий период (Маск спит) | Не видит тишину | burst_score < 1 → ↓ rate | Верить Hawkes |

---

## 11. Codex Tickets

---

### HAWK-01a: `hawkes_model.py` — core engine

```
ЗАДАЧА: Реализовать HawkesModel класс
ФАЙЛ: backend/engine/hawkes_model.py (создать новый)
КОНТЕКСТ:
  Полный интерфейс из раздела 6 документа 008-hawkes-process-design.md.
  Математика из раздела 3:
    lambda_at(t, timestamps) = mu + sum(alpha * exp(-beta * (t - tau)) for tau < t)
    expected_remaining = mu * T_rem + sum((alpha/beta) * exp(-beta*(t_now-tau)) * (1-exp(-beta*T_rem)))
  parse_timestamps: читать created_at/createdAt/timestamp/date из post dict;
    конвертировать в effective-hours через activity_profile.effective_hours(period_start, tweet_dt);
    применить _is_countable_post() из xtracker_count.py.
  bracket_probability: E_rem → NegBin через _negbin_cdf() из rate_model.py.
    r = posterior_alpha, p = posterior_beta / (posterior_beta + E_rem).
  HawkesParams defaults: mu=0.8, alpha=0.6, beta=3.0.
  burst_score = lambda_at(t_now, timestamps) / mu.
ОГРАНИЧЕНИЯ:
  - Только stdlib + math (нет numpy/scipy в этом файле — использовать _negbin_cdf импортом)
  - Если len(timestamps) == 0: вернуть HawkesResult с p_hawkes=0.5, burst_score=1.0, confidence="low"
  - Все значения клэмпить: 0 ≤ p_hawkes ≤ 1, burst_score ≥ 0
  - НЕ менять rate_model.py и tweet_count.py
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: HawkesModel().estimate(posts, ...) → HawkesResult с корректными значениями
ТЕСТ: pytest backend/tests/unit/test_hawkes_model.py -v
```

```
tm set-status HAWK-01a in-progress
# ...
tm set-status HAWK-01a done
```

---

### HAWK-01b: Интеграция в `count_signals.py` + `schemas.py`

```
ЗАДАЧА: Подключить HawkesModel к основному пайплайну
ФАЙЛЫ:
  backend/routes/count_signals.py  — добавить Hawkes вызов после GP
  backend/models/schemas.py        — добавить 4 опциональных поля в CountSignalResponse
КОНТЕКСТ:
  Из раздела 7 документа 008-hawkes-process-design.md.
  fetch_tweet_details() уже есть в xtracker_count.py — импортировать.
  Оборачивать Hawkes в try/except — ошибка не должна ронять /count-signals.
  Поля в CountSignalResponse: p_hawkes, hawkes_burst_score, hawkes_lambda_now, hawkes_expected
  Все Optional[float] = None.
ОГРАНИЧЕНИЯ:
  - Не менять логику GP модели
  - Не менять сигнатуру CountSignalRequest
  - Если hawkes_result is None: поля остаются null в ответе
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: POST /api/count-signals возвращает p_hawkes поле если XTracker отдал posts
ТЕСТ:
  1. pytest backend/tests/unit/ -v (unit suite passes)
  2. Проверить вручную: curl localhost:8000/api/count-signals и убедиться что p_hawkes не None
```

```
tm set-status HAWK-01b in-progress
# ...
tm set-status HAWK-01b done
```

---

### HAWK-01c: Frontend — показать p_hawkes и burst_score

```
ЗАДАЧА: Отобразить Hawkes сигнал в UI
ФАЙЛЫ:
  frontend/src/components/BracketTable.tsx   — добавить колонку p_hawkes (если не null)
  frontend/src/components/LiveCountBar.tsx   — добавить Burst badge
КОНТЕКСТ:
  BracketTable: добавить колонку "p_hawkes" после "p_model".
    Показывать только если хотя бы одна строка имеет p_hawkes !== null.
    Стрелка ↑ если p_hawkes > p_model + 0.05, ↓ если < p_model - 0.05.
  LiveCountBar: добавить строку "Burst: 2.4×" если hawkes_burst_score > 1.2.
    Цвет: оранжевый если burst_score > 2.0, зелёный если 1.2–2.0, нейтральный если < 1.2.
ОГРАНИЧЕНИЯ:
  - Не показывать колонку p_hawkes если все значения null (деградирует gracefully)
  - Tailwind только
  - Не менять существующую логику BUY/SKIP
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: При активной сессии Маска UI показывает Burst badge и p_hawkes
ТЕСТ: npm run dev → выбрать активный рынок → проверить колонку p_hawkes
```

```
tm set-status HAWK-01c in-progress
# ...
tm set-status HAWK-01c done
```

---

## 12. Implementation Order

```
HAWK-01a (engine) → HAWK-01b (integration) → HAWK-01c (frontend)
```

Полный Hawkes без MLE фита займёт ~2-3 дня. MLE фит (`HawkesModel.fit()`)
реализовать позже — когда соберём 15+ исторических tweet-timestamp последовательностей.

---

## 13. Метрика успеха

После внедрения сравнить на held-out данных:
- `brier(p_gamma)` vs `brier(p_hawkes)` vs `brier(0.5·p_gamma + 0.5·p_hawkes)`
- Если ни один из p_hawkes вариантов не даёт Brier < 0.95·brier(p_gamma) → оставить GP, убрать Hawkes из UI
