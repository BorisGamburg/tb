from rich.live import Live
from rich.text import Text
from rich.console import Console

import random
import time


console = Console()

price = 0.155
iteration = 0


def build_status_line():
    text = Text()

    text.append(
        f"PRICE: {price:.5f}   ",
        style="cyan",
    )

    text.append(
        f"ITER: {iteration}   ",
        style="green",
    )

    text.append(
        f"STACK: {random.randint(8,15)}   ",
        style="yellow",
    )

    text.append(
        "STATUS: RUNNING",
        style="magenta",
    )

    return text


with Live(
    build_status_line(),
    console=console,
    refresh_per_second=10,
    screen=False,
) as live:

    while True:
        iteration += 1

        price += random.uniform(
            -0.0003,
            0.0003,
        )

        # обновляем верхнюю строку
        live.update(
            build_status_line()
        )

        # обычные логи
        live.console.print(
            f"[INFO] iteration={iteration}"
        )

        time.sleep(1)