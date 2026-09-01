import json
from typing import Optional

from app.redis_client import r
from app.config import (
    CHAVE_JOGADORES,
    CHAVE_TIMES,
    CHAVE_PLACAR,
    CHAVE_CONTADOR_JOGADORES,
    CHAVE_CONTADOR_TIMES,
    JOGADORES_SEED,
)


async def migrar_seed_se_vazio():
    """Popula o Redis com o elenco inicial na primeira execução (hash de jogadores ainda vazio)."""
    if await r.exists(CHAVE_JOGADORES):
        return
    maior_id = 0
    mapeamento = {}
    for jogador in JOGADORES_SEED:
        mapeamento[jogador["id"]] = json.dumps(jogador)
        if jogador["id"].isdigit():
            maior_id = max(maior_id, int(jogador["id"]))
    if mapeamento:
        await r.hset(CHAVE_JOGADORES, mapping=mapeamento)
    await r.setnx(CHAVE_CONTADOR_JOGADORES, maior_id)


async def listar_times() -> list[dict]:
    bruto = await r.hgetall(CHAVE_TIMES)
    times = [json.loads(v) for v in bruto.values()]
    times.sort(key=lambda t: t["nome"].lower())
    return times


async def obter_time(time_id: str) -> Optional[dict]:
    bruto = await r.hget(CHAVE_TIMES, time_id)
    return json.loads(bruto) if bruto else None


async def criar_time(nome: str, cor: Optional[str]) -> dict:
    novo_id = str(await r.incr(CHAVE_CONTADOR_TIMES))
    time = {"id": novo_id, "nome": nome, "cor": cor}
    await r.hset(CHAVE_TIMES, novo_id, json.dumps(time))
    return time


async def atualizar_time(time_id: str, nome: str, cor: Optional[str]) -> Optional[dict]:
    if not await r.hexists(CHAVE_TIMES, time_id):
        return None
    time = {"id": time_id, "nome": nome, "cor": cor}
    await r.hset(CHAVE_TIMES, time_id, json.dumps(time))
    return time


async def remover_time(time_id: str) -> bool:
    removido = await r.hdel(CHAVE_TIMES, time_id)
    if not removido:
        return False
    # jogadores do time removido ficam sem time, mas continuam cadastrados
    for jogador in await listar_jogadores():
        if jogador.get("time_id") == time_id:
            jogador["time_id"] = None
            await r.hset(CHAVE_JOGADORES, jogador["id"], json.dumps(jogador))
    return True


async def listar_jogadores() -> list[dict]:
    bruto = await r.hgetall(CHAVE_JOGADORES)
    jogadores = [json.loads(v) for v in bruto.values()]
    jogadores.sort(key=lambda j: j["numero"])
    return jogadores


async def obter_jogador(jogador_id: str) -> Optional[dict]:
    bruto = await r.hget(CHAVE_JOGADORES, jogador_id)
    return json.loads(bruto) if bruto else None


async def criar_jogador(
    nome: str, numero: int, posicao: str, time_id: Optional[str], foto_url: Optional[str] = None
) -> dict:
    novo_id = str(await r.incr(CHAVE_CONTADOR_JOGADORES))
    jogador = {
        "id": novo_id,
        "nome": nome,
        "numero": numero,
        "posicao": posicao,
        "time_id": time_id,
        "foto_url": foto_url,
    }
    await r.hset(CHAVE_JOGADORES, novo_id, json.dumps(jogador))
    return jogador


async def atualizar_jogador(
    jogador_id: str,
    nome: str,
    numero: int,
    posicao: str,
    time_id: Optional[str],
    foto_url: Optional[str] = None,
) -> Optional[dict]:
    if not await r.hexists(CHAVE_JOGADORES, jogador_id):
        return None
    jogador = {
        "id": jogador_id,
        "nome": nome,
        "numero": numero,
        "posicao": posicao,
        "time_id": time_id,
        "foto_url": foto_url,
    }
    await r.hset(CHAVE_JOGADORES, jogador_id, json.dumps(jogador))
    return jogador


async def remover_jogador(jogador_id: str) -> bool:
    removido = await r.hdel(CHAVE_JOGADORES, jogador_id)
    if not removido:
        return False
    await r.hdel(CHAVE_PLACAR, jogador_id)
    return True
