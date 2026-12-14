"""Manual UPI QR payments: a customer reference never proves receipt of funds."""
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.database import utcnow
from app.core.errors import Conflict
from app.core.money import to_paise
from app.models import InventoryReservation, Order, Payment, PaymentEvent
from app.services import inventory_service, order_service, payment_options
from app.services.common import audit


def create_qr_payment(db, order: Order) -> None:
    opts = payment_options.available(db)
    payment = Payment(order_id=order.id, provider="upi_qr", mode="manual", method="upi",
                      amount_paise=to_paise(order.grand_total), currency=order.currency,
                      status="qr_pending", attempts=0, amount_refunded_paise=0)
    db.add(payment)
    db.flush()
    expires = utcnow() + timedelta(hours=settings.PENDING_ORDER_TTL_HOURS)
    for r in db.scalars(select(InventoryReservation).where(InventoryReservation.order_id == order.id)):
        r.expires_at = expires
    db.add(PaymentEvent(payment_id=payment.id, event_id=f"qr:{order.id}", event_type="qr.created", source="system",
                        payload={"image_url": opts["qr_image_url"], "payee_name": opts["qr_payee_name"],
                                 "expires_at": expires.isoformat()}, processing_result="pending"))
    db.flush()


def qr_details(db, order: Order) -> dict | None:
    if order.payment_method != "upi_qr":
        return None
    event = db.scalar(select(PaymentEvent).where(PaymentEvent.event_id == f"qr:{order.id}"))
    if not event:
        return None
    p = db.get(Payment, event.payment_id)
    return {**event.payload, "status": p.status}


def submit_reference(db, order: Order, reference: str) -> None:
    order = db.scalar(select(Order).where(Order.id == order.id).with_for_update())
    details = qr_details(db, order)
    if not details or order.status != "payment_pending" or order.payment_status != "pending":
        raise Conflict("This order is no longer awaiting a QR payment", code="not_payable")
    reference = reference.strip().upper()
    if details.get("reference") == reference:
        return
    payment = next(p for p in order.payments if p.provider == "upi_qr")
    if payment.status != "qr_pending":
        raise Conflict("Your payment reference is already awaiting review", code="qr_already_submitted")
    event = db.scalar(select(PaymentEvent).where(PaymentEvent.event_id == f"qr:{order.id}"))
    if utcnow().isoformat() > event.payload["expires_at"]:
        raise Conflict("This payment window has expired. Contact the store if you have already paid.", code="qr_expired")
    db.add(PaymentEvent(payment_id=payment.id, event_id=f"qr-reference:{reference}", event_type="qr.submitted",
                        source="customer", payload={"reference": reference}, processing_result="awaiting_review"))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Conflict("This transaction reference has already been submitted", code="qr_reference_used")
    event.payload = {**event.payload, "reference": reference, "submitted_at": utcnow().isoformat()}
    payment.status = "qr_review"
    audit(db, None, "payment.qr_submitted", "order", order.id, {"reference": reference})
    db.flush()


def confirm_receipt(db, order: Order, actor, reference: str, ip: str | None = None) -> None:
    order = db.scalar(select(Order).where(Order.id == order.id).with_for_update())
    details = qr_details(db, order)
    if not details or reference.strip().upper() != details.get("reference"):
        raise Conflict("Confirm the customer's submitted transaction reference", code="qr_reference_mismatch")
    if order.payment_status == "paid":
        return
    if order.status != "payment_pending" or details["status"] != "qr_review":
        raise Conflict("This QR payment cannot be confirmed", code="not_payable")
    if not inventory_service.commit(db, order):
        raise Conflict("Stock is no longer available. Resolve this order before confirming receipt.", code="insufficient_stock")
    payment = next(p for p in order.payments if p.provider == "upi_qr")
    payment.status, payment.captured_at = "captured", utcnow()
    order.payment_status, order.paid_at = "paid", utcnow()
    order_service.transition(db, order, "payment_confirmed", actor=actor,
                             note=f"UPI payment verified by administrator: {reference}")
    audit(db, actor, "payment.qr_confirmed", "order", order.id, {"reference": reference}, ip)
    from app.services.notification_service import queue_order_email
    queue_order_email(order, "order_confirmed")
