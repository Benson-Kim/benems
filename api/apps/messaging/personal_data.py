from __future__ import annotations

from apps.beneficiaries.personal_data import SEALED, named_by_id_alone
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.messaging.models import MessageThread
from apps.platform.services.personal_data import ERASED_TEXT, PersonalData, registry

named_by_id_alone(MessageThread)
registry.declare(
    PersonalData(
        "messaging.MessageThread",
        rows={SUBJECT_KIND: lambda subject: MessageThread.objects.filter(beneficiary_id=subject.subject_id)},
        erase={"subject": ERASED_TEXT},
    ),
    PersonalData("messaging.ThreadMessage", keep={"body": SEALED}),
)
