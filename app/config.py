import os

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Identificador da partida atual (permite reaproveitar o Redis para vários jogos)
PARTIDA_ID = os.getenv("PARTIDA_ID", "final-2026")

# Jogadores/candidatos a "Melhor da Partida". Em produção isso poderia vir de um
# cadastro/admin, mas para o escopo da disciplina um JSON estático é suficiente.
JOGADORES = [
    {"id": "10", "nome": "Rangel", "numero": 10, "posicao": "Meio-campo"},
    {"id": "7",  "nome": "Leonidas",  "numero": 7,  "posicao": "Atacante"},
    {"id": "1",  "nome": "Joao",  "numero": 1,  "posicao": "Goleiro"},
    {"id": "5",  "nome": "Igor",   "numero": 5,  "posicao": "Zagueiro"},
]

CANAL_VOTOS = f"votos:{PARTIDA_ID}"          # canal pub/sub p/ sincronizar workers
CHAVE_VOTANTES = f"votantes:{PARTIDA_ID}"     # set de quem já votou (idempotência)
CHAVE_PLACAR = f"placar:{PARTIDA_ID}"         # hash jogador_id -> quantidade de votos
