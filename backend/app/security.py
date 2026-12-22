"""Password hashing, JWT tokens and the FastAPI dependencies that enforce roles.

Roles are only ever read from the database row, never from the token or request body,
so demoting a user takes effect on their next request.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request

from .config import settings


@dataclass
class User:
    id: int
    email: str
    name: str
    role: str

    def public(self) -> dict:
        return {"id": self.id, "email": self.email, "name": self.name, "role": self.role}


def hash_password(password: str) -> str:
    # bcrypt only reads the first 72 bytes; we cap passwords at 72 bytes in validation.
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


# A real hash to compare against when the email is unknown, so login takes the
# same time whether or not the account exists.
_DUMMY_HASH = bcrypt.hashpw(b"timing-equaliser", bcrypt.gensalt(rounds=12)).decode()


def dummy_verify() -> None:
    verify_password("not-the-password", _DUMMY_HASH)


def make_token(user: User) -> str:
    now = int(time.time())
    payload = {"sub": str(user.id), "iat": now, "exp": now + settings.jwt_ttl_hours * 3600}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def _unauthorized(msg: str = "Log in to do this") -> HTTPException:
    return HTTPException(status_code=401, detail=msg, headers={"WWW-Authenticate": "Bearer"})


def _bearer(request: Request) -> str | None:
    h = request.headers.get("authorization", "")
    if h[:7].lower() == "bearer " and h[7:].strip():
        return h[7:].strip()
    return None


async def _load_user(request: Request, token: str) -> User:
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
        uid = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise _unauthorized("Your session has expired. Log in again")
    row = await request.app.state.pool.fetchrow(
        "SELECT id, email, name, role FROM users WHERE id = $1", uid
    )
    if not row:
        raise _unauthorized("Your session has expired. Log in again")
    return User(**dict(row))


async def current_user(request: Request) -> User:
    token = _bearer(request)
    if not token:
        raise _unauthorized()
    return await _load_user(request, token)


async def optional_user(request: Request) -> User | None:
    token = _bearer(request)
    if not token:
        return None
    try:
        return await _load_user(request, token)
    except HTTPException:
        return None


async def require_fan(user: User = Depends(current_user)) -> User:
    # Admins may use fan features too; the point is that a login is required.
    return user


async def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admins only")
    return user
