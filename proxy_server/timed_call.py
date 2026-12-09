"""Выполнить вызов, ожидая его не дольше заданного времени.

Вызов идёт в отдельном потоке. Не уложился - поток бросаем: убить поток
в Python нельзя. Поток daemon - при остановке процесса не мешает выходу.
Пользоваться только для вызовов, которые могут зависнуть (pybit и т. п.).

TimedCaller ещё и помнит брошенные потоки: сколько из них висит прямо
сейчас (брошенный поток может и сам закончиться позже) и сколько было
брошено всего.
"""
import threading
from typing import Callable


class TimedCaller:
    def __init__(self):
        # Охраняет список брошенных потоков и счётчик
        self._lock = threading.Lock()
        self._hung: list[threading.Thread] = []
        self._hung_total = 0

    def run(
        self,
        call: Callable[[], object],
        timeout: float,
        name: str = "TimedCall",
    ) -> bool:
        """Выполнить call() в отдельном потоке, ждать не дольше timeout
        секунд.

        True  - выполнен.
        False - не уложился: поток брошен (запомнен в списке зависших).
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
            with self._lock:
                self._hung.append(worker)
                self._hung_total += 1
            return False

        if errors:
            raise errors[0]
        return True

    def hung_now(self) -> int:
        """Сколько брошенных потоков висит прямо сейчас. Закончившиеся
        выбрасываются из списка."""
        with self._lock:
            self._hung = [t for t in self._hung if t.is_alive()]
            return len(self._hung)

    def hung_total(self) -> int:
        """Сколько потоков брошено за всё время."""
        with self._lock:
            return self._hung_total


def _run_and_catch(call: Callable[[], object], errors: list) -> None:
    """Это выполняет поток. Исключение из другого потока само до
    вызывающего не дойдёт - кладём его в errors, а TimedCaller.run бросит
    его уже в своём потоке."""
    try:
        call()
    except BaseException as e:
        errors.append(e)
