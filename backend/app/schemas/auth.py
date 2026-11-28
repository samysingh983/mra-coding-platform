from pydantic import BaseModel


class LoginRequest(BaseModel):
    email: str
    password: str


class ProviderRef(BaseModel):
    id: int
    name: str
    provider_group: str


class UserMe(BaseModel):
    id: int
    email: str
    full_name: str
    role: str
    providers: list[ProviderRef]


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserMe
