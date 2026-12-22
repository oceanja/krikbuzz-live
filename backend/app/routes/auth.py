"""POST /api/auth/signup, POST /api/auth/login, GET /api/auth/me."""
from __future__ import annotations

import asyncio

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field, field_validator

from ..security import User, current_user, dummy_verify, hash_password, make_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignupIn(BaseModel):
    # Any extra field (including "role") is ignored: every signup is a fan.
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    name: str = Field(min_length=1, max_length=40)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Name can't be blank")
        return v

    @field_validator("password")
    @classmethod
    def _pw(cls, v: str) -> str:
        if len(v.encode()) > 72:
            raise ValueError("Password is too long")
        return v


class LoginIn(BaseModel):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=200)


@router.post("/signup", status_code=201)
async def signup(body: SignupIn, request: Request):
    pool = request.app.state.pool
    try:
        row = await pool.fetchrow(
            """INSERT INTO users (email, password_hash, name, role) VALUES ($1, $2, $3, 'fan')
               RETURNING id, email, name, role""",
            body.email.lower(), await asyncio.to_thread(hash_password, body.password), body.name)
    except asyncpg.UniqueViolationError:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    user = User(**dict(row))
    return {"token": make_token(user), "user": user.public()}


@router.post("/login")
async def login(body: LoginIn, request: Request):
    row = await request.app.state.pool.fetchrow(
        "SELECT id, email, name, role, password_hash FROM users WHERE email = $1", body.email.strip().lower())
    if not row:
        await asyncio.to_thread(dummy_verify)
        raise HTTPException(status_code=401, detail="Wrong email or password")
    # bcrypt is slow on purpose; run it off the event loop so balls keep flowing.
    if not await asyncio.to_thread(verify_password, body.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    user = User(row["id"], row["email"], row["name"], row["role"])
    return {"token": make_token(user), "user": user.public()}


@router.get("/me")
async def me(user: User = Depends(current_user)):
    return {"user": user.public()}
