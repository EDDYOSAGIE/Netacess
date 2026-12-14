import hashlib
import logging

from django.core.cache import cache
from rest_framework.exceptions import APIException
from rest_framework.throttling import BaseThrottle

log = logging.getLogger(__name__)


class CacheUnavailable(APIException):
    status_code = 503
    default_detail = "Authentication service is temporarily unavailable. Please try again shortly."
    default_code = "cache_unavailable"


def get_client_ip(request):
    forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded_for:
        client_ip = forwarded_for.split(",", 1)[0].strip()
        if client_ip:
            return client_ip
    return request.META.get("REMOTE_ADDR", "unknown")


class OTPEmailIPThrottle(BaseThrottle):
    limits = ((60, 3), (3600, 10))

    def allow_request(self, request, view):
        email = str(request.data.get("email", "")).strip().lower()
        email_hash = hashlib.sha256(email.encode()).hexdigest()
        ip = get_client_ip(request)
        keys = []
        try:
            for identity in (f"email:{email_hash}", f"ip:{ip}"):
                for period, limit in self.limits:
                    key = f"auth:throttle:{identity}:{period}"
                    current = cache.get(key, 0)
                    if current >= limit:
                        self.wait_seconds = period
                        return False
                    keys.append((key, period))
            for key, period in keys:
                if cache.add(key, 1, timeout=period):
                    continue
                try:
                    cache.incr(key)
                except ValueError:
                    cache.add(key, 1, timeout=period)
        except Exception as exc:
            log.error("OTP throttle cache unavailable (%s)", type(exc).__name__)
            raise CacheUnavailable() from None
        request._otp_throttle_keys = [key for key, _ in keys]
        return True

    @staticmethod
    def refund(request):
        for key in getattr(request, "_otp_throttle_keys", []):
            try:
                cache.decr(key)
            except ValueError:
                pass
            except Exception as exc:
                log.warning("OTP throttle refund failed (%s)", type(exc).__name__)
        request._otp_throttle_keys = []

    def wait(self):
        return getattr(self, "wait_seconds", None)