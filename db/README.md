# База Postgres

`schema.sql` - структура базы без данных (таблицы, индексы), снята
`pg_dump --schema-only --no-owner --no-privileges` 17.12.2026.

Восстановление на пустой базе:

    psql "$PG_DSN" -f db/schema.sql

Данные не сохраняются: исполнения (`bybit_executions`) заново скачиваются
с биржи. `bot_orders` (какой бот что исполнил) с биржи не восстановить -
без нее не будет отметок сделок на графике клиента.

После изменения структуры базы снять схему заново:

    pg_dump "$PG_DSN" --schema-only --no-owner --no-privileges > db/schema.sql
