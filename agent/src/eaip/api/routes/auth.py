"""
Authentication Endpoints

POST /api/v1/auth/login   - Login with email/password → JWT tokens
POST /api/v1/auth/refresh - Refresh access token
POST /api/v1/auth/logout  - Invalidate refresh token
GET  /api/v1/auth/me      - Get current user info
"""

from datetime import datetime, timedelta
from typing import Annotated, Optional

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, status
from jose import jwt, JWTError
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from ...config import settings
from ...db.database import get_db
from ...db.models import User

router = APIRouter()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class LoginRequest(BaseModel):
    """Login request schema."""
    email: EmailStr
    password: str = Field(..., min_length=1)


class TokenResponse(BaseModel):
    """Token response schema."""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshRequest(BaseModel):
    """Refresh token request schema."""
    refresh_token: str


class UserResponse(BaseModel):
    """User response schema."""
    id: str
    email: str
    name: str
    department: str
    role_title: str
    role_level: int
    access_level: str
    is_super_admin: bool
    is_dept_admin: bool
    permitted_departments: list[str]
    permitted_levels: list[str]


class UserContext(BaseModel):
    """User context from JWT token."""
    user_id: str
    email: str
    name: str
    department: str
    role_level: int
    access_level: str
    permitted_departments: list[str]
    permitted_levels: list[str]
    is_super_admin: bool
    is_dept_admin: bool


# ═══════════════════════════════════════════════════════════════════════════════
# UTILITIES
# ═══════════════════════════════════════════════════════════════════════════════


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against its hash."""
    return bcrypt.checkpw(
        plain_password.encode("utf-8"),
        hashed_password.encode("utf-8")
    )


def hash_password(password: str) -> str:
    """Generate password hash."""
    return bcrypt.hashpw(
        password.encode("utf-8"),
        bcrypt.gensalt()
    ).decode("utf-8")


def _get_permitted_levels(access_level: str) -> list[str]:
    """Get all document levels a user can access."""
    level_map = {
        "L1": ["L1"],
        "L2": ["L1", "L2"],
        "L3": ["L1", "L2", "L3"],
        "L4": ["L1", "L2", "L3", "L4"],
    }
    return level_map.get(access_level, ["L1"])


def _get_permitted_departments(department: str, role_level: int, is_super_admin: bool = False) -> list[str]:
    """Get departments user can read from based on cross-dept rules."""
    # Super admins can access ALL departments (use wildcard)
    if is_super_admin:
        return ["*"]  # Wildcard means all departments
    
    permitted = [department, "ALL"]  # COMPANY_WIDE_DEPARTMENT: documents in "ALL" are readable by everyone (level still applies)
    # STRICT DEPARTMENT ACCESS: each department reads ONLY its own documents.
    # Super admins still see everything (handled above). Previous cross-department map kept below for reference:
    # cross_dept_map = {
    # "MGMT": ["HR", "FIN", "BA", "DEV", "SUP", "QA", "S&M", "MAINT", "GENERAL"],
    # "HR": ["MGMT", "FIN"],
    # "FIN": ["HR", "MGMT"],
    # "BA": ["DEV", "SUP"],
    # "DEV": ["BA", "SUP"],
    # "SUP": ["DEV", "BA"],
    # "QA": ["DEV", "BA"],
    # "S&M": ["MGMT", "BA"],  # Sales & Marketing
    # }
    cross_dept_map = {}
    if department in cross_dept_map:
        permitted.extend(cross_dept_map[department])
    return list(set(permitted))


def create_access_token(user: User) -> str:
    """Create JWT access token with user claims."""
    expire = datetime.utcnow() + timedelta(minutes=settings.jwt_access_token_expire_minutes)
    permitted_levels = _get_permitted_levels(user.access_level)
    permitted_departments = _get_permitted_departments(user.department, user.role_level, user.is_super_admin)

    payload = {
        "user_id": user.id,
        "email": user.email,
        "name": user.name,
        "department": user.department,
        "role_level": user.role_level,
        "access_level": user.access_level,
        "permitted_departments": permitted_departments,
        "permitted_levels": permitted_levels,
        "is_super_admin": user.is_super_admin,
        "is_dept_admin": user.is_dept_admin,
        "type": "access",
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_refresh_token(user: User) -> str:
    """Create JWT refresh token."""
    expire = datetime.utcnow() + timedelta(days=settings.jwt_refresh_token_expire_days)
    payload = {
        "user_id": user.id,
        "type": "refresh",
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


# ═══════════════════════════════════════════════════════════════════════════════
# DEPENDENCIES
# ═══════════════════════════════════════════════════════════════════════════════


from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

security = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: Annotated[Optional[HTTPAuthorizationCredentials], Depends(security)],
    db: Annotated[Session, Depends(get_db)],
) -> UserContext:
    """Extract and validate user from JWT token."""
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
        
        if payload.get("type") != "access":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type",
            )

        return UserContext(
            user_id=payload["user_id"],
            email=payload["email"],
            name=payload["name"],
            department=payload["department"],
            role_level=payload["role_level"],
            access_level=payload["access_level"],
            permitted_departments=payload.get("permitted_departments", [payload["department"]]),
            permitted_levels=payload.get("permitted_levels", ["L1"]),
            is_super_admin=payload.get("is_super_admin", False),
            is_dept_admin=payload.get("is_dept_admin", False),
        )

    except JWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_optional_user(
    credentials: Annotated[Optional[HTTPAuthorizationCredentials], Depends(security)],
    db: Annotated[Session, Depends(get_db)],
) -> Optional[UserContext]:
    """Get user if token provided, None otherwise."""
    if not credentials:
        return None
    try:
        return await get_current_user(credentials, db)
    except HTTPException:
        return None


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/login", response_model=TokenResponse)
async def login(
    request: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    """Authenticate user and return JWT tokens."""
    user = db.query(User).filter(User.email == request.email).first()

    if not user or not verify_password(request.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive",
        )

    access_token = create_access_token(user)
    refresh_token = create_refresh_token(user)

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_token(
    request: RefreshRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    """Refresh access token using refresh token."""
    try:
        payload = jwt.decode(
            request.refresh_token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )

        if payload.get("type") != "refresh":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type",
            )

        user = db.query(User).filter(User.id == payload["user_id"]).first()
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found or inactive",
            )

        access_token = create_access_token(user)
        new_refresh_token = create_refresh_token(user)

        return TokenResponse(
            access_token=access_token,
            refresh_token=new_refresh_token,
            expires_in=settings.jwt_access_token_expire_minutes * 60,
        )

    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )


@router.get("/me", response_model=UserResponse)
async def get_me(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> UserResponse:
    """Get current user information."""
    db_user = db.query(User).filter(User.id == user.user_id).first()
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")

    return UserResponse(
        id=db_user.id,
        email=db_user.email,
        name=db_user.name,
        department=db_user.department,
        role_title=db_user.role_title,
        role_level=db_user.role_level,
        access_level=db_user.access_level,
        is_super_admin=db_user.is_super_admin,
        is_dept_admin=db_user.is_dept_admin,
        permitted_departments=user.permitted_departments,
        permitted_levels=user.permitted_levels,
    )


@router.post("/logout")
async def logout(
    user: Annotated[UserContext, Depends(get_current_user)],
) -> dict:
    """Logout user (client should discard tokens)."""
    return {"message": "Logged out successfully"}
