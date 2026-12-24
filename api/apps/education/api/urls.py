from __future__ import annotations

from apps.education.api.views import academic, observations, surveys, transcripts
from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route

_RECORDS = "education/{beneficiary_id}/records"
_OBSERVATIONS = "beneficiaries/{beneficiary_id}/observations"

ROUTES: tuple[Route, ...] = (
    route(_RECORDS, "academic-records", GET=academic.list_records, POST=academic.add_record),
    route(f"{_RECORDS}/{{record_id}}/versions", "academic-record-versions", GET=academic.list_record_versions),
    route(f"{_RECORDS}/{{record_id}}/correct", "academic-record-correct", POST=academic.correct_record),
    route(f"{_RECORDS}/{{record_id}}/withdraw", "academic-record-withdraw", POST=academic.withdraw_record),
    route(
        "education/{beneficiary_id}/graduate-profile",
        "graduate-profile",
        GET=academic.get_profile,
        POST=academic.create_profile,
        PATCH=academic.update_profile,
    ),
    route(_OBSERVATIONS, "observations", GET=observations.list_observations, POST=observations.add_observation),
    route(f"{_OBSERVATIONS}/{{observation_id}}/archive", "observation-archive", POST=observations.archive_observation),
    route("survey-instruments", "survey-instruments", GET=surveys.list_instruments),
    route("surveys", "surveys", GET=surveys.list_surveys, POST=surveys.assign_survey),
    route("surveys/{survey_id}", "survey", GET=surveys.get_survey),
    route("surveys/{survey_id}/notes", "survey-notes", GET=surveys.list_survey_notes, POST=surveys.add_survey_note),
    route("me/surveys", "own-surveys", GET=surveys.list_own_surveys),
    route("me/surveys/{survey_id}/submit", "own-survey-submit", POST=surveys.submit_own_survey),
    route("transcripts", "transcripts", GET=transcripts.list_transcripts),
    route("transcripts/{transcript_id}", "transcript", GET=transcripts.get_transcript),
    route("transcripts/{transcript_id}/verify", "transcript-verify", POST=transcripts.verify_transcript),
    route("transcripts/{transcript_id}/return", "transcript-return", POST=transcripts.return_transcript),
    route(
        "transcripts/{transcript_id}/notes",
        "transcript-notes",
        GET=transcripts.list_transcript_notes,
        POST=transcripts.add_transcript_note,
    ),
    route(
        "me/transcripts",
        "own-transcripts",
        GET=transcripts.list_own_transcripts,
        POST=transcripts.submit_own_transcript,
    ),
)
