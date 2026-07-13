import asyncio
import json
import logging

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.config import JOGADORES, CANAL_VOTOS
from app.redis_client import registrar_voto, obter_placar, total_de_votantes, r
from app.ws_manager import gerenciador

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("votacao")

app = FastAPI(title="Melhor Jogador da Partida - Votação em Tempo Real")


class VotoRequest(BaseModel):
    jogador_id: str
    eleitor_id: str  

@app.on_event("startup")
async def iniciar_listener_pubsub():
    asyncio.create_task(_escutar_votos())

async def _escutar_votos():
    pubsub = r.pubsub()
    await pubsub.subscribe(CANAL_VOTOS)
    log.info("Assinando canal pub/sub %s", CANAL_VOTOS)
    async for mensagem in pubsub.listen():
        if mensagem["type"] != "message":
            continue
        placar = json.loads(mensagem["data"])
        await gerenciador.broadcast({"tipo": "placar_atualizado", "placar": placar})

@app.get("/api/jogadores")
async def listar_jogadores():
    return JOGADORES

@app.post("/api/votar")
async def votar(voto: VotoRequest):
    ids_validos = {j["id"] for j in JOGADORES}
    if voto.jogador_id not in ids_validos:
        raise HTTPException(status_code=400, detail="jogador_id inválido")
    if not voto.eleitor_id or len(voto.eleitor_id) < 4:
        raise HTTPException(status_code=400, detail="eleitor_id inválido")

    resultado = await registrar_voto(voto.eleitor_id, voto.jogador_id)

    if resultado == 0:
        raise HTTPException(status_code=409, detail="Este eleitor já votou nesta partida")

    return {"status": "ok", "jogador_id": voto.jogador_id, "total_do_jogador": resultado}


@app.get("/api/resultado")
async def resultado():
    placar = await obter_placar()
    total = await total_de_votantes()
    return {"placar": placar, "total_votantes": total}

@app.websocket("/ws/resultado")
async def ws_resultado(ws: WebSocket):
    await gerenciador.conectar(ws)
    try:
        placar = await obter_placar()
        await ws.send_json({"tipo": "placar_atualizado", "placar": placar})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await gerenciador.desconectar(ws)


@app.middleware("http")
async def sem_cache_em_estaticos(request, call_next):
    resposta = await call_next(request)
    if request.url.path in ("/", "/dashboard.html") or request.url.path.startswith("/static"):
        resposta.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resposta

app.mount("/", StaticFiles(directory="static", html=True), name="static")
