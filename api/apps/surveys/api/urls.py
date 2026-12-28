from __future__ import annotations

from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route
from apps.surveys.api.views import campaigns, instruments, portal, question_bank, submissions

_ITEM = "survey-builder/question-bank/{item_id}"
_INSTRUMENT = "survey-builder/instruments/{instrument_id}"
_VERSION = f"{_INSTRUMENT}/versions/{{version_id}}"
_CAMPAIGN = "survey-campaigns/{campaign_id}"
_SUBMISSION = "survey-submissions/{submission_id}"
_OWN = "portal/surveys/{assignment_id}"

ROUTES: tuple[Route, ...] = (
    route(
        "survey-builder/question-bank", "question-bank", GET=question_bank.list_items, POST=question_bank.create_item
    ),
    route(_ITEM, "question-bank-item", GET=question_bank.get_item, PATCH=question_bank.rename_item),
    route(
        f"{_ITEM}/versions",
        "question-bank-versions",
        GET=question_bank.list_versions,
        POST=question_bank.reword_item,
    ),
    route(f"{_ITEM}/archive", "question-bank-archive", POST=question_bank.archive_item),
    route(f"{_ITEM}/restore", "question-bank-restore", POST=question_bank.restore_item),
    route("survey-builder/figures", "survey-figures", GET=instruments.list_figures),
    route("survey-builder/validate", "survey-definition-check", POST=instruments.check_definition),
    route(
        "survey-builder/instruments",
        "survey-templates",
        GET=instruments.list_instruments,
        POST=instruments.create_instrument,
    ),
    route(_INSTRUMENT, "survey-template", GET=instruments.get_instrument),
    route(f"{_INSTRUMENT}/draft", "survey-template-draft", PUT=instruments.save_draft),
    route(f"{_INSTRUMENT}/discard-draft", "survey-template-discard-draft", POST=instruments.discard_draft),
    route(f"{_INSTRUMENT}/publish", "survey-template-publish", POST=instruments.publish),
    route(f"{_INSTRUMENT}/clone", "survey-template-clone", POST=instruments.clone),
    route(_VERSION, "survey-template-version", GET=instruments.get_version),
    route(f"{_VERSION}/retire", "survey-template-version-retire", POST=instruments.retire_version),
    route("survey-campaigns", "survey-campaigns", GET=campaigns.list_campaigns, POST=campaigns.create_campaign),
    route(
        _CAMPAIGN,
        "survey-campaign",
        GET=campaigns.get_campaign,
        PATCH=campaigns.update_campaign,
        DELETE=campaigns.delete_campaign,
    ),
    route(f"{_CAMPAIGN}/audience", "survey-campaign-audience", GET=campaigns.count_audience),
    route(f"{_CAMPAIGN}/open", "survey-campaign-open", POST=campaigns.open_campaign),
    route(f"{_CAMPAIGN}/close", "survey-campaign-close", POST=campaigns.close_campaign),
    route(f"{_CAMPAIGN}/results", "survey-campaign-results", GET=campaigns.get_results),
    route(f"{_CAMPAIGN}/export", "survey-campaign-export", POST=campaigns.download_results),
    route(f"{_CAMPAIGN}/submissions", "survey-campaign-submissions", GET=campaigns.list_submissions),
    route(_SUBMISSION, "survey-submission", GET=submissions.get_submission),
    route(f"{_SUBMISSION}/notes", "survey-submission-notes", GET=submissions.list_notes, POST=submissions.add_note),
    route("portal/surveys", "portal-surveys", GET=portal.list_surveys),
    route(_OWN, "portal-survey", GET=portal.get_survey),
    route(f"{_OWN}/draft", "portal-survey-draft", PUT=portal.save_draft),
    route(f"{_OWN}/submit", "portal-survey-submit", POST=portal.submit),
)
