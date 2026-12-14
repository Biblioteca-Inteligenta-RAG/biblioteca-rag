from fastapi import APIRouter, Header

from src.backend import services
from src.core.api_schemas import AccessProfileDTO

router = APIRouter()


@router.get("/access/me", response_model=AccessProfileDTO)
def access_me(x_access_token: str | None = Header(default=None)):
    """Profilul de acces al sesiunii curente (fără token: stratul PUBLIC)."""
    return AccessProfileDTO.from_context(services.resolve_access(x_access_token))
