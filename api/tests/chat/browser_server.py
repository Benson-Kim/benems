"""The API and the live connection for the tests that drive real browsers, on a database of their own.

Run as ``python -m tests.chat.browser_server <api port> <socket port> <page origin> <file for the sign-ins>``.
Every name is invented.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
import secrets
import sys
import tempfile
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.test"
django.setup()

import uvicorn  # noqa: E402 (needs the settings loaded first)
from django.conf import settings  # noqa: E402
from django.core.servers.basehttp import WSGIRequestHandler, WSGIServer  # noqa: E402
from django.core.wsgi import get_wsgi_application  # noqa: E402
from django.db import connections  # noqa: E402
from django.test.utils import setup_databases, setup_test_environment  # noqa: E402

from apps.beneficiaries.domain.values import BeneficiaryStage  # noqa: E402
from apps.calls.services.media_server import use_media_server  # noqa: E402
from apps.identity.domain.roles import Role, ScopeType  # noqa: E402
from apps.identity.models import AppUser  # noqa: E402
from apps.messaging.socket.application import SocketApplication  # noqa: E402
from apps.missions.models import ProgrammeEvent  # noqa: E402
from apps.platform.services import live_signals  # noqa: E402
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction  # noqa: E402
from tests import people  # noqa: E402
from tests.calls.support import FakeMediaServer  # noqa: E402
from tests.chat.support import cleared  # noqa: E402
from tests.conftest import grant  # noqa: E402
from tests.missions import support as mission_support  # noqa: E402
from tests.missions.support import YEAR, open_trip  # noqa: E402
from tests.people import give, new_account, new_beneficiary, new_graduate, new_school, signed_in  # noqa: E402


class SignalsInProcess:
    """Carries live signals from the API's thread to the sockets, as the message broker does between servers."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[str] = asyncio.Queue()

    def publish(self, message: str) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, message)

    async def listen(self) -> AsyncIterator[str | None]:
        self._loop = asyncio.get_running_loop()
        yield None
        while True:
            yield await self._queue.get()


def _sign_in(user: AppUser) -> dict[str, str]:
    """An open session of an account that has yet to add its second sign-in step."""
    password = secrets.token_urlsafe(32)
    with rls_transaction(SYSTEM_CONTEXT):
        user.set_password(password)
        user.save(update_fields=["password"])
    client = signed_in(user)
    with rls_transaction(SYSTEM_CONTEXT):
        AppUser.objects.filter(pk=user.pk).update(must_enroll_mfa=True)
    return {"password": password, "session": str(client.session.session_key)}


def _trip_of_the_year() -> ProgrammeEvent:
    """A year has one mission trip, so a later run on the same database takes the one that is there."""
    with rls_transaction(SYSTEM_CONTEXT):
        trip = ProgrammeEvent.objects.filter(trip__cycle_year=YEAR).first()
    if trip is not None:
        return trip
    lead = new_account("Kamau Lead")
    give(lead, Role.MISSION_COORDINATOR)
    return open_trip(lead)


def _people() -> dict[str, dict[str, str]]:
    school = new_school()
    names = {
        "writer": "Asha Writer",
        "reader": "Juma Reader",
        "newcomer": "Neema Newcomer",
        "caller": "Zuri Caller",
        "listener": "Tumaini Listener",
        "author": "Wanjiru Author",
    }
    accounts = {key: new_account(name) for key, name in names.items()}
    for person in accounts.values():
        give(person, Role.MENTOR_SURVEY_COORDINATOR, school)
    accounts["graduate"], _ = new_graduate(school, "Otieno Graduate")
    accounts["custodian"] = cleared(name="Baraka Custodian")
    accounts["gatekeeper"] = new_account("Imani Gatekeeper")
    give(accounts["gatekeeper"], Role.ACCESS_ADMINISTRATOR)
    accounts["arranger"] = new_account("Halima Arranger")
    give(accounts["arranger"], Role.SCHOLARSHIP_COORDINATOR)
    accounts["finder"] = new_account("Nia Finder")
    give(accounts["finder"], Role.ACCESS_ADMINISTRATOR)
    trip = _trip_of_the_year()
    of_trip: dict[str, Any] = {"scope_type": ScopeType.EVENT, "scope_id": trip.pk, "scope_ref": trip.title}
    accounts["drafter"] = new_account("Chebet Drafter")
    grant(accounts["drafter"], Role.MISSION_COORDINATOR, **of_trip)
    accounts["doorkeeper"] = new_account("Furaha Doorkeeper")
    grant(accounts["doorkeeper"], Role.ACCESS_ADMINISTRATOR, **of_trip)
    new_beneficiary(school, "Zawadi Student", stage=BeneficiaryStage.COLLEGE.value)
    return {name: _sign_in(user) for name, user in accounts.items()}


def _serve_api(port: int) -> None:
    server = WSGIServer(("127.0.0.1", port), WSGIRequestHandler)
    server.set_app(get_wsgi_application())
    server.serve_forever()


def main(api_port: int, socket_port: int, page_origin: str, place: Path) -> None:
    if not os.environ.get("DATABASE_URL"):
        sys.exit("Set DATABASE_URL first: several browsers at once need a database server.")
    signals = SignalsInProcess()
    changed: dict[str, Any] = {
        "ALLOWED_HOSTS": ["localhost", "127.0.0.1", "testserver"],
        "FILE_STORAGE_LOCAL_ROOT": Path(tempfile.mkdtemp(prefix="chat-files-")),
        "LIVE_SIGNALS_URL": "in-process",
        # The built app accepts the cookies of a deployment only.
        "SESSION_COOKIE_NAME": "__Host-kh_session",
        "SESSION_COOKIE_SECURE": True,
        "CSRF_COOKIE_NAME": "__Host-kh_csrftoken",
        "CSRF_COOKIE_SECURE": True,
        "CSRF_TRUSTED_ORIGINS": [page_origin],
    }
    for name, value in changed.items():
        setattr(settings, name, value)
    # Calls are arranged for real. No sound or picture is carried, so a browser gets as far as asking for that.
    use_media_server(FakeMediaServer())
    live_signals._publisher = lambda url: signals.publish  # type: ignore[assignment]
    # Named apart from the test database, which another run on this computer may be using.
    connections["default"].settings_dict["TEST"]["NAME"] = f"{connections['default'].settings_dict['NAME']}_browsers"
    setup_test_environment()
    settings.ALLOWED_HOSTS = changed["ALLOWED_HOSTS"]
    # Building it takes minutes on a slow disk, so it stays for the next run, whose people must then be new ones.
    setup_databases(verbosity=0, interactive=False, keepdb="CI" not in os.environ)
    people._numbers = itertools.count(int(time.time()))
    mission_support._serial = itertools.count(int(time.time()))
    place.write_text(json.dumps(_people()), encoding="utf-8")
    connections.close_all()
    threading.Thread(target=_serve_api, args=(api_port,), daemon=True).start()
    uvicorn.run(SocketApplication(signals.listen), host="127.0.0.1", port=socket_port, log_level="warning")


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
