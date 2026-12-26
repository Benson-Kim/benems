from django.apps import AppConfig


class SurveysConfig(AppConfig):
    name = "apps.surveys"
    label = "surveys"

    def ready(self) -> None:
        from apps.beneficiaries.services.merge_steps import register_merge_step
        from apps.documents.domain.purposes import Purpose
        from apps.documents.services.subjects import register_subject
        from apps.exports.domain.datasets import register_dataset
        from apps.surveys.adapters import survey_file_scope
        from apps.surveys.exports import DATASETS
        from apps.surveys.merge import move_open_surveys
        from apps.surveys.services.portal import ASSIGNMENT

        register_subject(ASSIGNMENT, survey_file_scope, [Purpose.SURVEY_EVIDENCE])
        register_merge_step("survey_assignments", move_open_surveys)
        for dataset in DATASETS:
            register_dataset(dataset)
