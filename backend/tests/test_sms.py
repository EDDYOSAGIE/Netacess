import hashlib
import io
import re
from contextlib import redirect_stdout
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import PolicyAcceptance, User
from apps.accounts.policies import PRIVACY_VERSION, TERMS_VERSION
from apps.payments.models import Payment
from apps.payments.providers.base import Checkout, Verification
from apps.payments.services import apply_verification, initiate_payment
from apps.plans.models import Plan, Subscription
from apps.sms.models import SMSLog
from apps.sms.otp import OTPError, _cooldown_key, _otp_key, send_otp, verify_otp
from apps.sms.providers import ConsoleProvider, SMSError, TermiiProvider, normalize_ng
from apps.sms.tasks import send_sms_task


@override_settings(DEBUG=True, SMS_PROVIDER="console", SMS_ALLOWLIST=[], DEMO_MODE=False,
                   DEMO_PHONE_ALLOWLIST=set(), EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SMSOTPTests(TestCase):
    def setUp(self):
        call_command("createcachetable", verbosity=0)
        cache.clear()
        self.client = APIClient()

    def email_code(self):
        from django.core import mail
        return re.search(r"code is (\d{6})", mail.outbox[-1].body).group(1)

    def test_normalize_ng(self):
        self.assertEqual(normalize_ng("+234 801-234-5678"), "2348012345678")
        self.assertEqual(normalize_ng("08012345678"), "2348012345678")
        with self.assertRaises(SMSError):
            normalize_ng("12345")

    def test_console_prints_otp_but_redacts_access_code(self):
        output = io.StringIO()
        with redirect_stdout(output):
            ConsoleProvider().send("2348012345678", "Your code is 123456. NETACESS_MONTHLY_1234567890123456")
        self.assertIn("Your code is 123456", output.getvalue())
        self.assertNotIn("NETACESS_MONTHLY_", output.getvalue())

    @override_settings(SMS_ALLOWLIST=["2348012345678"])
    def test_allowlist_blocks_unapproved_real_sends(self):
        with patch("apps.sms.providers.requests.post") as post:
            with self.assertRaises(SMSError):
                TermiiProvider().send("08099999999", "test")
        post.assert_not_called()

    @patch("apps.sms.providers.requests.post")
    @override_settings(SMS_PROVIDER="termii", TERMII_API_KEY="test-key", SMS_ALLOWLIST=[])
    def test_termii_request_and_error_logging(self, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"code": "ok", "message_id": "m-1"}
        self.assertEqual(TermiiProvider().send("08012345678", "hello"), "m-1")
        self.assertEqual(post.call_args.kwargs["timeout"], 10)
        body = post.call_args.kwargs["json"]
        self.assertEqual(body["channel"], "dnd")
        self.assertEqual(body["from"], "N-Alert")
        post.return_value.status_code = 400
        post.return_value.json.return_value = {"message": "sender rejected"}
        with self.assertLogs("apps.sms.providers", level="ERROR") as captured:
            with self.assertRaises(SMSError):
                TermiiProvider().send("08012345678", "hello")
        self.assertIn("sender rejected", captured.output[0])
        self.assertNotIn("test-key", captured.output[0])

    @patch("apps.sms.tasks.get_provider")
    def test_task_is_idempotent(self, provider):
        provider.return_value.send.return_value = "msg-1"
        send_sms_task.run("2348012345678", "hello", "test", "unique-ref")
        send_sms_task.run("2348012345678", "hello", "test", "unique-ref")
        self.assertEqual(provider.return_value.send.call_count, 1)
        self.assertEqual(SMSLog.objects.get(reference="unique-ref").status, SMSLog.SENT)

    @patch("apps.sms.otp.send_sms_task.delay")
    def test_otp_success_wrong_expired_attempts_and_purpose(self, send_task):
        phone = "08012345678"
        code, sms_sent, error = send_otp(phone, "signup", "127.0.0.1")
        self.assertTrue(sms_sent)
        self.assertEqual(error, "")
        send_task.assert_called_once()
        self.assertEqual(verify_otp(phone, "signup", code), "2348012345678")
        with self.assertRaises(OTPError):
            verify_otp(phone, "signup", code)

        cache.delete(_cooldown_key("2348012345678", "signup"))
        code, _, _ = send_otp(phone, "signup", "127.0.0.1")
        with self.assertRaises(OTPError):
            verify_otp(phone, "login", code)
        wrong_code = "000000" if code != "000000" else "000001"
        for _ in range(5):
            with self.assertRaises(OTPError):
                verify_otp(phone, "signup", wrong_code)
        with self.assertRaises(OTPError):
            verify_otp(phone, "signup", code)

        cache.delete(_cooldown_key("2348012345678", "signup"))
        code, _, _ = send_otp("08012345679", "signup", "127.0.0.1")
        record = cache.get(_otp_key("2348012345679", "signup"))
        record["expires_at"] = timezone.now().timestamp() - 1
        cache.set(_otp_key("2348012345679", "signup"), record, timeout=300)
        with self.assertRaises(OTPError):
            verify_otp("08012345679", "signup", code)

    @patch("apps.sms.otp.send_sms_task.delay")
    def test_resend_cooldown(self, send_task):
        send_otp("08012345678", "signup", "127.0.0.1")
        with self.assertRaises(SMSError):
            send_otp("08012345678", "signup", "127.0.0.1")

    @override_settings(DEMO_MODE=True)
    @patch("apps.sms.otp.send_sms_task.delay")
    def test_demo_response_never_includes_email_code(self, sms):
        User.objects.create_user("+2348012345678", email="demo@example.com")
        response = self.client.post("/api/auth/otp/send", {
            "email": "demo@example.com", "purpose": "reset",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("code", response.data)
        self.assertNotIn("sms_sent", response.data)
        self.assertRegex(self.email_code(), r"^\d{6}$")
        sms.assert_not_called()

    @patch("apps.accounts.email_otp.send_mail", side_effect=RuntimeError("mail unavailable"))
    def test_email_failure_returns_generic_error_without_code(self, send_mail):
        User.objects.create_user("+2348012345678", email="mail-fail@example.com")
        response = self.client.post("/api/auth/otp/send", {
            "email": "mail-fail@example.com", "purpose": "reset",
        }, format="json")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data["error"], "email_unavailable")
        self.assertNotIn("code", response.data)
        send_mail.assert_called_once()

    @override_settings(
        EMAIL_PROVIDER="resend",
        RESEND_API_KEY="re_test_key",
        DEFAULT_FROM_EMAIL="Netacess <otp@example.com>",
    )
    @patch("apps.accounts.email_otp.requests.post")
    def test_resend_api_sends_reset_otp_over_https(self, post):
        post.return_value.raise_for_status.return_value = None
        User.objects.create_user("+2348012345678", email="resend@example.com")

        response = self.client.post("/api/auth/otp/send", {
            "email": "resend@example.com", "purpose": "reset",
        }, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(post.call_args.args[0], "https://api.resend.com/emails")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer re_test_key")
        self.assertEqual(post.call_args.kwargs["json"]["from"], "Netacess <otp@example.com>")
        self.assertEqual(post.call_args.kwargs["json"]["to"], ["resend@example.com"])
        self.assertRegex(post.call_args.kwargs["json"]["text"], r"password reset code is \d{6}")
        self.assertEqual(post.call_args.kwargs["timeout"], 15)

    @override_settings(EMAIL_PROVIDER="resend", RESEND_API_KEY="re_test_key")
    @patch("apps.accounts.email_otp.requests.post")
    def test_resend_failure_returns_generic_error_and_clears_otp(self, post):
        post.return_value.raise_for_status.side_effect = requests.HTTPError("provider failure")
        User.objects.create_user("+2348012345678", email="resend-fail@example.com")

        response = self.client.post("/api/auth/otp/send", {
            "email": "resend-fail@example.com", "purpose": "reset",
        }, format="json")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data["error"], "email_unavailable")
        self.assertNotIn("code", response.data)
        from apps.accounts.email_otp import _cooldown_key, _key
        self.assertIsNone(cache.get(_key("resend-fail@example.com", "reset")))
        self.assertIsNone(cache.get(_cooldown_key("resend-fail@example.com", "reset")))

    @patch("apps.accounts.email_otp.send_mail", side_effect=[
        RuntimeError("mail unavailable"),
        RuntimeError("mail unavailable"),
        RuntimeError("mail unavailable"),
        None,
    ])
    def test_failed_email_delivery_does_not_consume_send_throttle(self, send_mail):
        for index in range(3):
            User.objects.create_user(f"+234801234567{index}", email=f"mail-fail-{index}@example.com")
            response = self.client.post("/api/auth/otp/send", {
                "email": f"mail-fail-{index}@example.com", "purpose": "reset",
            }, format="json")
            self.assertEqual(response.status_code, 502)

        User.objects.create_user("+2348012345679", email="mail-success@example.com")
        response = self.client.post("/api/auth/otp/send", {
            "email": "mail-success@example.com", "purpose": "reset",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        send_mail.assert_called()

    @override_settings(USE_REDIS=False)
    @patch("apps.sms.tasks.get_provider", side_effect=SMSError("provider down"))
    @patch("apps.sms.tasks.send_sms_task.retry")
    def test_eager_send_failure_marks_failed_without_retry(self, retry, provider):
        result = send_sms_task.run("2348012345678", "hello", "test", "eager-failure")
        self.assertEqual(result["status"], SMSLog.FAILED)
        self.assertEqual(SMSLog.objects.get(reference="eager-failure").status, SMSLog.FAILED)
        retry.assert_not_called()

    @patch("apps.sms.otp.send_sms_task.delay")
    def test_signup_creates_account_without_otp_or_sms(self, sms):
        response = self.client.post("/api/auth/signup", {
            "phone": "08012345678", "email": "signup@example.com", "full_name": "Test Customer",
            "password": "Valid-Passphrase-981!", "password_confirm": "Valid-Passphrase-981!",
            "policies_accepted": True,
        }, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertIn("token", response.data)
        account = User.objects.get(phone="+2348012345678")
        self.assertFalse(account.is_phone_verified)
        acceptance = PolicyAcceptance.objects.get(user=account)
        self.assertEqual(acceptance.terms_version, TERMS_VERSION)
        self.assertEqual(acceptance.privacy_version, PRIVACY_VERSION)
        sms.assert_not_called()

    def test_signup_requires_policy_acceptance(self):
        payload = {
            "phone": "08012345678", "email": "policy@example.com", "full_name": "Test Customer",
            "password": "Valid-Passphrase-981!", "password_confirm": "Valid-Passphrase-981!",
            "policies_accepted": False,
        }
        rejected = self.client.post("/api/auth/signup", payload, format="json")
        self.assertEqual(rejected.status_code, 400)
        self.assertFalse(User.objects.exists())
        self.assertFalse(PolicyAcceptance.objects.exists())

        payload["policies_accepted"] = True
        accepted = self.client.post("/api/auth/signup", payload, format="json")
        self.assertEqual(accepted.status_code, 201)
        self.assertEqual(PolicyAcceptance.objects.count(), 1)

    def test_email_password_login_issues_token_without_email_otp(self):
        staff_user = User.objects.create_user(
            "+2348012345678", "staff-password-123", email="staff@example.com", is_staff=True,
        )
        response = self.client.post("/api/auth/login", {
            "email": " STAFF@example.com ", "password": "staff-password-123",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["user"]["id"], str(staff_user.id))
        self.assertTrue(response.data["user"]["is_staff"])
        self.assertIn("token", response.data)
        from django.core import mail
        self.assertEqual(len(mail.outbox), 0)

    def test_password_login_rejects_unknown_email_and_wrong_password(self):
        User.objects.create_user("+2348012345679", "correct-password", email="known@example.com")
        for email, password in (("missing@example.com", "some-password"), ("known@example.com", "wrong-password")):
            response = self.client.post("/api/auth/login", {"email": email, "password": password}, format="json")
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.data["error"], "invalid_credentials")

    def test_email_otp_login_purpose_is_rejected(self):
        response = self.client.post("/api/auth/otp/send", {
            "email": "known@example.com", "purpose": "login",
        }, format="json")
        self.assertEqual(response.status_code, 400)

    def test_send_throttled_by_ip(self):
        cache.clear()
        for index in range(3):
            User.objects.create_user(f"+234801234567{index}", email=f"signup{index}@example.com")
            response = self.client.post("/api/auth/otp/send", {
                "email": f"signup{index}@example.com", "purpose": "reset",
            }, format="json")
            self.assertEqual(response.status_code, 200)
        response = self.client.post("/api/auth/otp/send", {
            "email": "signup4@example.com", "purpose": "reset",
        }, format="json")
        self.assertEqual(response.status_code, 429)

    def test_send_throttle_uses_forwarded_client_ip(self):
        cache.clear()
        for index in range(3):
            User.objects.create_user(f"+234801234567{index}", email=f"forwarded{index}@example.com")
            response = self.client.post("/api/auth/otp/send", {
                "email": f"forwarded{index}@example.com", "purpose": "reset",
            }, format="json", HTTP_X_FORWARDED_FOR=f"198.51.100.{index + 1}, 10.0.0.1")
            self.assertEqual(response.status_code, 200)

    @patch("apps.sms.throttles.cache.get", side_effect=RuntimeError("cache unavailable"))
    def test_otp_send_returns_503_when_throttle_cache_is_unavailable(self, cache_get):
        response = self.client.post("/api/auth/otp/send", {
            "email": "cache@example.com", "purpose": "reset",
        }, format="json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["detail"].code, "cache_unavailable")
        cache_get.assert_called_once()

    def test_signup_rejects_duplicate_email(self):
        User.objects.create_user("+2348012345678", email="taken@example.com")
        response = self.client.post("/api/auth/signup", {
            "phone": "08012345679", "email": "TAKEN@example.com", "full_name": "Test Customer",
            "password": "Valid-Passphrase-981!", "password_confirm": "Valid-Passphrase-981!",
            "policies_accepted": True,
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"], "email_in_use")

    def test_password_login_rejects_ambiguous_email(self):
        User.objects.create_user("+2348012345678", "shared-password", email="shared@example.com")
        User.objects.create_user("+2348012345679", "shared-password", email="SHARED@example.com")
        response = self.client.post("/api/auth/login", {
            "email": "shared@example.com", "password": "shared-password",
        }, format="json")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["error"], "invalid_credentials")


@override_settings(DEBUG=True, SMS_PROVIDER="console", SMS_ALLOWLIST=[])
class PaymentSMSTests(TestCase):
    def test_payment_sms_is_queued_once_after_verified_fulfilment(self):
        user = User.objects.create_user("+2348012345678", is_phone_verified=True)
        plan = Plan.objects.create(code="MONTHLY", name="Monthly", price_ngn_kobo=5000000,
                                   price_esp=Decimal("12.5"), duration_days=30)
        checkout = Checkout(reference="tx-sms-test", url="https://pay.example/tx-sms-test")
        with patch("apps.payments.providers.flutterwave.FlutterwaveAdapter.create_checkout", return_value=checkout):
            _, payment = initiate_payment(user, plan, "flutterwave", "sms-pay")
        with patch("apps.sms.tasks.send_sms_task.delay") as sms:
            with self.captureOnCommitCallbacks(execute=True):
                verification = Verification("SUCCESSFUL", Decimal("5000000"), "NGN")
                apply_verification(payment.id, verification, "webhook")
                apply_verification(payment.id, verification, "poll")
        self.assertEqual(sms.call_count, 1)
        self.assertEqual(sms.call_args.args[2:], ("access_code", f"access-{payment.provider_reference}"))
        self.assertIn("NETACESS_MONTHLY_", sms.call_args.args[1])


class ExpiryReminderTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("+2348012345678", is_phone_verified=True)
        self.plan = Plan.objects.create(code="MONTHLY", name="Monthly", price_ngn_kobo=5000000,
                                        price_esp=Decimal("12.5"))

    @override_settings(USE_REDIS=True)
    def test_reminder_queues_with_stable_reference(self):
        expires_at = timezone.now() + timedelta(days=2) - timedelta(minutes=30)
        subscription = Subscription.objects.create(
            user=self.user, plan=self.plan, starts_at=timezone.now(), expires_at=expires_at,
        )
        with patch("apps.sms.tasks.send_sms_task.delay") as sms:
            from apps.sms.tasks import send_expiry_reminders
            self.assertEqual(send_expiry_reminders(), 1)
        self.assertEqual(sms.call_args.args[2], "expiry_reminder")
        self.assertEqual(sms.call_args.args[3], f"reminder-{subscription.id}-{expires_at.date()}")
        self.assertIn(f"{expires_at:%b %d, %Y}", sms.call_args.args[1])

    @override_settings(USE_REDIS=False)
    def test_reminder_disabled_without_redis(self):
        from apps.sms.tasks import send_expiry_reminders
        self.assertEqual(send_expiry_reminders(), 0)


@override_settings(USE_REDIS=False, DEMO_MODE=True, DEMO_PHONE_ALLOWLIST={"2348012345678"},
                   SMS_PROVIDER="console", DEBUG=True,
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   CACHES={"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "django_cache"}},
                   CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
class DatabaseCacheFlowTests(TestCase):
    def setUp(self):
        call_command("createcachetable", verbosity=0)
        cache.clear()

    def test_full_otp_flow_without_redis(self):
        client = APIClient()
        user = User.objects.create_user("+2348012345678", "Old-Passphrase-981!", email="database@example.com")
        response = client.post("/api/auth/otp/send", {
            "email": "database@example.com", "purpose": "reset",
        }, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("code", response.data)
        from django.core import mail
        code = re.search(r"code is (\d{6})", mail.outbox[-1].body).group(1)
        verified = client.post("/api/auth/password/reset", {
            "email": "database@example.com", "code": code,
            "password": "New-Passphrase-481!", "password_confirm": "New-Passphrase-481!",
        }, format="json")
        self.assertEqual(verified.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("New-Passphrase-481!"))
        self.assertEqual(SMSLog.objects.filter(purpose="otp").count(), 0)
        self.assertEqual(len(mail.outbox), 1)