# Пул тикеров (TickerPool): модель

Модель к черновику `proxy_server/ticker_pool.py`. Часть новой модели тикеров (`ticker_model_v2.md`).

Пул только хранит тикеры: словарь «символ → тикер». Блокировка пула спрятана внутри, снаружи её никто не видит. Под блокировкой - только операции со словарём, ничего медленного.

## 1. Кто вызывает какие методы

```mermaid
flowchart LR
    TM["тикер-менеджер\n(воркеры, запросы ботов)"] -->|"get_or_create_ticker()"| P
    TM -->|"remove()"| P
    GC["сборщик мусора\n(свой поток)"] -->|"tickers()"| P
    GC -->|"remove()"| P
    WSM["WebSocketManager\n(поток pybit)"] -->|"put_data()"| P

    subgraph P["TickerPool"]
        D["словарь символ → тикер"]
        L["блокировка пула"]
    end

    P -.->|"create_ticker(symbol)\nпередан тикер-менеджером"| T["новый тикер\n«занят», без подписки"]
    P -.->|"ticker.put_data()"| T2["тикер символа"]
```

## 2. get_or_create_ticker(symbol)

Всё внутри одной блокировки: «посмотреть» и «положить» не разорвать.

```mermaid
flowchart TD
    S(["get_or_create_ticker(symbol)"]) --> LK
    subgraph LK["под блокировкой пула"]
        F{"тикер символа\nв словаре?"}
        F -->|да| R1["вернуть (тикер, False)"]
        F -->|нет| C["create_ticker(symbol)\n(мгновенно: «занят», без подписки)"]
        C --> PUT["положить в словарь"]
        PUT --> R2["вернуть (тикер, True)"]
    end
    R2 --> N(["кто получил True,\nтот подписывает: ticker.subscribe()"])
```

## 3. remove(symbol, ticker)

Убирает, только если в пуле лежит именно этот тикер.

```mermaid
flowchart TD
    S(["remove(symbol, ticker)"]) --> LK
    subgraph LK["под блокировкой пула"]
        F{"в словаре по symbol\nлежит именно ticker?"}
        F -->|"да"| D["удалить из словаря"] --> R1["вернуть True"]
        F -->|"нет: пусто или там\nуже другой тикер"| R2["ничего не трогать,\nвернуть False"]
    end
```

## 4. put_data(symbol, bid, ask, last)

Найти - под блокировкой пула. Записать - уже без неё, под блокировкой тикера.

```mermaid
flowchart TD
    S(["put_data(symbol, bid, ask, last)\nпоток pybit"]) --> LK
    subgraph LK["под блокировкой пула"]
        F["найти тикер символа"]
    end
    F --> Q{"нашёлся?"}
    Q -->|нет| R1(["вернуть False\n→ WebSocketManager: сирота"])
    Q -->|да| W["ticker.put_data(bid, ask, last)\n(блокировка тикера)"] --> R2(["вернуть True"])
```

## 5. tickers()

```mermaid
flowchart TD
    S(["tickers()\nсборщик мусора"]) --> LK
    subgraph LK["под блокировкой пула"]
        C["скопировать список тикеров"]
    end
    C --> R(["вернуть копию\nдальше сборщик перебирает её\nбез блокировки"])
```

## 6. Два запроса одного символа одновременно

```mermaid
sequenceDiagram
    participant A as воркер A
    participant B as воркер B
    participant P as пул
    participant T as тикер ARIAUSDT

    A->>P: get_or_create_ticker(ARIAUSDT)
    rect rgba(150,150,250,0.15)
    Note over P: блокировка пула у A
    P->>P: нет в словаре
    P->>T: create_ticker() - «занят»
    P->>P: положить
    P-->>A: (T, True)
    end

    B->>P: get_or_create_ticker(ARIAUSDT)
    Note over B,P: B ждал блокировку, пока её держал A
    rect rgba(150,150,250,0.15)
    Note over P: блокировка пула у B
    P->>P: есть в словаре
    P-->>B: (T, False)
    end

    A->>T: subscribe() - подписывает только A
    Note over B: B видит «занят» и ждёт
```

## 7. Зачем remove проверяет «именно этот тикер»

Это страховка. По логике тикер убирает только тот, кто его закрыл (`close()` вернул True) или создал и не смог подписать, то есть ровно один. Но если где-то в логике ошибка и remove для старого тикера придёт с опозданием, когда на его месте уже новый, он не должен убрать новый тикер.

```mermaid
sequenceDiagram
    participant GC as сборщик мусора
    participant A as воркер A
    participant P as пул
    participant T1 as старый тикер
    participant T2 as новый тикер

    Note over P: в пуле: ARIAUSDT → T1
    A->>P: remove(ARIAUSDT, T1)
    P-->>A: True (T1 убран)
    A->>P: get_or_create_ticker(ARIAUSDT)
    P->>T2: создать
    P-->>A: (T2, True)
    Note over P: в пуле: ARIAUSDT → T2

    GC->>P: remove(ARIAUSDT, T1) - опоздал
    P->>P: в пуле лежит T2, а не T1
    P-->>GC: False, ничего не тронуто
    Note over P: в пуле по-прежнему ARIAUSDT → T2
```
