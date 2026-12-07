[Deutsch](README.md) · **English**

# tb – automated trading system for Bybit futures

A Python system for automated trading of crypto futures on Bybit. It
runs around the clock with real money. Built by one person over about
two years, with AI assistance.

Size: about 270 Python files, about 34,000 lines.

## Architecture

```
   Microservice    Microservice    Microservice
   (Strategy A)    (Strategy B)    (Strategy C)
        └───────────────┼───────────────┘
                        │ ZeroMQ
                ┌───────▼────────┐
                │  Proxy server  │───► PostgreSQL (all executions)
                └───────┬────────┘
                        │ REST + WebSocket
                        ▼
                      Bybit
```

**Core principles**

- **A single gateway to the outside world:** all communication with the
  exchange goes through the proxy server: market data, positions and
  orders.
- **Thin microservices:** heavy libraries live in the proxy. Strategy
  processes only request data and send orders.
- **Strict configuration:** YAML with required fields and no defaults.
  Missing or outdated fields cause an immediate error.
- **Cash flow, not the display:** results are calculated from the
  execution history (trades, fees, funding), not from the exchange's
  PnL display.
- **No dependencies between strategies:** a change to one strategy must
  never break another running strategy.

## Data flow

1. The proxy holds the WebSocket connection to Bybit and manages
   balance, positions, active orders, tickers and candles.
2. Every execution is stored idempotently in PostgreSQL
   (`ON CONFLICT DO NOTHING`). From this, the proxy calculates the cash
   flow per position side.
3. The microservices talk to the proxy via ZeroMQ (ROUTER/DEALER,
   15 worker threads).
4. Inside a microservice, the strategy decides (`action_resolver`), a
   separate layer checks the decision (`ActionGuard`) and executes it
   with limit orders (`action_processor`). Bot orders are stored in the
   `bot_orders` table.
5. The orchestrator can send commands to running microservices.
6. The microservices report important events via Telegram.

## Strategies

| Strategy      | Summary                                                          |
|---------------|------------------------------------------------------------------|
| `grid_mtf`    | grid across several timeframes                                   |
| `grid_he`     | experimental grid variant with Heikin-Ashi reversal exit         |
| `pyramid_2`   | pyramiding with separate timeframe ladders for profit and recovery |
| `pyramid_max` | further development of pyramiding, in testing                    |
| `hedge_3`     | hedge sized by total loss per instrument (cash-flow based)       |
| `hedge_2`     | older hedge variant                                              |
| `recovery`    | recovery mode                                                    |
| `pyramid`     | first pyramiding version                                         |

## Directories

| Directory           | Contents                                                      |
|---------------------|---------------------------------------------------------------|
| `proxy_server/`     | proxy: exchange connection, data management, cash flow, PostgreSQL |
| `action_resolver/`  | strategies (decision logic)                                   |
| `action_processor/` | checks, execution, state, accounting                          |
| `common/`           | shared building blocks: recovery, compensation, unwind, timeframes |
| `signals/`          | signals: Heikin-Ashi reversal, RSI                            |
| `services/`         | Bollinger bands, distance calculation                         |
| `managers/`         | accounts, candles, order pool                                 |
| `drivers/`          | Bybit driver                                                  |
| `ipc/`              | ZeroMQ client                                                 |
| `orchestrator/`     | commands to running microservices                             |
| `metrics/`          | position metrics and runtime snapshots                        |
| `tools/`            | helper scripts, incl. `stack_gui_test` (level visualisation, PySide) |
| `tests/`            | tests (pytest) and check scripts                              |

## Technology

Python · pybit · ZeroMQ · PostgreSQL · pydantic · PySide · rich · pytest

## Start (simplified)

```
python start_proxy.py --account <account>
python start_act_proc.py --config <path/to/config.yaml>
```

Configurations and credentials are not part of the repository.

## Not finished yet

- Processes are started by hand; automatic start-up and monitoring are
  missing.
- There are too few automated tests for the size of the code base.
- Shared code is partly copied between strategies instead of being
  extracted, on purpose, so that changes never break a running
  strategy. Clean-up is still to do.
- New strategies (e.g. `pyramid_max`) are still being tested.

## Note

Code comments and commit messages are mostly in Russian.
