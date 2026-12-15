import logging

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth import get_user_model
from django.db import transaction
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.email_otp import EmailOTPError, send_email_otp, verify_email_otp
from apps.accounts.models import AuthToken, PolicyAcceptance, User
from apps.accounts.policies import PRIVACY_VERSION, TERMS_VERSION

from .throttles import CacheUnavailable, OTPEmailIPThrottle

log = logging.getLogger(__name__)


class OTPDataSerializer(serializers.Serializer):
    email = serializers.EmailField()
    phone = serializers.CharField(required=False, allow_blank=True, default="")
    purpose = serializers.ChoiceField(choices=("reset",), required=False, default="reset")

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        return attrs


class OTPVerifySerializer(OTPDataSerializer):
    code = serializers.RegexField(r"^\d{6}$")


class SignupSerializer(serializers.Serializer):
    email = serializers.EmailField()
    phone = serializers.CharField()
    full_name = serializers.CharField(max_length=120)
    password = serializers.CharField(min_length=8, write_only=True, trim_whitespace=False)
    password_confirm = serializers.CharField(min_length=8, write_only=True, trim_whitespace=False)
    policies_accepted = serializers.BooleanField()

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({"password_confirm": "Passwords do not match."})
        if not attrs["policies_accepted"]:
            raise serializers.ValidationError({"policies_accepted": "You must accept the Terms and Privacy Notice."})
        try:
            validate_password(attrs["password"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from None

        from .providers import SMSError, normalize_ng
        try:
            attrs["phone"] = "+" + normalize_ng(attrs["phone"])
        except SMSError:
            raise serializers.ValidationError({"phone": "Enter a valid phone number."}) from None
        return attrs


class PasswordResetSerializer(serializers.Serializer):
    email = serializers.EmailField()
    code = serializers.RegexField(r"^\d{6}$")
    password = serializers.CharField(min_length=8, write_only=True, trim_whitespace=False)
    password_confirm = serializers.CharField(min_length=8, write_only=True, trim_whitespace=False)

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({"password_confirm": "Passwords do not match."})
        try:
            validate_password(attrs["password"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from None
        return attrs


class StaffPasswordLoginSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)


class SignupView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [OTPEmailIPThrottle]

    def post(self, request):
        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            if User.objects.filter(email__iexact=data["email"]).exists():
                return Response({"error": "email_in_use", "message": "An account already uses this email."}, status=400)
            if User.objects.filter(phone=data["phone"]).exists():
                return Response({"error": "phone_in_use", "message": "An account already uses this phone number."}, status=400)
            user = User.objects.create_user(
                data["phone"], data["password"], full_name=data["full_name"], email=data["email"],
            )
            PolicyAcceptance.objects.create(
                user=user,
                terms_version=TERMS_VERSION,
                privacy_version=PRIVACY_VERSION,
            )
            token = AuthToken.issue(user)
        return Response({"token": token, "user": {
            "id": str(user.id), "phone": user.phone, "full_name": user.full_name, "is_staff": user.is_staff,
        }}, status=status.HTTP_201_CREATED)


class PasswordResetView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [OTPEmailIPThrottle]

    def post(self, request):
        serializer = PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not User.objects.filter(email__iexact=data["email"], is_active=True).exists():
            return Response({"sent": True, "expires_in": settings.OTP_TTL_SECONDS,
                             "resend_after": settings.OTP_RESEND_SECONDS}, status=status.HTTP_200_OK)
        try:
            verify_email_otp(data["email"], "reset", data["code"])
        except EmailOTPError:
            return Response({"error": "invalid_code", "message": "The code is invalid or expired."}, status=400)

        with transaction.atomic():
            matches = User.objects.filter(email__iexact=data["email"], is_active=True)
            if matches.count() != 1:
                return Response({"error": "invalid_code", "message": "The code is invalid or expired."}, status=400)
            user = matches.first()
            user.set_password(data["password"])
            user.save(update_fields=["password"])
            AuthToken.objects.filter(user=user).delete()
        return Response({"reset": True})


class PasswordLoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)

    def validate_email(self, value):
        return value.strip().lower()


class OTPSendView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [OTPEmailIPThrottle]

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        if response.status_code == status.HTTP_400_BAD_REQUEST:
            OTPEmailIPThrottle.refund(self.request)
        return response

    def post(self, request):
        serializer = OTPDataSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            send_email_otp(data["email"], data["purpose"])
        except EmailOTPError as exc:
            OTPEmailIPThrottle.refund(request)
            code = status.HTTP_429_TOO_MANY_REQUESTS if exc.code == "too_soon" else status.HTTP_502_BAD_GATEWAY
            return Response({"error": exc.code, "message": exc.message}, status=code)
        except Exception as exc:
            OTPEmailIPThrottle.refund(request)
            log.error("OTP request infrastructure unavailable (%s)", type(exc).__name__)
            raise CacheUnavailable() from None
        return Response({"sent": True, "expires_in": settings.OTP_TTL_SECONDS,
                         "resend_after": settings.OTP_RESEND_SECONDS}, status=status.HTTP_200_OK)


class StaffPasswordLoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "staff_login"

    def post(self, request):
        serializer = StaffPasswordLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        password = serializer.validated_data["password"]
        staff_users = get_user_model().objects.filter(is_staff=True, is_active=True)
        matches = [user for user in staff_users.iterator() if user.check_password(password)]
        if len(matches) != 1:
            return Response(
                {"error": "invalid_staff_credentials", "message": "Password is not valid for a unique staff account."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        user = matches[0]
        return Response({
            "verified": True,
            "token": AuthToken.issue(user),
            "user": {"id": str(user.id), "phone": user.phone, "full_name": user.full_name, "is_staff": True},
        })


class PasswordLoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password_login"

    def post(self, request):
        serializer = PasswordLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        matches = User.objects.filter(email__iexact=data["email"], is_active=True)
        if matches.count() != 1:
            return Response(
                {"error": "invalid_credentials", "message": "Email or password is incorrect."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        user = matches.first()
        if not user.check_password(data["password"]):
            return Response(
                {"error": "invalid_credentials", "message": "Email or password is incorrect."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        return Response({"verified": True, "token": AuthToken.issue(user), "user": {
            "id": str(user.id), "phone": user.phone, "full_name": user.full_name, "is_staff": user.is_staff,
        }})


class OTPVerifyView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request):
        serializer = OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            verify_email_otp(data["email"], data["purpose"], data["code"])
        except EmailOTPError:
            return Response({"error": "invalid_code", "message": "The code is invalid or expired."}, status=400)
        return Response({"verified": True})

