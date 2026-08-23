"""Root router.

Order matters and is deliberate:

* `cache_channel` first -- channel posts carry no user and must not be mistaken
  for anything else.
* `admin` before `search` -- admin flows use FSM states, and `search` is a
  catch-all for private text that would otherwise swallow them.
* `download` before `start` -- it claims the `?start=dl_<id>` deep link, which
  the generic /start handler would otherwise answer with the welcome message.
* `search` last, for the same catch-all reason.

`errors` carries the global error handler; its position does not matter, since
aiogram dispatches errors on a separate observer.
"""

from aiogram import Router

from app.handlers import (
    admin,
    cache_channel,
    download,
    errors,
    inline,
    join,
    recognize,
    search,
    start,
)

router = Router(name="root")
router.include_router(errors.router)
router.include_router(cache_channel.router)
router.include_router(join.router)
router.include_router(admin.router)
router.include_router(download.router)
router.include_router(start.router)
router.include_router(inline.router)
router.include_router(recognize.router)
router.include_router(search.router)

__all__ = ["router"]
