"""Request and response models. JSON field names are camelCase, as the Angular client expects."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PlainSerializer,
    field_validator,
)
from pydantic.alias_generators import to_camel

from app.core.security import MAX_PASSWORD_BYTES

# Prices are Decimals internally but must be plain JSON numbers for the Angular client
# (pydantic would otherwise serialise Decimal as a string, breaking arithmetic in the browser).
Money = Annotated[
    Decimal,
    PlainSerializer(float, return_type=float, when_used="json"),
]


class APIModel(BaseModel):
    """Base class: camelCase aliases in JSON, snake_case attributes in Python."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ORMModel(APIModel):
    """Same as APIModel, but can be built directly from SQLAlchemy objects."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


def _check_password_length(password: str | None) -> str | None:
    if password is not None and len(password.encode()) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes long")
    return password


def _lowercase_email(email: str) -> str:
    return str(email).lower()


# ============================================================================ errors


class ProblemDetails(APIModel):
    """Error body (RFC 9457 style). ``detail`` is always a string."""

    type: str
    title: str
    status: int
    detail: str | None = None
    instance: str
    trace_id: str
    timestamp: datetime
    errors: list[dict] | None = Field(
        default=None,
        description="Only for validation errors (HTTP 400): one entry per invalid field.",
    )


# ============================================================================ authentication


class Login(APIModel):
    email: EmailStr
    password: str


class AuthUserData(APIModel):
    name: str
    email: str


class AuthResponse(APIModel):
    token: str = Field(description="JWT; send it as `Authorization: Bearer <token>`.")
    expiration: datetime
    user: AuthUserData


# ============================================================================ users


class UserCreate(APIModel):
    """Registration data (also used by an admin to create an employee)."""

    name: str = Field(min_length=1, max_length=50)
    surname: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=255)
    phone_number: str = Field(min_length=1, max_length=13)
    email: EmailStr
    password: str = Field(min_length=1)

    _lowercase_email = field_validator("email")(_lowercase_email)
    _check_password = field_validator("password")(_check_password_length)


class UserUpdate(APIModel):
    """Profile update. Leave ``password`` empty to keep the current password."""

    name: str = Field(min_length=1, max_length=50)
    surname: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=1, max_length=255)
    phone_number: str = Field(min_length=1, max_length=13)
    email: EmailStr
    password: str | None = None

    _lowercase_email = field_validator("email")(_lowercase_email)
    _check_password = field_validator("password")(_check_password_length)


class UserOut(ORMModel):
    id: str
    name: str
    surname: str
    address: str
    phone_number: str
    email: str
    role: str


# ============================================================================ items


class ItemIn(APIModel):
    """Catalogue item data for create and update."""

    name: str = Field(min_length=1, max_length=100)
    author: str = Field(min_length=1, max_length=255)
    year: int | None = Field(default=None, ge=1900, le=2100)
    genre: str = Field(min_length=1, max_length=50)
    type: str = Field(min_length=1, max_length=50, description="`Vinil`, `CD` or `Kaseta`.")
    format: str | None = Field(default=None, max_length=50)
    label: str | None = Field(default=None, max_length=100)
    image_url: str | None = Field(default=None, max_length=255)
    price: Decimal = Field(gt=0, le=Decimal("9999.99"), decimal_places=2)
    stock: int = Field(default=0, ge=0, le=9999)


class ItemOut(ORMModel):
    id: str
    name: str
    author: str
    year: int | None
    genre: str
    type: str
    format: str | None
    label: str | None
    image_url: str | None
    price: Money
    stock: int


class StockOut(APIModel):
    id: str
    stock: int


# ============================================================================ carts


class CartItemCreate(APIModel):
    item_id: str
    cart_id: str
    quantity: int = Field(ge=1, le=9999)


class CartItemUpdate(APIModel):
    item_id: str
    quantity: int = Field(ge=1, le=9999)


class CartItemOut(APIModel):
    id: str
    item_id: str
    cart_id: str
    quantity: int
    item_price: Money
    total_price: Money


class CartItemDetailedOut(CartItemOut):
    """Cart line including the name, author and type of the item."""

    name: str
    author: str
    type: str


class CartOut(APIModel):
    id: str
    customer_id: str
    items: list[CartItemDetailedOut]
    date_created: datetime
    payment_status: str = Field(description="`pending`, `paid` or `failed`.")
    stripe_session_id: str | None


# ============================================================================ payments


class CheckoutIn(APIModel):
    cart_id: str
    success_url: str = Field(description="Must belong to an origin listed in CORS_ORIGINS.")
    cancel_url: str = Field(description="Must belong to an origin listed in CORS_ORIGINS.")


class CheckoutSessionOut(APIModel):
    session_id: str
    session_url: str


class PaymentStatusOut(APIModel):
    cart_id: str
    status: str
    stripe_session_id: str | None


class WebhookAck(BaseModel):
    received: bool = True


# ============================================================================ paging


class PageInfo(APIModel):
    """Paging fields shared by every list response."""

    total_count: int
    page_number: int
    page_size: int
    total_pages: int


class ItemPage(PageInfo):
    items: list[ItemOut]


class UserPage(PageInfo):
    items: list[UserOut]


class CartPage(PageInfo):
    items: list[CartOut]


# ============================================================================ system


class RootOut(BaseModel):
    name: str
    status: str
    docs: str


class HealthOut(BaseModel):
    status: str
