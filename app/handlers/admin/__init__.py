"""Admin routers. Every one of these applies the IsAdmin filter internally."""

from aiogram import Router

from app.handlers.admin import broadcast, channels, fill, panel, users

router = Router(name="admin")
router.include_router(panel.router)
router.include_router(fill.router)
router.include_router(broadcast.router)
router.include_router(users.router)
router.include_router(channels.router)

__all__ = ["router"]
