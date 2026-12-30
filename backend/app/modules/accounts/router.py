from datetime import timedelta
from hashlib import scrypt
from hmac import compare_digest
from secrets import token_bytes, token_urlsafe

from app.core.dependencies import COOKIE, DB, Auth, digest
from app.modules.plans.models import utcnow
from app.modules.zpj_contracts import ContractError, CurrentUser, Schema
from fastapi import APIRouter, Request, Response
from pydantic import EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from .models import LoginSession, User

router = APIRouter(prefix="/api/v1", tags=["账号"])


class Credentials(Schema):
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)


class ProfileEdit(Schema):
    nickname: str = Field(min_length=1, max_length=64, pattern=r"\S")


class Registration(Credentials):
    nickname: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"\S"
    )


class PasswordEdit(Schema):
    old_password: str = Field(max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class DuplicateEmail(ContractError):
    status_code = 409


class InvalidLogin(ContractError):
    status_code = 401


def password_hash(password, salt=None):
    salt = salt or token_bytes(16)
    key = scrypt(
        password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024 * 1024
    )
    return salt.hex() + "." + key.hex()


def check_password(user, password):
    hashed = user.password_hash if user else ""
    salt = bytes.fromhex(hashed.split(".")[0]) if hashed else None
    if not compare_digest(password_hash(password, salt), hashed):
        raise InvalidLogin("invalid_credentials", "邮箱或密码不正确")


def issue_session(user, db, request, response):
    token = token_urlsafe(32)
    db.add(
        LoginSession(
            user_id=user.id,
            digest=digest(token),
            expires_at=utcnow() + timedelta(days=7),
        )
    )
    db.commit()
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=request.app.state.settings.secure_cookie,
        max_age=604800,
    )
    return CurrentUser(user_id=user.id, email=user.email, nickname=user.nickname)


@router.post("/auth/register", status_code=201)
def register(
    body: Registration, db: DB, request: Request, response: Response
) -> CurrentUser:
    user = User(
        email=body.email.lower(),
        nickname=body.nickname or body.email.split("@")[0],
        password_hash=password_hash(body.password),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        raise DuplicateEmail("email_exists", "该邮箱已注册") from exc
    return issue_session(user, db, request, response)


@router.post("/auth/login")
def login(
    body: Credentials, db: DB, request: Request, response: Response
) -> CurrentUser:
    user = db.scalar(select(User).filter_by(email=body.email.lower()))
    check_password(user, body.password)
    return issue_session(user, db, request, response)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DB, auth: Auth):
    db.execute(
        delete(LoginSession).where(
            LoginSession.digest == digest(request.cookies[COOKIE])
        )
    )
    db.commit()
    with request.app.state.model_lock:
        request.app.state.model_overrides.pop(auth.current_user.user_id, None)
    response.delete_cookie(COOKIE)


@router.get("/me")
def profile(auth: Auth) -> CurrentUser:
    return auth.current_user


@router.patch("/me")
def edit_me(body: ProfileEdit, auth: Auth, db: DB) -> CurrentUser:
    user = db.get(User, auth.current_user.user_id)
    user.nickname = body.nickname.strip()
    db.commit()
    return auth.current_user.model_copy(update={"nickname": user.nickname})


@router.post("/me/password")
def change_password(
    body: PasswordEdit, request: Request, response: Response, auth: Auth, db: DB
) -> CurrentUser:
    user = db.get(
        User, auth.current_user.user_id, with_for_update=True, populate_existing=True
    )
    check_password(user, body.old_password)
    user.password_hash = password_hash(body.new_password)
    db.execute(delete(LoginSession).filter_by(user_id=user.id))
    return issue_session(user, db, request, response)
