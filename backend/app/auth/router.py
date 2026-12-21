from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.auth.deps import client_ip, get_current_user
from app.core import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import hash_password, hash_token, new_session_token, password_problems, verify_password
from app.core import notify
from app.core.platform import platform
from app.models import AuditEvent, LoginAttempt, SessionToken, User, UserSettings

PENDING_TEXT = "Thanks! Your account is made and waits for the owner's approval. You can log in once it's approved."
SIGNUPS_PER_IP_HOUR = 5

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(max_length=128)
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Please enter your name.")
        return v


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    is_owner: bool = False
    status: str = "approved"


def user_out(u: User) -> UserOut:
    return UserOut(id=str(u.id), email=u.email, full_name=u.full_name, role=u.role, is_owner=u.role == "owner",
                   status="approved" if u.approved_at else "pending")


def _start_session(db: Session, user: User, request: Request, response: Response) -> None:
    s = get_settings()
    token = new_session_token()
    db.add(
        SessionToken(
            user_id=user.id,
            token_hash=hash_token(token),
            expires_at=datetime.now(timezone.utc) + timedelta(days=s.session_days),
            user_agent=(request.headers.get("user-agent") or "")[:300],
            ip_address=client_ip(request),
        )
    )
    response.set_cookie(
        s.session_cookie_name,
        token,
        max_age=s.session_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


def _valid_timezone(tz: str | None) -> str:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if not tz:
        return "Africa/Lagos"
    try:
        ZoneInfo(tz)
        return tz
    except (ZoneInfoNotFoundError, ValueError):
        return "Africa/Lagos"


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """The very first account on an empty site becomes the owner and is signed in. Everyone after that waits
    for the owner's approval (Admin page) and is not signed in."""
    problems = password_problems(body.password)
    if problems:
        raise HTTPException(422, "Password needs " + ", ".join(problems) + ".")
    email = body.email.lower()
    ip = client_ip(request)
    first = not db.scalar(select(User.id).limit(1))
    if not first:
        p = platform(db)
        if not p.signups_open:
            raise HTTPException(403, "Sign-ups are closed right now.")
        if ip:
            hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
            recent = db.scalar(select(func.count()).select_from(AuditEvent).where(
                AuditEvent.action == "user.registered", AuditEvent.ip_address == ip, AuditEvent.created_at > hour_ago)) or 0
            if recent >= SIGNUPS_PER_IP_HOUR:
                raise HTTPException(429, "Too many sign-ups from here. Please try again in an hour.")
    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise HTTPException(409, "An account with this email already exists. Please log in.")
    if not first and (db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0) >= platform(db).max_users:
        raise HTTPException(403, "MarketMind is full right now. Please try again later.")
    now = datetime.now(timezone.utc)
    user = User(email=email, full_name=body.full_name, password_hash=hash_password(body.password),
                role="owner" if first else "member", approved_at=now if first else None)
    user.settings = UserSettings(timezone=_valid_timezone(body.timezone))
    db.add(user)
    db.flush()
    audit.record(db, "user.registered", "auth", user.id, {"waiting": not first}, ip=ip)
    if first:
        _start_session(db, user, request, response)
        user.last_login_at = now
        db.commit()
        return user_out(user).model_dump()
    from app.core.platform import owner
    o = owner(db)
    if o:
        notify.alert(db, o.id, "signup", f"New sign-up: {user.full_name}",
                     f"{user.full_name} ({user.email}) wants to use MarketMind. Approve or block them on the Admin page.", "/app/admin",
                     tag="signup")
    db.commit()
    return {"status": "pending", "message": PENDING_TEXT}


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    email = body.email.lower()
    ip = client_ip(request)
    since = datetime.now(timezone.utc) - timedelta(minutes=s.lockout_minutes)
    last_success = db.scalar(select(func.max(LoginAttempt.created_at)).where(LoginAttempt.email == email, LoginAttempt.success.is_(True)))
    window_start = max(since, last_success) if last_success else since
    failures = db.scalar(
        select(func.count()).where(LoginAttempt.email == email, LoginAttempt.success.is_(False), LoginAttempt.created_at > window_start)
    )
    if failures >= s.max_failed_logins:
        raise HTTPException(429, f"Too many wrong attempts. Please wait {s.lockout_minutes} minutes and try again.")

    user = db.scalar(select(User).where(func.lower(User.email) == email))
    ok = verify_password(body.password, user.password_hash if user else None)
    db.add(LoginAttempt(email=email, success=bool(ok and user and user.is_active), ip_address=ip))
    if not ok or not user or not user.is_active:
        audit.record(db, "user.login_failed", "auth", user.id if user else None, {"email": email}, ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is not correct.")

    if user.approved_at is None:
        audit.record(db, "user.login_waiting", "auth", user.id, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is waiting for the owner's approval. You can log in once it's approved.")

    _start_session(db, user, request, response)
    user.last_login_at = datetime.now(timezone.utc)
    audit.record(db, "user.login", "auth", user.id, ip=ip)
    db.commit()
    return user_out(user)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.execute(update(SessionToken).where(SessionToken.id == request.state.session_id).values(revoked_at=datetime.now(timezone.utc)))
    audit.record(db, "user.logout", "auth", user.id, ip=client_ip(request))
    db.commit()
    response.delete_cookie(get_settings().session_cookie_name, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user_out(user)


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, request: Request, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Your current password is not correct.")
    problems = password_problems(body.new_password)
    if problems:
        raise HTTPException(422, "New password needs " + ", ".join(problems) + ".")
    user.password_hash = hash_password(body.new_password)
    # Log out every other device.
    db.execute(
        update(SessionToken)
        .where(SessionToken.user_id == user.id, SessionToken.id != request.state.session_id, SessionToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
    )
    audit.record(db, "user.password_changed", "auth", user.id, ip=client_ip(request))
    db.commit()
    response.status_code = 204
    return response
