import json
import os
from datetime import datetime
from pathlib import Path

from rich.text import Text


class StatusBoard:
    """
    Табло: каждый цикл кладет живую строку бота в файл
    data/status/<СИМВОЛ>/<бот>.json - оттуда ее берет api_server для клиента.
    Строка хранится кусками «текст + стиль rich», чтобы клиент показал цвета.
    Запись атомарная: временный файл и переименование, поэтому
    читатель никогда не видит файл наполовину.
    """

    def __init__(self, status_file: Path, logger):
        self.status_file = status_file
        self.tmp_file = status_file.with_name(status_file.name + ".tmp")
        self.logger = logger
        self.write_failed = False

    def show(self, status: str | Text | None) -> None:
        segments = self.split(status)

        # Пустая строка - цикл был занят внешней командой: оставляем прежнюю
        if not segments:
            return

        board = {
            "updated": datetime.now().isoformat(timespec="seconds"),
            "segments": segments,
        }

        try:
            self.status_file.parent.mkdir(parents=True, exist_ok=True)
            self.tmp_file.write_text(json.dumps(board, ensure_ascii=False), encoding="utf-8")
            os.replace(self.tmp_file, self.status_file)
        except OSError as e:
            # Табло не должно мешать торговле: пишем в лог один раз, пока не починится
            if not self.write_failed:
                self.logger.warning(f"Табло: не удалось записать {self.status_file}: {e}")
            self.write_failed = True
            return

        if self.write_failed:
            self.logger.info(f"Табло: запись {self.status_file} снова работает")
        self.write_failed = False

    @staticmethod
    def split(status: str | Text | None) -> list[dict]:
        if status is None:
            return []

        text = status if isinstance(status, Text) else Text(str(status))
        plain = text.plain
        if not plain.strip():
            return []

        # Режем строку по границам всех стилей; у куска - стили всех накрывающих его участков
        cuts = {0, len(plain)}
        for span in text.spans:
            cuts.add(min(max(span.start, 0), len(plain)))
            cuts.add(min(max(span.end, 0), len(plain)))
        cuts = sorted(cuts)

        segments: list[dict] = []
        for start, end in zip(cuts, cuts[1:]):
            styles = [str(text.style)] if text.style else []
            styles += [
                str(span.style)
                for span in text.spans
                if span.start <= start and span.end >= end and span.style
            ]
            style = " ".join(styles)

            if segments and segments[-1]["style"] == style:
                segments[-1]["text"] += plain[start:end]
            else:
                segments.append({"text": plain[start:end], "style": style})

        return segments
