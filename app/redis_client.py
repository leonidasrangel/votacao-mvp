import json
import redis.asyncio as redis

from app.config import REDIS_URL, CHAVE_VOTANTES, CHAVE_PLACAR, CANAL_VOTOS

_pool = redis.ConnectionPool.from_url(REDIS_URL, max_connections=200, decode_responses=True)
r = redis.Redis(connection_pool=_pool)

# script LUA garante atomicidade
_VOTAR_LUA = """
local votantes_key = KEYS[1]
local placar_key   = KEYS[2]
local eleitor_id    = ARGV[1]
local jogador_id    = ARGV[2]

if redis.call('SISMEMBER', votantes_key, eleitor_id) == 1 then
    return 0  -- já votou, voto rejeitado
end

redis.call('SADD', votantes_key, eleitor_id)
local novo_total = redis.call('HINCRBY', placar_key, jogador_id, 1)
return novo_total
"""

_votar_script = r.register_script(_VOTAR_LUA)


async def registrar_voto(eleitor_id: str, jogador_id: str):
    resultado = await _votar_script(keys=[CHAVE_VOTANTES, CHAVE_PLACAR], args=[eleitor_id, jogador_id])
    resultado = int(resultado)

    if resultado > 0:
        placar_atual = await obter_placar()
        await r.publish(CANAL_VOTOS, json.dumps(placar_atual))

    return resultado

async def obter_placar():
    from app.cadastro_repo import listar_jogadores  # import tardio evita ciclo com cadastro_repo

    bruto = await r.hgetall(CHAVE_PLACAR)
    jogadores = await listar_jogadores()
    placar = {jogador["id"]: int(bruto.get(jogador["id"], 0)) for jogador in jogadores}
    return placar

async def total_de_votantes():
    return await r.scard(CHAVE_VOTANTES)
