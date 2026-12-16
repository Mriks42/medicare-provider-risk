"""Login and the current user."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from mpr_api.auth import CurrentUser, authenticate, create_token
from mpr_api.deps import get_session

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


def user_view(user: Any) -> dict[str, Any]:
    return {"id": user.id, "email": user.email, "name": user.name, "role": user.role}


@router.post("/login")
def login(
    request: LoginRequest, session: Annotated[Session, Depends(get_session)]
) -> dict[str, Any]:
    user = authenticate(session, request.email, request.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong email or password"
        )
    token, expires = create_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_at": expires,
        "user": user_view(user),
    }


@router.get("/me")
def me(user: CurrentUser) -> dict[str, Any]:
    return user_view(user)
