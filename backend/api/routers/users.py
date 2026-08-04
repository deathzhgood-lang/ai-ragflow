from fastapi import APIRouter, Depends

from backend.api.dependencies import service, viewer
from backend.core.auth import Principal
from backend.core.schemas import UserView


router = APIRouter(tags=["Users"])


@router.get("/api/users/me", response_model=UserView)
def current_user(principal: Principal = Depends(viewer)) -> UserView:
    user = service.db.get_user(principal.user_id)
    return UserView(**user)
