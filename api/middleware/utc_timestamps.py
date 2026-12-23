"""Marca como UTC ("Z") as datas com hora que saem da API sem fuso.

O banco grava em UTC em colunas sem fuso; sem o "Z", o navegador lê como hora local.
A conversão é só na saída: os objetos datetime dentro do Python continuam como estão.
Datas sem hora ("2026-12-23") e texto livre não são alterados.
"""
import re

# valor JSON inteiro no formato data+hora sem fuso (seguido de fim de valor, nunca chave)
_NAIVE = re.compile(rb'(?<!\\)"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)"(?=\s*[,}\]])')


def mark_utc(body: bytes) -> bytes:
    return _NAIVE.sub(rb'"\1Z"', body)


class UtcTimestampsMiddleware:
    """ASGI puro: só junta o corpo de respostas application/json; o resto (SSE, arquivos) passa direto."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        start, chunks = None, []

        async def wrapper(message):
            nonlocal start
            if message["type"] == "http.response.start":
                headers = dict(message.get("headers") or [])
                if headers.get(b"content-type", b"").startswith(b"application/json"):
                    start = message
                    return
            elif start is not None and message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
                if message.get("more_body"):
                    return
                body = mark_utc(b"".join(chunks))
                headers = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
                headers.append((b"content-length", str(len(body)).encode()))
                await send({**start, "headers": headers})
                message = {"type": "http.response.body", "body": body}
            await send(message)

        await self.app(scope, receive, wrapper)
