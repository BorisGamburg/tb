#!/bin/bash
# Почасовой снимок конфигов ботов (data/config) в git -> GitHub, репозиторий tb_configs.
# Запуск - cron на сервере. Сам git-репозиторий лежит рядом (config_history.git),
# а не внутри data/config: там не должно быть лишних папок, сервер ищет по ним символы.
# Токены не сохраняются: telegram_config.txt в config_history.git/info/exclude.
# Ничего не изменилось - коммита нет; push каждый раз, чтобы догнать неудачные.

G="$HOME/tob/V22/config_history.git"
W="$HOME/tob/V22/data/config"
PY="$HOME/tob/V22/venv/bin/python"
export GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=20"
git() { command git --git-dir="$G" "$@"; }

echo "--- $(date '+%Y-%m-%d %H:%M:%S')"
git add -A
if ! git diff --cached --quiet; then
    # Бот мог как раз переписывать файл: битый YAML не коммитим, повторим через час
    bad=$(git diff --cached --name-only --diff-filter=AM | grep -E '\.ya?ml$' | while read -r f; do
        "$PY" -c 'import sys, yaml; yaml.safe_load(open(sys.argv[1]))' "$W/$f" 2>/dev/null || echo "$f"
    done)
    if [ -n "$bad" ]; then
        echo "broken yaml, skip commit: $bad"
        git reset -q
        exit 1
    fi
    git commit -q -m "Конфиги $(date '+%Y-%m-%d %H:%M')"
    git log --oneline -1 --stat | tail -1
fi
timeout 120 /usr/bin/git --git-dir="$G" push -q origin main && echo "pushed"
