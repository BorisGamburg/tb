"""
Почтальон витрины: подпись AWS Signature V4 и доставка PUT в R2.
"""
import hashlib
import json
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_server.postman import Postman

# Ключи из примера AWS (не настоящие)
AWS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"
AWS_SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"


def test_signature_matches_aws_example():
    """Пример «GET Object» из документации AWS SigV4 для S3."""
    postman = Postman("acc", "examplebucket", AWS_KEY_ID, AWS_SECRET)
    headers = postman.sign(
        "GET",
        "https://examplebucket.s3.amazonaws.com/test.txt",
        {"Range": "bytes=0-9"},
        b"",
        datetime(2013, 5, 24, tzinfo=timezone.utc),
        region="us-east-1",
    )
    assert headers["Authorization"] == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, "
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )


class FakeR2(BaseHTTPRequestHandler):
    received: list = []
    answer = 200

    def do_PUT(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        FakeR2.received.append({"path": self.path, "headers": self.headers, "body": body})
        self.send_response(FakeR2.answer)
        self.end_headers()
        if FakeR2.answer != 200:
            self.wfile.write(b"<Error><Code>AccessDenied</Code></Error>")

    def log_message(self, *args):
        pass


def run_fake_r2():
    server = HTTPServer(("127.0.0.1", 0), FakeR2)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_deliver_puts_signed_json():
    FakeR2.received, FakeR2.answer = [], 200
    server = run_fake_r2()
    try:
        postman = Postman("acc", "tb-showcase", "KEYID", "SECRET", endpoint=f"http://127.0.0.1:{server.server_port}")
        body = json.dumps({"symbols": []}).encode()

        assert postman.deliver("showcase.json", body) is None

        [request] = FakeR2.received
        assert request["path"] == "/tb-showcase/showcase.json"
        assert request["body"] == body
        headers = request["headers"]
        assert headers["Content-Type"] == "application/json"
        assert headers["Cache-Control"] == "no-store"
        assert headers["x-amz-content-sha256"] == hashlib.sha256(body).hexdigest()
        assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=KEYID/")
        assert "/auto/s3/aws4_request" in headers["Authorization"]
        # Секрет по сети не уходит, только подпись
        assert "SECRET" not in str(headers)
    finally:
        server.shutdown()


def test_deliver_reports_http_error():
    FakeR2.received, FakeR2.answer = [], 403
    server = run_fake_r2()
    try:
        postman = Postman("acc", "b", "K", "S", endpoint=f"http://127.0.0.1:{server.server_port}")
        problem = postman.deliver("showcase.json", b"{}")
        assert problem.startswith("HTTP 403") and "AccessDenied" in problem
    finally:
        server.shutdown()


def test_deliver_reports_no_connection():
    postman = Postman("acc", "b", "K", "S", endpoint="http://127.0.0.1:9")
    assert postman.deliver("showcase.json", b"{}").startswith("нет связи")


def test_credentials_file(tmp_path):
    path = tmp_path / "r2.json"
    good = {"account_id": "a", "bucket": "b", "access_key_id": "k", "secret_access_key": "s"}

    path.write_text(json.dumps(good))
    postman, problem = Postman.from_file(path)
    assert problem is None
    assert postman.endpoint == "https://a.r2.cloudflarestorage.com" and postman.bucket == "b"

    assert Postman.from_file(tmp_path / "none.json")[1].startswith("нет файла")

    path.write_text("{oops")
    assert "не JSON" in Postman.from_file(path)[1]

    path.write_text(json.dumps({**good, "bucket": ""}))
    assert "нет полей bucket" in Postman.from_file(path)[1]

    path.write_text(json.dumps({**good, "region": "x"}))
    assert "лишние поля region" in Postman.from_file(path)[1]
