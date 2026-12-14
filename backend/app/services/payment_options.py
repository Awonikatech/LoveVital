"""Checkout availability, independent of gateway credentials and mode."""
from app.core.errors import ValidationFailed
from app.services.common import get_setting

SETTING_KEY = "payment_options"
DEFAULTS = {"gateway_enabled": True, "cod_enabled": True, "qr_enabled": False,
            "qr_image_url": "", "qr_payee_name": ""}


def options(db) -> dict:
    stored = get_setting(db, SETTING_KEY) or {}
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in DEFAULTS}}


def available(db) -> dict:
    data = options(db)
    data["qr_enabled"] = bool(data["qr_enabled"] and data["qr_image_url"])
    return data


def require_enabled(db, method: str) -> None:
    key = {"razorpay": "gateway_enabled", "cod": "cod_enabled", "upi_qr": "qr_enabled"}.get(method)
    if not key or not available(db)[key]:
        raise ValidationFailed("This payment method is currently unavailable. Choose another payment option.",
                               code="payment_method_disabled")
