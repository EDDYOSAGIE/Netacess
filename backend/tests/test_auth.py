import re

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.models import AuthToken, PolicyAcceptance, User


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    EMAIL_PROVIDER="smtp",
)
class PasswordAuthTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        cache.clear()
        mail.outbox.clear()

    def signup(self):
        return self.client.post("/api/auth/signup", {
            "email": "customer@example.com",
            "phone": "08012345678",
            "full_name": "Test Customer",
            "password": "Valid-Passphrase-981!",
            "password_confirm": "Valid-Passphrase-981!",
            "policies_accepted": True,
        }, format="json")

    def test_signup_creates_account_without_sending_email(self):
        response = self.signup()

        self.assertEqual(response.status_code, 201, response.data)
        user = User.objects.get()
        self.assertEqual(user.phone, "+2348012345678")
        self.assertTrue(user.check_password("Valid-Passphrase-981!"))
        self.assertEqual(PolicyAcceptance.objects.filter(user=user).count(), 1)
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(response.data["token"])

    def test_signup_rejects_mismatched_passwords(self):
        response = self.signup()
        self.assertEqual(response.status_code, 201)

        duplicate = self.client.post("/api/auth/signup", {
            "email": "another@example.com",
            "phone": "08012345679",
            "full_name": "Test Customer",
            "password": "Valid-Passphrase-981!",
            "password_confirm": "Different-Passphrase-981!",
            "policies_accepted": True,
        }, format="json")
        self.assertEqual(duplicate.status_code, 400)
        self.assertIn("password_confirm", duplicate.data)

    def test_password_reset_uses_email_code_and_revokes_old_tokens(self):
        signup = self.signup()
        self.assertEqual(signup.status_code, 201, signup.data)
        user = User.objects.get()

        sent = self.client.post("/api/auth/otp/send", {"email": user.email, "purpose": "reset"}, format="json")
        self.assertEqual(sent.status_code, 200, sent.data)
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        old_token = signup.data["token"]
        self.assertTrue(AuthToken.objects.filter(user=user).exists())

        reset = self.client.post("/api/auth/password/reset", {
            "email": user.email,
            "code": code,
            "password": "New-Valid-Passphrase-842!",
            "password_confirm": "New-Valid-Passphrase-842!",
        }, format="json")

        self.assertEqual(reset.status_code, 200, reset.data)
        self.assertFalse(AuthToken.objects.filter(user=user).exists())
        login = self.client.post("/api/auth/login", {
            "email": user.email,
            "password": "New-Valid-Passphrase-842!",
        }, format="json")
        self.assertEqual(login.status_code, 200, login.data)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {old_token}")
        self.assertEqual(self.client.get("/api/me").status_code, 401)

    def test_signup_otp_route_is_retired(self):
        response = self.client.post("/api/auth/otp/send", {
            "email": "customer@example.com", "phone": "08012345678", "purpose": "signup",
        }, format="json")
        self.assertEqual(response.status_code, 400)