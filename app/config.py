import os

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
PARTIDA_ID = os.getenv("PARTIDA_ID", "final-2026")
JOGADORES = [
    {"id": "10", "nome": "Rangel", "numero": 10, "posicao": "Meio-campo"},
    {"id": "7",  "nome": "Leonidas",  "numero": 7,  "posicao": "Atacante"},
    {"id": "1",  "nome": "Joao",  "numero": 1,  "posicao": "Goleiro"},
    {"id": "5",  "nome": "Igor",   "numero": 5,  "posicao": "Zagueiro"},
]

CANAL_VOTOS = f"votos:{PARTIDA_ID}"          # canal pub/sub p/ sincronizar workers
CHAVE_VOTANTES = f"votantes:{PARTIDA_ID}"     # set de quem já votou (idempotência)
CHAVE_PLACAR = f"placar:{PARTIDA_ID}"         # hash jogador_id -> quantidade de votos
