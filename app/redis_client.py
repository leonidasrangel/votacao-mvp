import json
import redis.asyncio as redis

from app.config import REDIS_URL, CHAVE_VOTANTES, CHAVE_PLACAR, CANAL_VOTOS, JOGADORES

_pool = redis.ConnectionPool.from_url(REDIS_URL, max_connections=200, decode_responses=True)
r = redis.Redis(connection_pool=_pool)

# --- Script Lua: garante ATOMICIDADE entre "checar se já votou" e "incrementar".
# Isso resolve a condição de corrida clássica de "check-then-act" mesmo com
# centenas de requisições concorrentes batendo no mesmo processo Redis.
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
    """
    Retorna:
      0        -> voto rejeitado (eleitor já havia votado)
      inteiro  -> novo total de votos do jogador (voto aceito)
    """
    resultado = await _votar_script(keys=[CHAVE_VOTANTES, CHAVE_PLACAR], args=[eleitor_id, jogador_id])
    resultado = int(resultado)

    if resultado > 0:
        # Publica o evento para que TODOS os workers/processos avisem seus
        # clientes WebSocket conectados (pub/sub = broadcast entre processos)
        placar_atual = await obter_placar()
        await r.publish(CANAL_VOTOS, json.dumps(placar_atual))

    return resultado


async def obter_placar():
    bruto = await r.hgetall(CHAVE_PLACAR)
    placar = {jogador["id"]: int(bruto.get(jogador["id"], 0)) for jogador in JOGADORES}
    return placar


async def total_de_votantes():
    return await r.scard(CHAVE_VOTANTES)
