from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("feedback", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="review",
            name="review_has_score_or_comment",
        ),
        migrations.RemoveConstraint(
            model_name="review",
            name="review_score_1_to_5",
        ),
        migrations.RenameField(
            model_name="review",
            old_name="content",
            new_name="comment",
        ),
        migrations.AlterField(
            model_name="review",
            name="score",
            field=models.DecimalField(decimal_places=1, max_digits=2),
        ),
        migrations.AddConstraint(
            model_name="review",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    score__in=[
                        Decimal("0.5"),
                        Decimal("1.0"),
                        Decimal("1.5"),
                        Decimal("2.0"),
                        Decimal("2.5"),
                        Decimal("3.0"),
                        Decimal("3.5"),
                        Decimal("4.0"),
                        Decimal("4.5"),
                        Decimal("5.0"),
                    ]
                ),
                name="review_score_half_star_0_5_to_5",
            ),
        ),
    ]
