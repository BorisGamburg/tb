"""Выполнить вызов, ожидая его не дольше заданного времени.

Вызов идёт в отдельном потоке. Не уложился - поток бросаем: убить поток
в Python нельзя. Поток daemon - при остановке процесса не мешает выходу.
Пользоваться только для вызовов, которые могут зависнуть (pybit и т. п.).
"""
import threading
from typing import Callable


def run_with_timeout(
    call: Callable[[], object],
    timeout: float,
    name: str = "TimedCall",
) -> bool:
    """Выполнить call() в отдельном потоке, ждать не дольше timeout секунд.

    True  - выполнен.
    False - не уложился: поток брошен и продолжает висеть.
    Исключение call() - пробрасывается в вызывающий поток."""
    errors: list[BaseException] = []

    worker = threading.Thread(
        target=_run_and_catch,
        args=(call, errors),
        daemon=True,
        name=name,
    )
    worker.start()
    worker.join(timeout)

    if worker.is_alive():
        return False

    if errors:
        raise errors[0]
    return True


def _run_and_catch(call: Callable[[], object], errors: list) -> None:
    """Это выполняет поток. Исключение из другого потока само до
    вызывающего не дойдёт - кладём его в errors, а run_with_timeout
    бросит его уже в своём потоке."""
    try:
        call()
    except BaseException as e:
        errors.append(e)
