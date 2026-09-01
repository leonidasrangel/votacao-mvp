import asyncio
import json
import logging
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator

from app.config import CANAL_VOTOS, MAX_FOTO_BYTES, PREFIXO_FOTO
from app.redis_client import registrar_voto, obter_placar, total_de_votantes, r
from app.ws_manager import gerenciador
from app.auth import exigir_admin
from app import cadastro_repo, fotos_repo

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("votacao")

app = FastAPI(title="Melhor Jogador da Partida - Votação em Tempo Real")


class VotoRequest(BaseModel):
    jogador_id: str
    eleitor_id: str


def _validar_endereco_de_imagem(valor: Optional[str]) -> Optional[str]:
    """Aceita uma foto enviada por upload (/api/fotos/...) ou um endereço http(s).

    A imagem é renderizada direto num <img src>, então recusar esquemas como
    data: e javascript: aqui evita que o cadastro vire vetor de injeção.
    """
    if valor is None:
        return None
    valor = valor.strip()
    if not valor:
        return None
    if valor.startswith(PREFIXO_FOTO):
        return valor
    if not valor.startswith(("http://", "https://")):
        raise ValueError("A imagem deve ser um upload ou um endereço http:// ou https://")
    return valor


class TimeRequest(BaseModel):
    nome: str = Field(min_length=1)
    cor: Optional[str] = None
    escudo_url: Optional[str] = None

    @field_validator("escudo_url")
    @classmethod
    def validar_escudo_url(cls, valor: Optional[str]) -> Optional[str]:
        return _validar_endereco_de_imagem(valor)


class JogadorRequest(BaseModel):
    nome: str = Field(min_length=1)
    numero: int = Field(gt=0)
    posicao: str = Field(min_length=1)
    time_id: Optional[str] = None
    foto_url: Optional[str] = None

    @field_validator("foto_url")
    @classmethod
    def validar_foto_url(cls, valor: Optional[str]) -> Optional[str]:
        return _validar_endereco_de_imagem(valor)


class FotoRequest(BaseModel):
    # data URL (`data:image/jpeg;base64,...`) gerada pelo navegador depois de
    # redimensionar a imagem escolhida. O teto é folgado em relação a
    # MAX_FOTO_BYTES porque base64 infla o conteúdo em ~33%.
    dados: str = Field(min_length=1, max_length=int(MAX_FOTO_BYTES * 1.4) + 100)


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
    return await cadastro_repo.listar_jogadores()

@app.get("/api/times")
async def listar_times():
    return await cadastro_repo.listar_times()

@app.get("/api/fotos/{foto_id}")
async def obter_foto(foto_id: str):
    """Serve uma imagem enviada pelo administrador.

    O id é sorteado a cada upload e nunca é reaproveitado, então a resposta pode
    ser cacheada para sempre — trocar a foto do jogador gera outra URL.
    """
    foto = await fotos_repo.obter_foto(foto_id)
    if not foto:
        raise HTTPException(status_code=404, detail="Imagem não encontrada")
    tipo, conteudo = foto
    return Response(
        content=conteudo,
        media_type=tipo,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@app.post("/api/votar")
async def votar(voto: VotoRequest):
    ids_validos = {j["id"] for j in await cadastro_repo.listar_jogadores()}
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


@app.post("/api/admin/verificar-senha")
async def verificar_senha(_: None = Depends(exigir_admin)):
    return {"ok": True}


@app.post("/api/admin/fotos", status_code=201)
async def enviar_foto(dados: FotoRequest, _: None = Depends(exigir_admin)):
    """Guarda a imagem e devolve a URL para gravar no cadastro do jogador/time."""
    try:
        url = await fotos_repo.salvar_data_url(dados.dados)
    except fotos_repo.FotoInvalida as erro:
        raise HTTPException(status_code=400, detail=str(erro))
    return {"url": url}


@app.post("/api/admin/times", status_code=201)
async def criar_time(dados: TimeRequest, _: None = Depends(exigir_admin)):
    return await cadastro_repo.criar_time(dados.nome, dados.cor, dados.escudo_url)


@app.put("/api/admin/times/{time_id}")
async def atualizar_time(time_id: str, dados: TimeRequest, _: None = Depends(exigir_admin)):
    time = await cadastro_repo.atualizar_time(time_id, dados.nome, dados.cor, dados.escudo_url)
    if not time:
        raise HTTPException(status_code=404, detail="Time não encontrado")
    return time


@app.delete("/api/admin/times/{time_id}")
async def remover_time(time_id: str, _: None = Depends(exigir_admin)):
    if not await cadastro_repo.remover_time(time_id):
        raise HTTPException(status_code=404, detail="Time não encontrado")
    return {"status": "ok"}


@app.post("/api/admin/jogadores", status_code=201)
async def criar_jogador(dados: JogadorRequest, _: None = Depends(exigir_admin)):
    if dados.time_id and not await cadastro_repo.obter_time(dados.time_id):
        raise HTTPException(status_code=400, detail="time_id inválido")
    return await cadastro_repo.criar_jogador(
        dados.nome, dados.numero, dados.posicao, dados.time_id, dados.foto_url
    )


@app.put("/api/admin/jogadores/{jogador_id}")
async def atualizar_jogador(jogador_id: str, dados: JogadorRequest, _: None = Depends(exigir_admin)):
    if dados.time_id and not await cadastro_repo.obter_time(dados.time_id):
        raise HTTPException(status_code=400, detail="time_id inválido")
    jogador = await cadastro_repo.atualizar_jogador(
        jogador_id, dados.nome, dados.numero, dados.posicao, dados.time_id, dados.foto_url
    )
    if not jogador:
        raise HTTPException(status_code=404, detail="Jogador não encontrado")
    return jogador


@app.delete("/api/admin/jogadores/{jogador_id}")
async def remover_jogador(jogador_id: str, _: None = Depends(exigir_admin)):
    if not await cadastro_repo.remover_jogador(jogador_id):
        raise HTTPException(status_code=404, detail="Jogador não encontrado")
    return {"status": "ok"}


@app.middleware("http")
async def sem_cache_em_estaticos(request, call_next):
    resposta = await call_next(request)
    paginas = ("/", "/dashboard.html", "/admin.html", "/estilo.css")
    if request.url.path in paginas or request.url.path.startswith("/static"):
        resposta.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resposta

app.mount("/", StaticFiles(directory="static", html=True), name="static")
