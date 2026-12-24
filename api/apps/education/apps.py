from django.apps import AppConfig


class EducationConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.education"
    label = "education"
    verbose_name = "Education"

    def ready(self) -> None:
        from apps.beneficiaries.services.merge_steps import register_merge_check, register_merge_step
        from apps.education.personal_columns import register
        from apps.education.services import academic, submissions

        register()
        register_merge_check("academic_records", academic.require_no_shared_term)
        register_merge_check("transcripts", submissions.require_no_shared_period)
        register_merge_check("graduate_profile", submissions.require_one_graduate_profile)
        register_merge_step("surveys", submissions.move_surveys)
        register_merge_step("transcripts", submissions.move_transcripts)
        register_merge_step("graduate_profile", submissions.move_graduate_profile)
