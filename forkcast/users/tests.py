from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings

from .models import Survey, User


class SurveyTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            email="student@example.com", username="student", password="test-password"
        )

    def test_preferences_can_be_saved_updated_and_deleted(self):
        survey = Survey.objects.create(
            student=self.student,
            dietary_restrictions=["vegetarian", "peanut allergy"],
            favorite_cuisines=["Indian", "Italian"],
            other_preferences="Prefer spicy food",
        )
        survey.refresh_from_db()
        self.assertEqual(self.student.survey, survey)
        self.assertEqual(survey.dietary_restrictions, ["vegetarian", "peanut allergy"])
        self.assertEqual(survey.favorite_cuisines, ["Indian", "Italian"])
        self.assertEqual(survey.other_preferences, "Prefer spicy food")
        self.assertIsNotNone(survey.date_taken)
        survey.favorite_cuisines = ["Thai"]
        survey.save()
        survey.refresh_from_db()
        self.assertEqual(survey.favorite_cuisines, ["Thai"])
        survey.delete()
        self.assertFalse(Survey.objects.filter(student=self.student).exists())

    def test_only_one_survey_per_student(self):
        Survey.objects.create(student=self.student)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Survey.objects.create(student=self.student)

    def test_survey_is_optional_and_deleted_with_student(self):
        self.assertFalse(Survey.objects.filter(student=self.student).exists())
        survey = Survey.objects.create(student=self.student)
        self.assertEqual(survey.dietary_restrictions, [])
        self.assertEqual(survey.favorite_cuisines, [])
        self.student.delete()
        self.assertFalse(Survey.objects.filter(pk=survey.pk).exists())

    def test_preference_lists_require_strings(self):
        for field in ("dietary_restrictions", "favorite_cuisines"):
            for invalid in ("vegetarian", {"choice": "vegetarian"}, [1]):
                with self.subTest(field=field, value=invalid):
                    survey = Survey(student=self.student, **{field: invalid})
                    with self.assertRaises(ValidationError):
                        survey.full_clean()

    def test_account_response_reports_saved_survey(self):
        self.client.force_login(self.student)
        response = self.client.get("/api/auth/me/")
        self.assertFalse(response.json()["has_completed_survey"])
        Survey.objects.create(student=self.student)
        response = self.client.get("/api/auth/me/")
        self.assertTrue(response.json()["has_completed_survey"])


@override_settings(
    ALLOWED_HOSTS=["127.0.0.1"],
    CSRF_TRUSTED_ORIGINS=["http://127.0.0.1:5175"],
)
class SignOutCsrfTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            email="logout@example.com", username="logout", password="test-password"
        )
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1:8000")
        self.client.force_login(self.student)
        self.token = self.client.get("/api/auth/csrf/").json()["csrfToken"]

    def test_local_frontend_can_sign_out_with_token(self):
        response = self.client.post(
            "/api/auth/sign-out/",
            HTTP_ORIGIN="http://127.0.0.1:5175",
            HTTP_X_CSRFTOKEN=self.token,
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

    def test_trusted_origin_still_requires_token(self):
        response = self.client.post(
            "/api/auth/sign-out/", HTTP_ORIGIN="http://127.0.0.1:5175"
        )
        self.assertEqual(response.status_code, 403)

    def test_other_origins_cannot_sign_out(self):
        response = self.client.post(
            "/api/auth/sign-out/",
            HTTP_ORIGIN="http://untrusted.example",
            HTTP_X_CSRFTOKEN=self.token,
        )
        self.assertEqual(response.status_code, 403)


class SurveyApiTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            email="survey@example.com", username="survey", password="test-password"
        )
        self.other = User.objects.create_user(
            email="other@example.com", username="other", password="test-password"
        )
        self.client.force_login(self.student)
        self.answers = {
            "dietary_restrictions": ["vegetarian"],
            "favorite_cuisines": ["Indian", "Italian"],
            "other_preferences": "Prefer spicy food",
        }

    def test_guests_cannot_read_or_save(self):
        guest = Client()
        for method in ("get", "post", "put"):
            with self.subTest(method=method):
                response = getattr(guest, method)(
                    "/api/survey/", data={}, content_type="application/json"
                )
                self.assertEqual(response.status_code, 403)
        self.assertFalse(Survey.objects.exists())

    def test_get_before_first_submission(self):
        response = self.client.get("/api/survey/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"survey": None})

    def test_save_reload_and_update_without_duplicates(self):
        response = self.client.put(
            "/api/survey/", self.answers, content_type="application/json"
        )
        self.assertEqual(response.status_code, 201)
        fresh_client = Client()
        fresh_client.force_login(self.student)
        saved = fresh_client.get("/api/survey/").json()["survey"]
        for field, value in self.answers.items():
            self.assertEqual(saved[field], value)
        self.assertTrue(fresh_client.get("/api/auth/me/").json()["has_completed_survey"])
        response = fresh_client.put(
            "/api/survey/",
            {"dietary_restrictions": [], "favorite_cuisines": ["Thai"], "other_preferences": ""},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Survey.objects.filter(student=self.student).count(), 1)
        survey = Survey.objects.get(student=self.student)
        self.assertEqual(survey.favorite_cuisines, ["Thai"])
        self.assertEqual(survey.dietary_restrictions, [])

    def test_extended_answers_save_reload_and_clear(self):
        answers = {
            **self.answers,
            "allergies": ["Peanuts", "Dairy"],
            "disliked_ingredients": ["mushrooms", "olives"],
            "spice_preference": "medium",
            "meal_priorities": ["taste", "protein", "variety"],
        }
        response = self.client.put("/api/survey/", answers, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        data = self.client.get("/api/survey/").json()["survey"]
        for field, value in answers.items():
            self.assertEqual(data[field], value)
        response = self.client.put("/api/survey/", {}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        data = response.json()["survey"]
        self.assertEqual(data["allergies"], [])
        self.assertEqual(data["disliked_ingredients"], [])
        self.assertEqual(data["meal_priorities"], [])
        self.assertEqual(data["spice_preference"], "any")

    def test_not_spicy_preference_can_be_saved(self):
        response = self.client.put(
            "/api/survey/", {"spice_preference": "none"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.get("/api/survey/").json()["survey"]["spice_preference"], "none")

    def test_invalid_extended_answers_are_rejected(self):
        for invalid in (
            {"allergies": ["not-an-allergen"]},
            {"disliked_ingredients": [123]},
            {"spice_preference": "unknown"},
            {"meal_priorities": ["taste", "protein", "variety", "convenience"]},
            {"meal_priorities": ["unknown"]},
        ):
            with self.subTest(answers=invalid):
                self.assertEqual(self.client.put("/api/survey/", invalid, content_type="application/json").status_code, 400)
        self.assertFalse(Survey.objects.filter(student=self.student).exists())

    def test_post_creates_but_does_not_overwrite_existing_survey(self):
        response = self.client.post("/api/survey/", self.answers, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        response = self.client.post("/api/survey/", {}, content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Survey.objects.get(student=self.student).favorite_cuisines, ["Indian", "Italian"])

    def test_students_only_read_and_modify_their_own_survey(self):
        original = Survey.objects.create(student=self.other, favorite_cuisines=["Thai"])
        self.assertEqual(self.client.get("/api/survey/").json(), {"survey": None})
        response = self.client.put(
            "/api/survey/", {**self.answers, "student": self.other.pk}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 201)
        original.refresh_from_db()
        self.assertEqual(original.favorite_cuisines, ["Thai"])
        self.assertEqual(Survey.objects.get(student=self.student).favorite_cuisines, ["Indian", "Italian"])

    def test_invalid_answers_do_not_overwrite_saved_values(self):
        Survey.objects.create(student=self.student, favorite_cuisines=["Thai"])
        for invalid in (
            {"dietary_restrictions": "vegetarian"},
            {"favorite_cuisines": [12]},
            {"favorite_cuisines": [""]},
            {"favorite_cuisines": ["x"] * 41},
            {"other_preferences": "x" * 4001},
        ):
            with self.subTest(answers=invalid):
                response = self.client.put("/api/survey/", invalid, content_type="application/json")
                self.assertEqual(response.status_code, 400)
        self.assertEqual(Survey.objects.get(student=self.student).favorite_cuisines, ["Thai"])

    @override_settings(
        ALLOWED_HOSTS=["127.0.0.1"],
        CSRF_TRUSTED_ORIGINS=["http://127.0.0.1:5175"],
    )
    def test_save_requires_csrf_and_accepts_local_frontend(self):
        client = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1:8000")
        client.force_login(self.student)
        response = client.put(
            "/api/survey/", self.answers, content_type="application/json",
            HTTP_ORIGIN="http://127.0.0.1:5175",
        )
        self.assertEqual(response.status_code, 403)
        token = client.get("/api/auth/csrf/").json()["csrfToken"]
        response = client.put(
            "/api/survey/", self.answers, content_type="application/json",
            HTTP_ORIGIN="http://127.0.0.1:5175", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 201)
