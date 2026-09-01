import os

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
PARTIDA_ID = os.getenv("PARTIDA_ID", "final-2026")

# Senha para acessar a tela de cadastro (/admin.html) e os endpoints que alteram
# jogadores/times. Defina ADMIN_SENHA no ambiente antes de expor o app na rede.
ADMIN_SENHA = os.getenv("ADMIN_SENHA", "admin123")

# Limites do upload de imagens (fotos de jogadores e brasões de times). O
# navegador já reduz a imagem antes de enviar; o teto aqui é a última barreira.
MAX_FOTO_BYTES = int(os.getenv("MAX_FOTO_BYTES", 1_500_000))
TIPOS_FOTO_PERMITIDOS = {"image/jpeg", "image/png", "image/webp"}
PREFIXO_FOTO = "/api/fotos/"

CANAL_VOTOS = f"votos:{PARTIDA_ID}"          # canal pub/sub p/ sincronizar workers
CHAVE_VOTANTES = f"votantes:{PARTIDA_ID}"     # set de quem já votou (idempotência)
CHAVE_PLACAR = f"placar:{PARTIDA_ID}"         # hash jogador_id -> quantidade de votos
CHAVE_JOGADORES = f"jogadores:{PARTIDA_ID}"   # hash jogador_id -> JSON do jogador
CHAVE_TIMES = f"times:{PARTIDA_ID}"           # hash time_id -> JSON do time
CHAVE_CONTADOR_JOGADORES = f"contador:jogadores:{PARTIDA_ID}"
CHAVE_CONTADOR_TIMES = f"contador:times:{PARTIDA_ID}"
CHAVE_FOTOS = f"fotos:{PARTIDA_ID}"          # hash foto_id -> JSON {tipo, dados em base64}
