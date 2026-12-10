from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


PASSWORD_MIN, PASSWORD_MAX = 8, 72   # 72 = limite do bcrypt; MESMA regra no cadastro e na redefinição


ORIGIN_PATTERN = r"^[A-Za-z0-9_.-]+$"   # UTM/código de vídeo: nada de espaço, barra, aspas ou HTML


def _origin_field():
    return Field(default=None, min_length=1, max_length=64, pattern=ORIGIN_PATTERN)


class SignupOrigin(BaseModel):
    """De onde veio o cadastro (first-touch guardado no navegador): UTM ou link curto /v/<código> de um vídeo."""
    source: str | None = _origin_field()
    medium: str | None = _origin_field()
    campaign: str | None = _origin_field()
    content: str | None = _origin_field()


class RegisterRequest(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)
    origem: SignupOrigin | None = None      # opcional: sem ele, o cadastro é exatamente o de antes


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    name: str
    created_at: datetime
    tutorial_done: bool = True


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=PASSWORD_MIN, max_length=PASSWORD_MAX)


class MessageResponse(BaseModel):
    message: str
