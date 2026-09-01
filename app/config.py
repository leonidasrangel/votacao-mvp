import os

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
PARTIDA_ID = os.getenv("PARTIDA_ID", "final-2026")

# Senha para acessar a tela de cadastro (/admin.html) e os endpoints que alteram
# jogadores/times. Defina ADMIN_SENHA no ambiente antes de expor o app na rede.
ADMIN_SENHA = os.getenv("ADMIN_SENHA", "admin123")

# Carga inicial (seed): só é usada uma vez, para popular o Redis na primeira
# execução. Depois disso o cadastro real vive no Redis e é editado via /admin.html.
JOGADORES_SEED = [
    {"id": "10", "nome": "Rangel",   "numero": 10, "posicao": "Meio-campo", "time_id": None, "foto_url": None},
    {"id": "7",  "nome": "Leonidas", "numero": 7,  "posicao": "Atacante",   "time_id": None, "foto_url": None},
    {"id": "1",  "nome": "Joao",     "numero": 1,  "posicao": "Goleiro",    "time_id": None, "foto_url": None},
    {"id": "5",  "nome": "Igor",     "numero": 5,  "posicao": "Zagueiro",   "time_id": None, "foto_url": None},
]

CANAL_VOTOS = f"votos:{PARTIDA_ID}"          # canal pub/sub p/ sincronizar workers
CHAVE_VOTANTES = f"votantes:{PARTIDA_ID}"     # set de quem já votou (idempotência)
CHAVE_PLACAR = f"placar:{PARTIDA_ID}"         # hash jogador_id -> quantidade de votos
CHAVE_JOGADORES = f"jogadores:{PARTIDA_ID}"   # hash jogador_id -> JSON do jogador
CHAVE_TIMES = f"times:{PARTIDA_ID}"           # hash time_id -> JSON do time
CHAVE_CONTADOR_JOGADORES = f"contador:jogadores:{PARTIDA_ID}"
CHAVE_CONTADOR_TIMES = f"contador:times:{PARTIDA_ID}"
