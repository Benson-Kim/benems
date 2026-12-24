from __future__ import annotations

from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route
from apps.messaging.api import views

ROUTES: tuple[Route, ...] = (
    route("threads", "threads", GET=views.list_threads, POST=views.open_thread),
    route("threads/{thread_id}", "thread", GET=views.read_thread),
    route("threads/{thread_id}/messages", "thread-messages", POST=views.reply),
    route("me/threads", "own-threads", GET=views.list_own_threads, POST=views.open_own_thread),
    route("me/threads/{thread_id}", "own-thread", GET=views.read_own_thread, PATCH=views.change_own_inbox),
    route("me/threads/{thread_id}/messages", "own-thread-messages", POST=views.post_in_own_thread),
)
