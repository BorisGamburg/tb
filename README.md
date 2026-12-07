**Deutsch** · [English](README.en.md)

# tb – automatisiertes Handelssystem für Bybit-Futures

Ein in Python entwickeltes System für den automatisierten Handel mit
Krypto-Futures auf Bybit. Es läuft rund um die Uhr mit echtem Geld.
Entwickelt von einer Person in rund zwei Jahren, mit KI-Unterstützung.

Umfang: ca. 270 Python-Dateien, ca. 34.000 Zeilen.

## Architektur

```
   Microservice    Microservice    Microservice
   (Strategie A)   (Strategie B)   (Strategie C)
        └───────────────┼───────────────┘
                        │ ZeroMQ
                ┌───────▼────────┐
                │  Proxy-Server  │───► PostgreSQL (alle Ausführungen)
                └───────┬────────┘
                        │ REST + WebSocket
                        ▼
                      Bybit
```

**Grundprinzipien**

- **Ein einziges Tor zur Außenwelt:** Die gesamte Kommunikation mit der
  Börse läuft über den Proxy-Server: Marktdaten, Positionen und Orders.
- **Schlanke Microservices:** Schwere Bibliotheken sitzen im Proxy. Die
  Strategie-Prozesse fragen nur Daten an und senden Aufträge.
- **Strenge Konfiguration:** YAML mit Pflichtfeldern ohne Standardwerte.
  Fehlende oder veraltete Felder führen sofort zum Fehler.
- **Cashflow statt Anzeige:** Das Ergebnis wird aus der
  Ausführungshistorie berechnet (Trades, Gebühren, Funding), nicht aus
  der PnL-Anzeige der Börse.
- **Keine Abhängigkeiten zwischen Strategien:** Eine Änderung an einer
  Strategie darf keine andere laufende Strategie brechen.

## Datenfluss

1. Der Proxy hält die WebSocket-Verbindung zu Bybit und verwaltet
   Kontostand, Positionen, aktive Orders, Ticker und Kerzen.
2. Jede Ausführung wird idempotent in PostgreSQL gespeichert
   (`ON CONFLICT DO NOTHING`). Daraus berechnet der Proxy den Cashflow
   pro Positionsseite.
3. Die Microservices sprechen den Proxy über ZeroMQ an (ROUTER/DEALER,
   15 Worker-Threads).
4. Im Microservice entscheidet die Strategie (`action_resolver`), eine
   eigene Schicht prüft die Entscheidung (`ActionGuard`) und führt sie
   mit Limit-Orders aus (`action_processor`). Bot-Orders werden in der
   Tabelle `bot_orders` gespeichert.
5. Über den Orchestrator lassen sich laufenden Microservices Befehle
   senden.
6. Wichtige Ereignisse melden die Microservices per Telegram.

## Strategien

| Strategie     | Kurzbeschreibung                                                      |
|---------------|-----------------------------------------------------------------------|
| `grid_mtf`    | Grid über mehrere Timeframes                                          |
| `grid_he`     | experimentelle Grid-Variante mit Ausstieg per Heikin-Ashi-Umkehr      |
| `pyramid_2`   | Pyramiding mit getrennten Timeframe-Leitern für Gewinn und Recovery   |
| `pyramid_max` | Weiterentwicklung des Pyramiding, in Erprobung                        |
| `hedge_3`     | Absicherung abhängig vom Gesamtverlust pro Instrument (per Cashflow)  |
| `hedge_2`     | ältere Hedge-Variante                                                 |
| `recovery`    | Recovery-Modus                                                        |
| `pyramid`     | erste Pyramiding-Version                                              |

## Verzeichnisse

| Verzeichnis         | Inhalt                                                          |
|---------------------|-----------------------------------------------------------------|
| `proxy_server/`     | Proxy: Börsenanbindung, Datenverwaltung, Cashflow, PostgreSQL   |
| `action_resolver/`  | Strategien (Entscheidungslogik)                                 |
| `action_processor/` | Prüfung, Ausführung, Zustand, Buchhaltung                       |
| `common/`           | gemeinsame Bausteine: Recovery, Kompensation, Unwind, Timeframes |
| `signals/`          | Signale: Heikin-Ashi-Umkehr, RSI                                |
| `services/`         | Bollinger-Bänder, Abstandsberechnung                            |
| `managers/`         | Konten, Kerzen, Order-Pool                                      |
| `drivers/`          | Bybit-Treiber                                                   |
| `ipc/`              | ZeroMQ-Client                                                   |
| `orchestrator/`     | Befehle an laufende Microservices                               |
| `metrics/`          | Positionskennzahlen und Laufzeit-Snapshots                      |
| `tools/`            | Hilfsskripte, u. a. `stack_gui_test` (Visualisierung von Levels, PySide) |
| `tests/`            | Tests (pytest) und Prüfskripte                                  |

## Technik

Python · pybit · ZeroMQ · PostgreSQL · pydantic · PySide · rich · pytest

## Start (vereinfacht)

```
python start_proxy.py --account <konto>
python start_act_proc.py --config <pfad/zur/konfig.yaml>
```

Konfigurationen und Zugangsdaten sind nicht Teil des Repositorys.

## Was noch nicht fertig ist

- Prozesse werden von Hand gestartet; automatischer Start und
  Überwachung fehlen.
- Für den Umfang gibt es zu wenige automatisierte Tests.
- Gemeinsamer Code wird zwischen Strategien teilweise kopiert statt
  ausgelagert, bewusst, damit Änderungen keine laufende Strategie
  brechen. Aufräumen steht aus.
- Neue Strategien (z. B. `pyramid_max`) sind noch in der Erprobung.

## Hinweis

Kommentare und Commit-Nachrichten sind überwiegend auf Russisch.
