import logging
import time
from core.kernel.result import Result
from core.interfaces.i_user_repository import IUserRepository
from core.services.jwt_service import JwtService

logger = logging.getLogger(__name__)

# Perfil validado em cache por poucos segundos: o banco é remoto (~0,3 s por consulta) e cada clique da tela fazia
# essa busca. Desativar um usuário ou mudar o escopo dele vale em até _USER_TTL segundos.
_USER_TTL = 30.0
_user_cache: dict[str, tuple[float, dict]] = {}


def invalidate_user_cache(user_id: str | None = None) -> None:
    if user_id is None:
        _user_cache.clear()
    else:
        _user_cache.pop(user_id, None)


class ValidateTokenUseCase:
    """
    Valida o token Cognito e retorna o perfil completo do usuário
    buscado no banco — incluindo os campos de escopo (municipality_id,
    school_id, teacher_id) necessários para filtrar dados nas rotas.

    O JWT carrega apenas sub + role. Os dados de escopo nunca ficam
    no token; são sempre buscados da tabela user_profiles.
    """

    def __init__(self, jwt_service: JwtService, user_repository: IUserRepository):
        self.jwt = jwt_service
        self.user_repository = user_repository

    async def execute(self, access_token: str):
        payload = self.jwt.decode_token(access_token)
        if not payload or payload.get("type") != "access" or not payload.get("sub"):
            return Result.unauthorized("Token inválido ou expirado")
        cognito_sub = payload["sub"]

        hit = _user_cache.get(cognito_sub)
        if hit and time.monotonic() - hit[0] < _USER_TTL:
            return Result.ok(dict(hit[1]))
        user = await self.user_repository.get_by_id(cognito_sub)
        if not user:
            return Result.not_found("Usuário não encontrado")

        if not user["is_active"]:
            return Result.unauthorized("Usuário inativo")

        # Retorna o perfil completo — usado para construir o escopo
        # nos use cases sem nenhuma chamada adicional ao banco
        profile = {
            "user_id":         user["id"],
            "username":        user["username"],
            "full_name":       user["full_name"],
            "role":            user["role"],
            "municipality_id": user["municipality_id"],
            "school_id":       user["school_id"],
            "school_ids":      user.get("school_ids", []),
            "teacher_id":      user["teacher_id"],
            "is_active":       user["is_active"],
        }
        _user_cache[cognito_sub] = (time.monotonic(), profile)
        return Result.ok(dict(profile))
