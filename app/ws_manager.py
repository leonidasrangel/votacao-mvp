import asyncio
from fastapi import WebSocket

class GerenciadorWebSocket:

    def __init__(self):
        self._conexoes: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def conectar(self, ws: WebSocket):
        await ws.accept()
        async with self._lock:
            self._conexoes.add(ws)

    async def desconectar(self, ws: WebSocket):
        async with self._lock:
            self._conexoes.discard(ws)

    async def broadcast(self, mensagem: dict):
        mortas = []
        async with self._lock:
            alvos = list(self._conexoes)
        for ws in alvos:
            try:
                await ws.send_json(mensagem)
            except Exception:
                mortas.append(ws)
        if mortas:
            async with self._lock:
                for ws in mortas:
                    self._conexoes.discard(ws)

gerenciador = GerenciadorWebSocket()
