from pathlib import Path

import zmq

REPLY_TIMEOUT_SEC = 10.0


class Courier:
    """
    Курьер: относит команду в ящик бота (ZMQ-сокет /tmp/<бот>.sock)
    и ждет ответ. На каждую доставку - свой сокет: REQ-сокет после
    таймаута больше не годен.
    """

    def __init__(self, socket_dir: Path = Path("/tmp"), timeout_sec: float = REPLY_TIMEOUT_SEC):
        self.socket_dir = socket_dir
        self.timeout_sec = timeout_sec

    # (ответ бота, None) или (None, причина): "no mailbox" - ящика нет
    # (бот на старом коде), "no answer" - бот не ответил вовремя
    def deliver(self, bot: str, command: dict) -> tuple[dict | None, str | None]:
        socket_path = self.socket_dir / f"{bot}.sock"
        if not socket_path.exists():
            return None, "no mailbox"

        context = zmq.Context()
        sock = context.socket(zmq.REQ)
        sock.setsockopt(zmq.LINGER, 0)
        try:
            sock.connect(f"ipc://{socket_path}")
            sock.send_json(command)
            if not sock.poll(int(self.timeout_sec * 1000)):
                return None, "no answer"
            return sock.recv_json(), None
        finally:
            sock.close()
            context.term()
