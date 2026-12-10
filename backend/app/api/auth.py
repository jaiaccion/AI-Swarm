from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.deps import ROLES, check_credentials, current_user, make_token
from app.core import audit

router = APIRouter(prefix="/auth", tags=["auth"])


class Login(BaseModel):
    username: str
    password: str


@router.post("/login")
async def login(body: Login):
    if not check_credentials(body.username, body.password):
        await audit.record(body.username[:50], "auth.login_failed", "user", body.username[:50])
        raise HTTPException(401, "Invalid username or password")
    await audit.record(body.username, "auth.login", "user", body.username)
    return {"access_token": make_token(body.username), "user": {"username": body.username, "roles": ROLES}}


@router.get("/me")
async def me(user=Depends(current_user)):
    return user
