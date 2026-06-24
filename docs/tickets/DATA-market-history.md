# Тикеты: подтянуть историю рынков Полимаркета (DATA-06/07/08 + reuse #69)

> Historical ticket snapshot. Use Linear plus current `AI_CONTEXT.md` and
> `STATE.md` for live priority/status. Task Master references and `tm` commands
> below are retained only as historical context; do not revive `.taskmaster`
> routing from this file.

**Цель блока:** собрать историю tweet-count рынков Маска (метаданные брэкетов + что рынок думал о вероятности во времени + исход), сложить в файлы и таблицу `markets`, чтобы видеть устройство рынков и динамику p_market. Read-only, движок не трогаем.

**Task Master:** заведены таски **73 (DATA-06)**, **74 (DATA-07)**, **75 (DATA-08)** прямым append в `tasks.json` (CLI `task-master-ai` не установлен и без сети не ставится). Ценовой коллектор НЕ дублируем — переиспользуем существующий таск **69 (DATA-05): «Сборщик реальных CLOB price-history снапшотов»**.

**Контекст под рукой:**
- Gamma events: `GET https://gamma-api.polymarket.com/events?tag_slug=elon-musk&closed=true&limit=200&offset=N` (пагинация до пустой страницы; Gamma режет limit — двигать offset на длину батча).
- В каждом event: `title`, `startDate`, `endDate`, `markets[]`. У market: `question`, `clobTokenIds` (JSON-строка → `json.loads` → `[yes_token, no_token]`), `outcomePrices` (JSON-строка), `winner`.
- CLOB price-history: `GET https://clob.polymarket.com/prices-history?market={token_id}&startTs={unix}&endTs={unix}&fidelity=60` → `{"history":[{"t":unix,"p":price}, …]}` (подтверждено рабочим 2026-05-09).
- Готовые куски: `backend/scripts/fetch_resolved_2025.py` (discovery + брэкеты/winner), `backend/tests/backtest/data/collectors/collect_market_prices.py` (CLOB price-history).
- Схема таблицы `markets`: `data/migrations/001_init.sql` (сейчас 0 строк).
- Выход складываем в `data/raw/` (он в .gitignore — данные останутся локально, в коммит уйдёт только код).

---

## DATA-06 (таск 73) — Коллектор реестра рынков (discovery → JSON)

```
tm set-status --id=73 --status=in-progress   # если tm доступен; иначе обновить STATE.md вручную

ЗАДАЧА: Собрать ВСЕ resolved tweet-count рынки Маска из Gamma и сохранить структурированный реестр (не print, а файл).
ФАЙЛ: backend/scripts/collect_market_history.py  (новый; за основу взять discovery из fetch_resolved_2025.py)
КОНТЕКСТ:
- Gamma events endpoint и поля — см. шапку файла тикетов.
- Переиспользовать из fetch_resolved_2025.py: _fetch_events(), _is_count_event(), _parse_bracket(), _winner_is_yes(), _parse_datetime().
- token_id брать как json.loads(clobTokenIds)[0] (YES-сторона).
- Запись каждого рынка: {event_id, title, question, token_id, window_start, window_end, window_hours, bracket:[min,max|null], winner_yes:bool, outcome_prices:[…]}.
ОГРАНИЧЕНИЯ:
- Read-only к API. Никаких ордеров, никаких изменений в backend/engine/*.py.
- Расширить диапазон дат: с 2025-04-01 по сегодня (убрать жёсткий END_BOUND=2026-01-01 из старого скрипта).
- Не вставлять ничего в historical_rates.py — это отдельная задача.
- Выход: data/raw/market_registry.json (gitignored). Идемпотентность: повторный запуск перезаписывает файл целиком.
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: `python3 -m backend.scripts.collect_market_history` пишет data/raw/market_registry.json с ≥40 рынками; в логе — счётчик найденных/пропущенных и диапазон дат.
ТЕСТ: запустить; `python3 -c "import json; d=json.load(open('data/raw/market_registry.json')); print(len(d), d[0].keys())"` — список непустой, ключи присутствуют.
КОММИТ: после зелёного теста — git add -A && git commit -m "DATA-06: market registry collector (Gamma discovery → JSON)"

tm set-status --id=73 --status=done
```

---

## DATA-05 (таск 69, СУЩЕСТВУЕТ) — Ценовые ряды рынков (CLOB price-history → JSON)

Отдельный тикет не нужен — это уже заведённый таск 69. Привязка к данному блоку:

```
ЗАДАЧА: Для каждого рынка из реестра (DATA-06) вытащить YES-ценовой ряд (что рынок думал о вероятности во времени).
ФАЙЛ: backend/scripts/collect_market_prices_history.py  (новый; логику CLOB взять из tests/backtest/data/collectors/collect_market_prices.py)
КОНТЕКСТ:
- Вход: data/raw/market_registry.json (DATA-06) — итерировать по token_id + window_start/window_end.
- CLOB endpoint и формат — см. шапку. startTs/endTs = unix(window_start)/unix(window_end), fidelity=60.
ОГРАНИЧЕНИЯ:
- Read-only; пауза ~0.4с между запросами; пустую историю → WARNING и skip, не падать.
- Выход: data/raw/market_prices.json (gitignored), ключ = token_id, значение {token_id, points:[{t,p}]}.
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: ≥80% рынков из реестра имеют ≥2 точки.
ТЕСТ: `python3 -c "import json; d=json.load(open('data/raw/market_prices.json')); print(sum(1 for v in d.values() if len(v.get('points',[]))>=2),'/',len(d))"`.
КОММИТ: после зелёного теста — git add -A && git commit -m "DATA-05/#69: CLOB price-history collector for resolved markets"
```

---

## DATA-07 (таск 74) — Импорт рынков в DuckDB (`markets` таблица)

```
tm set-status --id=74 --status=in-progress

ЗАДАЧА: Загрузить реестр рынков (метаданные + исход + цена закрытия) в таблицу markets DuckDB (сейчас 0 строк).
ФАЙЛ: backend/data/import_markets.py  (новый)
КОНТЕКСТ:
- Вход: data/raw/market_registry.json. Подключение к БД — через backend.db.get_db() (как в historical_rates.py).
- Схема markets: id, question (UNIQUE), yes_price, no_price, volume, close_date, … (см. data/migrations/001_init.sql).
- yes_price = outcome_prices[0]; no_price = 1 - yes_price; close_date = window_end::date; volume = 0 если нет данных.
ОГРАНИЧЕНИЯ:
- Идемпотентность: INSERT ... ON CONFLICT (по id) DO UPDATE (UPSERT), повтор не дублирует.
- Соблюдать инварианты схемы: 0 ≤ yes_price,no_price ≤ 1.
- НЕ менять схему/миграции и НЕ трогать backend/engine/*.py. Ценовые ряды (#69) в эту таблицу не грузим — остаются в JSON.
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: после запуска `SELECT COUNT(*) FROM markets` > 0; повторный запуск не меняет число строк.
ТЕСТ: `python3 -m backend.data.import_markets` затем `python3 -c "import duckdb; c=duckdb.connect('data/polymarket.duckdb'); print(c.execute('select count(*) from markets').fetchone())"`; запустить дважды — число строк стабильно.
КОММИТ: после зелёного теста — git add -A && git commit -m "DATA-07: import resolved markets into DuckDB markets table"

tm set-status --id=74 --status=done
```

---

## DATA-08 (таск 75) — Отчёт-верификация по собранным данным (проверочный шаг)

```
tm set-status --id=75 --status=in-progress

ЗАДАЧА: Свести собранные данные в короткий отчёт покрытия и проверить вменяемость (sanity-check рынка).
ФАЙЛ: backend/scripts/market_data_report.py  (новый)
КОНТЕКСТ:
- Входы: data/raw/market_registry.json (DATA-06), data/raw/market_prices.json (#69), таблица markets (DATA-07).
- Отчёт (stdout + data/processed/market_data_report.md): кол-во рынков, диапазон дат, распределение брэкетов, доля YES/NO, доля рынков с ценовой историей.
- Sanity-check: для resolved-рынков последняя точка p_market должна сходиться с исходом (winner_yes → p≈1, иначе ≈0). Считать долю расхождений > 0.1 и вывести их списком.
ОГРАНИЧЕНИЯ:
- Только чтение данных; ничего не мутировать в БД и в historical_rates.py.
- Если входной файл отсутствует — внятная ошибка с подсказкой, какой DATA-тикет выполнить сначала.
ОЖИДАЕМЫЙ РЕЗУЛЬТАТ: `python3 -m backend.scripts.market_data_report` печатает сводку и пишет data/processed/market_data_report.md; доля sanity-расхождений выведена явно.
ТЕСТ: запустить; глазами проверить, что число рынков совпадает с DATA-06 и доля расхождений разумная (ожидаем близко к 0).
КОММИТ: после зелёного теста — git add -A && git commit -m "DATA-08: market data coverage + sanity report"

tm set-status --id=75 --status=done
```

---

## Порядок и зависимости

`DATA-06 (73) → #69 (цены) → DATA-07 (74) → DATA-08 (75)`. Зависимости в Task Master: 74←73, 75←{73,69,74}.

**После блока:** добавить строки DATA-06/07/08 в STATE.md §4 «Активный бэклог». Когда будет полный набор resolved-окон — отдельным тикетом расширить `HISTORICAL_WINDOWS` в `historical_rates.py` (формулы — через Gemini, не в этом блоке).
# Historical Ticket Snapshot

> Historical snapshot generated before the 2026-06-05 AI context cleanup. Use
> Linear plus current `AI_CONTEXT.md` and `STATE.md` for live priority/status.
> Task Master references in this file are historical labels only.
