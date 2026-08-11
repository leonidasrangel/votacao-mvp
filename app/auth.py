import secrets

from fastapi import Header, HTTPException

from app.config import ADMIN_SENHA


async def exigir_admin(x_admin_senha: str = Header(default="")):
    if not secrets.compare_digest(x_admin_senha, ADMIN_SENHA):
        raise HTTPException(status_code=401, detail="Senha de administrador inválida")
