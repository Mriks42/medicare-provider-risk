"""Investigator login: argon2 password hashes, short-lived HS256 JWTs (JWT_SECRET from the
environment), and the FastAPI dependency that resolves the current user."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from mpr_api.deps import get_session
from mpr_common.models import User
from mpr_common.settings import get_settings

ALGORITHM = "HS256"
ISSUER = "mpr-api"
_hasher = PasswordHash.recommended()
_bearer = HTTPBearer(auto_error=False)
# Verifying against a throwaway hash when the email is unknown keeps response times equal,
# so the login can't be used to find out which emails have accounts.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password, password_hash)
    except Exception:
        return False


def _secret() -> str:
    secret = get_settings().jwt_secret
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET is missing or shorter than 32 characters")
    return secret


def create_token(user: User, now: datetime | None = None) -> tuple[str, datetime]:
    now = now or datetime.now(UTC)
    expires = now + timedelta(minutes=get_settings().jwt_expires_minutes)
    claims = {
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "iss": ISSUER,
        "iat": now,
        "exp": expires,
    }
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM), expires


def decode_token(token: str) -> dict[str, Any]:
    return jwt.decode(
        token, _secret(), algorithms=[ALGORITHM], issuer=ISSUER, options={"require": ["exp", "sub"]}
    )


def authenticate(session: Session, email: str, password: str) -> User | None:
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or not user.is_active:
        verify_password(password, _DUMMY_HASH)
        return None
    try:
        valid, updated_hash = _hasher.verify_and_update(password, user.password_hash)
    except Exception:
        valid, updated_hash = False, None
    if not valid:
        return None
    if updated_hash:  # the hashing parameters were raised since this hash was made
        user.password_hash = updated_hash
    user.last_login_at = datetime.now(UTC)
    return user


_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not signed in or the session expired",
    headers={"WWW-Authenticate": "Bearer"},
)


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    session: Annotated[Session, Depends(get_session)],
) -> User:
    if credentials is None:
        raise _UNAUTHORIZED
    try:
        claims = decode_token(credentials.credentials)
    except jwt.PyJWTError:
        raise _UNAUTHORIZED from None
    user = session.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise _UNAUTHORIZED
    return user


CurrentUser = Annotated[User, Depends(current_user)]
