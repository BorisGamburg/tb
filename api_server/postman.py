import hashlib
import hmac
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

REQUIRED_FIELDS = ("account_id", "bucket", "access_key_id", "secret_access_key")
TIMEOUT_SEC = 8.0


class Postman:
    """
    Почтальон: относит файл снимка витрины в хранилище Cloudflare R2
    (S3-совместимое). Один PUT с подписью AWS Signature V4, только
    стандартная библиотека. Ключ - write-only на один bucket, из файла
    на сервере; в лог и в командную строку не попадает.
    """

    def __init__(
        self,
        account_id: str,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        endpoint: str | None = None,
    ):
        self.bucket = bucket
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self.endpoint = endpoint or f"https://{account_id}.r2.cloudflarestorage.com"

    # (почтальон, None) или (None, причина) - файла нет, не JSON, не хватает полей
    @classmethod
    def from_file(cls, path: Path) -> tuple["Postman | None", str | None]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None, f"нет файла {path}"
        except json.JSONDecodeError as e:
            return None, f"{path} не JSON: строка {e.lineno}"

        if not isinstance(data, dict):
            return None, f"{path}: ожидался объект с полями {', '.join(REQUIRED_FIELDS)}"
        missing = [f for f in REQUIRED_FIELDS if not isinstance(data.get(f), str) or not data[f]]
        extra = sorted(set(data) - set(REQUIRED_FIELDS))
        if missing:
            return None, f"{path}: нет полей {', '.join(missing)}"
        if extra:
            return None, f"{path}: лишние поля {', '.join(extra)}"
        return cls(**{f: data[f] for f in REQUIRED_FIELDS}), None

    # None - доставлено, иначе причина ("HTTP 403 ...", "нет связи ...")
    def deliver(self, key: str, body: bytes, now: datetime | None = None) -> str | None:
        url = f"{self.endpoint}/{self.bucket}/{quote(key)}"
        headers = {
            "Content-Type": "application/json",
            # Витрина всегда должна получать свежий снимок, без кешей по дороге
            "Cache-Control": "no-store",
        }
        headers = self.sign("PUT", url, headers, body, now or datetime.now(timezone.utc))
        request = urllib.request.Request(url, data=body, method="PUT", headers=headers)

        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SEC) as response:
                response.read()
            return None
        except urllib.error.HTTPError as e:
            # Текст ответа R2 (XML с кодом ошибки) помогает понять, что не так с ключом
            detail = e.read(300).decode("utf-8", errors="replace").replace("\n", " ")
            return f"HTTP {e.code} {detail}"
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            return f"нет связи: {e}"

    # Заголовки запроса вместе с подписью AWS Signature V4 (регион R2 - "auto")
    def sign(self, method: str, url: str, headers: dict, body: bytes, now: datetime, region: str = "auto") -> dict:
        parsed = urllib.request.urlparse(url)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        day = now.strftime("%Y%m%d")
        payload_hash = hashlib.sha256(body).hexdigest()

        signed = {k.lower(): str(v).strip() for k, v in headers.items()}
        signed["host"] = parsed.netloc
        signed["x-amz-date"] = amz_date
        signed["x-amz-content-sha256"] = payload_hash
        names = sorted(signed)

        canonical = "\n".join([
            method,
            parsed.path or "/",
            parsed.query,
            "".join(f"{n}:{signed[n]}\n" for n in names),
            ";".join(names),
            payload_hash,
        ])
        scope = f"{day}/{region}/s3/aws4_request"
        to_sign = "\n".join([
            "AWS4-HMAC-SHA256",
            amz_date,
            scope,
            hashlib.sha256(canonical.encode()).hexdigest(),
        ])

        key = ("AWS4" + self.secret_access_key).encode()
        for part in (day, region, "s3", "aws4_request"):
            key = hmac.new(key, part.encode(), hashlib.sha256).digest()
        signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()

        result = {k: v for k, v in headers.items()}
        result["x-amz-date"] = amz_date
        result["x-amz-content-sha256"] = payload_hash
        result["Authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.access_key_id}/{scope}, "
            f"SignedHeaders={';'.join(names)}, Signature={signature}"
        )
        return result
