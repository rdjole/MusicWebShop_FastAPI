"""All API routes, grouped by resource (each group is a separate section in Swagger)."""

from fastapi import APIRouter

from app.api.routes import auth, cart_items, carts, items, payments, users

router = APIRouter()
router.include_router(auth.router)
router.include_router(items.router)
router.include_router(users.router)
router.include_router(carts.router)
router.include_router(cart_items.router)
router.include_router(payments.router)
