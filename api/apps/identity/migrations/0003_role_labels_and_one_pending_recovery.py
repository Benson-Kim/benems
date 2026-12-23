from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("identity", "0002_identity_rls"),
    ]

    operations = [
        migrations.AlterField(
            model_name="invitation",
            name="intended_role",
            field=models.CharField(
                choices=[
                    ("Leadership coordinator", "Leadership coordinator"),
                    ("Records steward", "Records steward"),
                    ("Scholarship coordinator", "Scholarship coordinator"),
                    ("Scholarship reviewer", "Scholarship reviewer"),
                    ("Scholarship approver", "Scholarship approver"),
                    ("School liaison", "School liaison"),
                    ("Event coordinator", "Event coordinator"),
                    ("Mentor or survey coordinator", "Mentor or survey coordinator"),
                    ("Content editor", "Content editor"),
                    ("Content approver", "Content approver"),
                    ("Access administrator", "Access administrator"),
                    ("Technical operator", "Technical operator"),
                    ("Mission coordinator", "Mission coordinator"),
                    ("US board liaison", "US board liaison"),
                    ("Retreat coordinator", "Retreat coordinator"),
                    ("Selected graduate facilitator", "Selected graduate facilitator"),
                    ("Safeguarding focal point", "Safeguarding focal point"),
                    ("System Admin", "System Admin"),
                    ("Mission team member", "Mission team member"),
                    ("School representative", "School representative"),
                    ("Graduate", "Graduate"),
                ],
                max_length=64,
            ),
        ),
        migrations.AlterField(
            model_name="rolegrant",
            name="role",
            field=models.CharField(
                choices=[
                    ("Leadership coordinator", "Leadership coordinator"),
                    ("Records steward", "Records steward"),
                    ("Scholarship coordinator", "Scholarship coordinator"),
                    ("Scholarship reviewer", "Scholarship reviewer"),
                    ("Scholarship approver", "Scholarship approver"),
                    ("School liaison", "School liaison"),
                    ("Event coordinator", "Event coordinator"),
                    ("Mentor or survey coordinator", "Mentor or survey coordinator"),
                    ("Content editor", "Content editor"),
                    ("Content approver", "Content approver"),
                    ("Access administrator", "Access administrator"),
                    ("Technical operator", "Technical operator"),
                    ("Mission coordinator", "Mission coordinator"),
                    ("US board liaison", "US board liaison"),
                    ("Retreat coordinator", "Retreat coordinator"),
                    ("Selected graduate facilitator", "Selected graduate facilitator"),
                    ("Safeguarding focal point", "Safeguarding focal point"),
                    ("System Admin", "System Admin"),
                    ("Mission team member", "Mission team member"),
                    ("School representative", "School representative"),
                    ("Graduate", "Graduate"),
                ],
                max_length=64,
            ),
        ),
        migrations.AddConstraint(
            model_name="mfarecoveryrequest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("status", "pending")), fields=("user",), name="identity_mfa_recovery_one_pending"
            ),
        ),
    ]
