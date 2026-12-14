"""Payment availability and manual QR payment lifecycle, without external payments."""
import base64
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import utcnow
from app.models import InventoryReservation, Order, PaymentEvent
from app.services import inventory_service
from app.tests.conftest import add_to_cart, checkout, guest_cart, inv, mock_pay, place_order, start_payment, verify

API = "/api/v1/admin/payment-gateway"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aRZkAAAAASUVORK5CYII=")
GLD = "JW-EAR-001-GLD"


@pytest.fixture
def qr_options(client, admin_h, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "MEDIA_DIR", str(tmp_path))
    r = client.post(API + "/qr-image", headers=admin_h, files={"file": ("qr.png", PNG, "image/png")})
    assert r.status_code == 201, r.text
    options = {"gateway_enabled": False, "cod_enabled": True, "qr_enabled": True,
               "qr_image_url": r.json()["url"], "qr_payee_name": "LoveVital"}
    r = client.put(API + "/options", headers=admin_h, json=options)
    assert r.status_code == 200, r.text
    return options


def qr_order(client, catalog, cust_h):
    return place_order(client, cust_h, [(catalog.vid(GLD), 1)], payment_method="upi_qr")


def submit(client, order, headers, reference="123456789012"):
    return client.post(f"/api/v1/orders/{order['order_number']}/qr-payment", headers=headers,
                       json={"reference": reference, "order_key": order.get("order_key")})


def confirm(client, order, headers, reference="123456789012"):
    return client.post(f"/api/v1/admin/orders/{order['id']}/qr-payment/confirm", headers=headers,
                       json={"reference": reference})


def test_options_require_admin_and_valid_upload(client, staff_h, admin_h):
    assert client.put(API + "/options", headers=staff_h, json={}).status_code == 403
    assert client.post(API + "/qr-image", headers=staff_h, files={"file": ("qr.png", PNG, "image/png")}).status_code == 403
    assert client.put(API + "/options", headers=admin_h, json={"qr_enabled": True}).status_code == 422
    for url in ("https://example.com/qr.png", "/media/uploads/payment-qr/../secret", "/media/uploads/payment-qr/missing.png"):
        assert client.put(API + "/options", headers=admin_h, json={"qr_enabled": True, "qr_image_url": url}).status_code == 422
    assert client.post(API + "/qr-image", headers=admin_h, files={"file": ("qr.png", b"invalid", "image/png")}).status_code == 422


def test_off_blocks_checkout_and_retry_but_allows_confirmation(client, catalog, cust_h, admin_h):
    order = place_order(client, cust_h, [(catalog.vid(GLD), 1)])
    po = start_payment(client, cust_h, order)
    assert client.put(API + "/options", headers=admin_h, json={"gateway_enabled": False}).status_code == 200
    r = client.post("/api/v1/payments/razorpay/create-order", headers=cust_h, json={"order_id": str(order["id"])})
    assert r.status_code == 422 and r.json()["error"]["code"] == "payment_method_disabled"
    add_to_cart(client, cust_h, catalog.vid(GLD))
    checkout(client, cust_h, expect=422)
    sim = mock_pay(client, po["razorpay_order_id"])
    assert verify(client, sim).json()["status"] == "paid"
    # Switching availability back on requires no credentials and preserves the gateway mode.
    assert client.put(API + "/options", headers=admin_h, json={"gateway_enabled": True}).json()["mode"] == "mock"
    assert checkout(client, cust_h)["order"]["payment_method"] == "razorpay"


def test_cod_and_qr_disabled_enforced_by_server(client, catalog, cust_h, admin_h):
    client.put(API + "/options", headers=admin_h, json={"gateway_enabled": False, "cod_enabled": False})
    add_to_cart(client, cust_h, catalog.vid(GLD))
    for method in ("cod", "upi_qr", "razorpay"):
        checkout(client, cust_h, payment_method=method, expect=422)
    quote = client.post("/api/v1/checkout/validate", headers=cust_h, json={"payment_method": "cod"}).json()
    assert not quote["cod_available"]
    assert not quote["payment_options"]["gateway_enabled"]


def test_qr_reference_requires_admin_verification_and_is_idempotent(client, catalog, cust_h, admin_h, staff_h, db, qr_options):
    order = qr_order(client, catalog, cust_h)
    assert order["status"] == "payment_pending" and order["payment_status"] == "pending"
    assert order["qr_payment"]["image_url"] == qr_options["qr_image_url"]
    assert not order["can_pay"]
    assert inv(db, catalog.vid(GLD)).quantity_reserved == 1
    assert confirm(client, order, admin_h).status_code == 409  # Reference not submitted.
    r = submit(client, order, cust_h)
    assert r.status_code == 200, r.text
    assert r.json()["payment_status"] == "pending" and r.json()["qr_payment"]["status"] == "qr_review"
    assert submit(client, order, cust_h).status_code == 200
    assert confirm(client, order, staff_h).status_code == 403
    assert confirm(client, order, admin_h, "999999999999").status_code == 409
    r = confirm(client, order, admin_h)
    assert r.status_code == 200, r.text
    assert r.json()["payment_status"] == "paid" and r.json()["status"] == "payment_confirmed"
    assert confirm(client, order, admin_h).status_code == 200
    assert inv(db, catalog.vid(GLD)).quantity_on_hand == 9
    assert inv(db, catalog.vid(GLD)).quantity_reserved == 0


def test_reference_cannot_be_reused_and_other_customer_cannot_submit(client, catalog, cust_h, admin_h, users, db, qr_options):
    from app.tests.conftest import headers_for
    first = qr_order(client, catalog, cust_h)
    second = qr_order(client, catalog, cust_h)
    assert submit(client, first, cust_h).status_code == 200
    assert submit(client, second, cust_h).status_code == 409
    body = {"reference": "888888888888"}
    r = client.post(f"/api/v1/orders/{second['order_number']}/qr-payment", headers=headers_for(users.customer2), json=body)
    assert r.status_code == 403
    assert confirm(client, first, cust_h).status_code == 403


def test_guest_can_submit_with_order_key(client, catalog, admin_h, qr_options):
    headers = guest_cart(client)
    add_to_cart(client, headers, catalog.vid(GLD))
    order = checkout(client, headers, payment_method="upi_qr", email="guest@example.com")["order"]
    assert submit(client, order, headers).status_code == 200
    r = client.post(f"/api/v1/orders/{order['order_number']}/qr-payment", json={"reference": "123456789012"})
    assert r.status_code == 404


def test_submitted_qr_keeps_stock_and_snapshot_until_review(client, catalog, cust_h, admin_h, db, qr_options):
    order = qr_order(client, catalog, cust_h)
    assert submit(client, order, cust_h).status_code == 200
    client.put(API + "/options", headers=admin_h, json={"gateway_enabled": False, "qr_enabled": False})
    db_order = db.get(Order, order["id"])
    db_order.placed_at = utcnow() - timedelta(days=2)
    for r in db.scalars(select(InventoryReservation).where(InventoryReservation.order_id == db_order.id)):
        r.expires_at = utcnow() - timedelta(days=1)
    db.commit()
    inventory_service.sweep_expired(db)
    db.expire_all()
    assert db.get(Order, order["id"]).status == "payment_pending"
    assert inv(db, catalog.vid(GLD)).quantity_reserved == 1
    assert confirm(client, order, admin_h).status_code == 200


def test_unsubmitted_qr_expires_and_cannot_be_confirmed(client, catalog, cust_h, admin_h, db, qr_options):
    order = qr_order(client, catalog, cust_h)
    event = db.scalar(select(PaymentEvent).where(PaymentEvent.event_id == f"qr:{order['id']}"))
    event.payload = {**event.payload, "expires_at": (utcnow() - timedelta(seconds=1)).isoformat()}
    db.commit()
    assert submit(client, order, cust_h).status_code == 409
    db_order = db.get(Order, order["id"])
    db_order.placed_at = utcnow() - timedelta(hours=settings.PENDING_ORDER_TTL_HOURS + 1)
    for reservation in db.scalars(select(InventoryReservation).where(InventoryReservation.order_id == db_order.id)):
        reservation.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    db.expire_all()
    inventory_service.sweep_expired(db)
    assert inv(db, catalog.vid(GLD)).quantity_reserved == 0
    assert confirm(client, order, admin_h).status_code == 409


def test_qr_refund_stays_pending_until_store_records_transfer(client, catalog, cust_h, admin_h, staff_h, db, qr_options):
    order = qr_order(client, catalog, cust_h)
    submit(client, order, cust_h)
    confirm(client, order, admin_h)
    r = client.post(f"/api/v1/admin/orders/{order['id']}/cancel", headers=admin_h, json={"reason": "Customer requested cancellation"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["payment_status"] == "refund_pending" and data["status"] == "refund_initiated"
    refund_id = data["refunds"][0]["id"]
    url = f"/api/v1/admin/orders/{order['id']}/refunds/{refund_id}/confirm"
    assert client.post(url, headers=staff_h, json={"reference": "refund123456"}).status_code == 403
    r = client.post(url, headers=admin_h, json={"reference": "refund123456"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "refunded" and r.json()["refunds"][0]["status"] == "processed"
    assert client.post(url, headers=admin_h, json={"reference": "refund123456"}).status_code == 200
    assert inv(db, catalog.vid(GLD)).quantity_on_hand == 10
