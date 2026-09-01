"""Armazenamento das imagens enviadas pelo administrador (fotos de jogadores e
brasões de times).

As imagens vivem no Redis, e não no disco, porque o app roda com vários workers
e, no Render, o sistema de arquivos é efêmero — o que é gravado em disco some no
próximo deploy. O Redis já é o estado compartilhado entre os workers, então a
imagem enviada por um worker é servida por qualquer outro.

Como o cliente Redis está configurado com `decode_responses=True` (tudo entra e
sai como texto), os bytes são guardados em base64 e decodificados só na hora de
responder o GET.
"""

import base64
import binascii
import json
import re
import uuid
from typing import Optional

from app.config import (
    CHAVE_FOTOS,
    MAX_FOTO_BYTES,
    PREFIXO_FOTO,
    TIPOS_FOTO_PERMITIDOS,
)
from app.redis_client import r

_DATA_URL = re.compile(r"^data:(image/[a-z]+);base64,(.+)$", re.IGNORECASE | re.DOTALL)
_ID_VALIDO = re.compile(r"^[0-9a-f]{32}$")


class FotoInvalida(ValueError):
    """Imagem recusada (formato desconhecido, base64 quebrado ou grande demais)."""


def eh_foto_interna(url: Optional[str]) -> bool:
    return bool(url) and url.startswith(PREFIXO_FOTO)


def _id_da_url(url: str) -> Optional[str]:
    foto_id = url[len(PREFIXO_FOTO):]
    return foto_id if _ID_VALIDO.match(foto_id) else None


async def salvar_data_url(data_url: str) -> str:
    """Recebe `data:image/jpeg;base64,...` e devolve a URL interna da imagem."""
    correspondencia = _DATA_URL.match(data_url.strip())
    if not correspondencia:
        raise FotoInvalida("Envie uma imagem em formato data:image/...;base64,")

    tipo = correspondencia.group(1).lower()
    if tipo not in TIPOS_FOTO_PERMITIDOS:
        raise FotoInvalida("Formato aceito: JPEG, PNG ou WebP.")

    conteudo_b64 = correspondencia.group(2)
    try:
        bytes_imagem = base64.b64decode(conteudo_b64, validate=True)
    except (binascii.Error, ValueError):
        raise FotoInvalida("Não foi possível ler a imagem enviada.")

    if not bytes_imagem:
        raise FotoInvalida("Imagem vazia.")
    if len(bytes_imagem) > MAX_FOTO_BYTES:
        limite_mb = MAX_FOTO_BYTES / 1_000_000
        raise FotoInvalida(f"Imagem grande demais (limite de {limite_mb:.1f} MB).")

    foto_id = uuid.uuid4().hex
    await r.hset(CHAVE_FOTOS, foto_id, json.dumps({"tipo": tipo, "dados": conteudo_b64}))
    return PREFIXO_FOTO + foto_id


async def obter_foto(foto_id: str) -> Optional[tuple[str, bytes]]:
    if not _ID_VALIDO.match(foto_id):
        return None
    bruto = await r.hget(CHAVE_FOTOS, foto_id)
    if not bruto:
        return None
    registro = json.loads(bruto)
    return registro["tipo"], base64.b64decode(registro["dados"])


async def remover_foto(url: Optional[str]) -> None:
    """Apaga a imagem se ela for um upload nosso. URLs http(s) externas são ignoradas."""
    if not eh_foto_interna(url):
        return
    foto_id = _id_da_url(url)
    if foto_id:
        await r.hdel(CHAVE_FOTOS, foto_id)


async def remover_foto_substituida(url_antiga: Optional[str], url_nova: Optional[str]) -> None:
    """Faz a limpeza depois de uma edição: a imagem antiga só é apagada se saiu de cena."""
    if url_antiga and url_antiga != url_nova:
        await remover_foto(url_antiga)
