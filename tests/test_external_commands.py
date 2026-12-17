"""
Канал внешних команд бота: адрес по имени конфига, защита от занятого
адреса, ответ на каждую команду, MERGE_LEVELS через сокет.
ActionProcessor целиком не поднимаем (нужны биржа и прокси) - только
его методы канала команд на подставном объекте.
"""
import json
import logging
import os
import sys
import threading
from pathlib import Path

import pytest
import zmq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from action_processor.action_processor import ActionProcessor
from action_processor.external_command_processor import ExternalCommandProcessor
from action_processor.level_welder import LevelWelder
from action_processor.review_marker import ReviewMarker
from action_processor.state.stack_schema import StackElem
from ipc.zmq_client import ZmqClient
from test_level_welder import FakeState

logger = logging.getLogger(__name__)


def make_processor(stem: str) -> ActionProcessor:
    proc = ActionProcessor.__new__(ActionProcessor)
    proc.logger = logger
    proc.config_file_path = Path(f"/somewhere/SYM/{stem}.yaml")
    proc.state_store = FakeState(
        "Buy",
        StackElem(price=0.3, qty=1.0),
        StackElem(price=0.2, qty=1.0),
        StackElem(price=0.1, qty=2.0),
    )
    proc.external_command_processor = ExternalCommandProcessor(
        symbol="SYM",
        side="Buy",
        action_service=None,
        level_welder=LevelWelder(proc.state_store, logger),
        review_marker=ReviewMarker(proc.state_store, logger),
        logger=logger,
    )
    return proc


def close(proc: ActionProcessor):
    proc.zmq_socket.close(linger=0)
    proc.zmq_context.term()


@pytest.fixture
def stem():
    name = f"test_ext_cmd_{os.getpid()}"
    yield name
    Path(f"/tmp/{name}.sock").unlink(missing_ok=True)


def serve(proc: ActionProcessor, cycles: int, results: list):
    # Как цикл бота: проверяем ящик, ответ уходит внутри обработки
    for _ in range(cycles):
        if proc.zmq_socket.poll(2000):
            results.append(proc._process_external_logic())


def send(stem: str, payload: bytes) -> dict:
    ctx = zmq.Context()
    sock = ctx.socket(zmq.REQ)
    sock.connect(f"ipc:///tmp/{stem}.sock")
    sock.send(payload)
    assert sock.poll(3000), "бот не ответил"
    reply = sock.recv_json()
    sock.close(linger=0)
    ctx.term()
    return reply


def test_socket_path_from_config_name(stem):
    proc = make_processor(stem)
    assert proc._get_external_socket_path() == f"/tmp/{stem}.sock"


def test_every_command_answered_and_merge(stem):
    proc = make_processor(stem)
    proc._initialize_external_server()
    results = []
    server = threading.Thread(target=serve, args=(proc, 5, results))
    server.start()

    replies = [
        send(stem, b"not json"),
        send(stem, b"[1, 2]"),
        send(stem, json.dumps({"command": "NOPE"}).encode()),
        send(stem, json.dumps({
            "command": "MERGE_LEVELS",
            "entries": [{"price": 0.3, "qty": 1.0}, {"price": 0.1, "qty": 3.0}],
        }).encode()),
        send(stem, json.dumps({
            "command": "MERGE_LEVELS",
            "entries": [{"price": 0.3, "qty": 1.0}, {"price": 0.1, "qty": 2.0}],
        }).encode()),
    ]
    server.join()
    close(proc)

    assert replies[0]["ok"] is False and "JSON" in replies[0]["error"]
    assert replies[1]["ok"] is False
    assert replies[2] == {"ok": False, "error": "неизвестная команда: NOPE"}
    assert replies[3]["ok"] is False and "не найден" in replies[3]["error"]
    assert replies[4]["ok"] is True
    assert abs(replies[4]["merged"]["price"] - (0.3 + 0.2) / 3) < 1e-12
    assert replies[4]["merged"]["qty"] == 3.0
    assert proc.state_store.saves == 1

    # Успешное объединение считается выполненным действием цикла
    assert results[-1][1].executed is True


def test_busy_address_refused(stem):
    first = make_processor(stem)
    first._initialize_external_server()

    second = make_processor(stem)
    with pytest.raises(RuntimeError, match="занят"):
        second._initialize_external_server()

    close(first)


def test_stale_socket_file_is_reused(stem):
    # Файл остался от упавшего бота: никто не слушает - адрес свободен
    first = make_processor(stem)
    first._initialize_external_server()
    first.zmq_socket.close(linger=0)
    first.zmq_context.term()
    Path(f"/tmp/{stem}.sock").touch()

    second = make_processor(stem)
    second._initialize_external_server()
    results = []
    server = threading.Thread(target=serve, args=(second, 1, results))
    server.start()
    reply = send(stem, json.dumps({"command": "NOPE"}).encode())
    server.join()
    close(second)

    assert reply["ok"] is False


def test_zmq_client_gets_reply(stem):
    # Тот же клиент, что у оркестратора
    proc = make_processor(stem)
    proc._initialize_external_server()
    results = []
    server = threading.Thread(target=serve, args=(proc, 1, results))
    server.start()

    client = ZmqClient(f"ipc:///tmp/{stem}.sock")
    reply = client.request({"command": "NOPE"}, timeout=3.0)
    client.close()
    server.join()
    close(proc)

    assert reply["ok"] is False
