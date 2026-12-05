import asyncio
import time
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Optional
from dotenv import load_dotenv
from supabase import create_client

_executor = ThreadPoolExecutor(max_workers=4)

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
SUPABASE_BUCKET = os.getenv("SUPABASE_BUCKET", "agents-buket")

# Signed URL validity in seconds (24 h — long enough for in-page display)
SIGNED_URL_EXPIRY = 86400
_signed_cache: dict[str, tuple[str, float]] = {}  # chave -> (url assinada, expira em)


class StorageService:
    def __init__(self):
        self._client = None

    def _get_client(self):
        if self._client is None:
            self._client = create_client(SUPABASE_URL, SUPABASE_KEY)
        return self._client

    def upload(self, object_key: str, content: bytes, content_type: str) -> str:
        """Uploads bytes to Supabase Storage. Returns a signed URL valid for 24 h."""
        client = self._get_client()
        client.storage.from_(SUPABASE_BUCKET).upload(
            path=object_key,
            file=content,
            file_options={"content-type": content_type, "upsert": "true"},
        )
        return self.create_signed_url(object_key) or self.public_url(object_key)

    def create_signed_url(self, object_key: str, expires_in: int = SIGNED_URL_EXPIRY) -> Optional[str]:
        """Returns a signed URL valid for `expires_in` seconds, or None on error."""
        try:
            client = self._get_client()
            response = client.storage.from_(SUPABASE_BUCKET).create_signed_url(
                path=object_key,
                expires_in=expires_in,
            )
            if isinstance(response, str):
                return response
            if isinstance(response, dict):
                return response.get("signedURL") or response.get("signedUrl") or response.get("data", {}).get("signedUrl")
        except Exception:
            pass
        return None

    def create_signed_urls_batch(self, object_keys: list[str], expires_in: int = SIGNED_URL_EXPIRY) -> dict[str, str]:
        """Generate signed URLs for multiple keys in a single Supabase API call."""
        if not object_keys:
            return {}
        try:
            client = self._get_client()
            response = client.storage.from_(SUPABASE_BUCKET).create_signed_urls(
                paths=object_keys,
                expires_in=expires_in,
            )
            result: dict[str, str] = {}
            items = response if isinstance(response, list) else (response or {}).get("data", [])
            for item in (items or []):
                if isinstance(item, dict):
                    key = item.get("path") or item.get("key") or ""
                    url = item.get("signedURL") or item.get("signedUrl") or ""
                    if key and url:
                        result[key] = url
            return result
        except Exception:
            # Fall back to individual calls if batch isn't supported
            return {k: (self.create_signed_url(k, expires_in) or "") for k in object_keys}

    async def create_signed_urls_batch_async(self, object_keys: list[str]) -> dict[str, str]:
        """Async wrapper — runs the synchronous Supabase call in a thread pool.

        URLs assinadas valem 24 h: ficam em cache na memória e são reaproveitadas enquanto faltar mais de 1 h para
        expirarem. Assinar no Supabase custa ~0,7 s por chamada e era o que deixava lento abrir um card do Kanban."""
        now = time.time()
        out = {k: _signed_cache[k][0] for k in object_keys if k in _signed_cache and _signed_cache[k][1] - now > 3600}
        missing = [k for k in dict.fromkeys(object_keys) if k not in out]
        if missing:
            loop = asyncio.get_event_loop()
            fresh = await loop.run_in_executor(_executor, self.create_signed_urls_batch, missing)
            for k, url in fresh.items():
                if url:
                    _signed_cache[k] = (url, now + SIGNED_URL_EXPIRY)
                out[k] = url
        return out

    def delete(self, object_key: str) -> bool:
        _signed_cache.pop(object_key, None)
        try:
            client = self._get_client()
            client.storage.from_(SUPABASE_BUCKET).remove([object_key])
            return True
        except Exception:
            return False

    def download(self, object_key: str) -> bytes:
        """Baixa o conteúdo do arquivo do storage."""
        return self._get_client().storage.from_(SUPABASE_BUCKET).download(object_key)

    def public_url(self, object_key: str) -> str:
        return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_BUCKET}/{object_key}"

    @property
    def bucket(self) -> str:
        return SUPABASE_BUCKET
