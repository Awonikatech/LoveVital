import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QrPayment } from "@/components/checkout/QrPayment";
import { storeApi } from "@/services/store";
import type { OrderDetail } from "@/types";

vi.mock("@/services/store", () => ({ storeApi: { submitQrPayment: vi.fn() } }));

let host: HTMLDivElement;
let root: Root;
const order = (qr = {}): OrderDetail => ({
  order_number: "SWK-QR-1", grand_total: "899.00", status: "payment_pending", payment_status: "pending",
  payment_method: "upi_qr", order_key: "guest-capability",
  qr_payment: { image_url: "/media/uploads/payment-qr/qr.png", payee_name: "LoveVital", status: "qr_pending",
    expires_at: "2099-01-01T00:00:00", ...qr },
} as OrderDetail);

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  host = document.createElement("div"); document.body.append(host); root = createRoot(host);
  vi.clearAllMocks();
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

describe("Manual QR payment", () => {
  it("shows the exact order total, payee and reference form without claiming receipt", () => {
    act(() => root.render(<QrPayment order={order()} onChanged={vi.fn()} />));
    expect(host.textContent).toContain("899");
    expect(host.textContent).toContain("LoveVital");
    expect(host.textContent).toContain("does not automatically mark your order as paid");
    expect(host.querySelector("img")).toHaveAttribute("src", "/media/uploads/payment-qr/qr.png");
    expect(host.querySelector("form")).not.toBeNull();
  });

  it("submits the reference with the guest order key and accepts the server response", async () => {
    const onChanged = vi.fn();
    const updated = order({ status: "qr_review", reference: "123456789012" });
    vi.mocked(storeApi.submitQrPayment).mockResolvedValue(updated);
    act(() => root.render(<QrPayment order={order()} onChanged={onChanged} />));
    const input = host.querySelector("input")!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "123456789012");
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () => { host.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })); });
    expect(storeApi.submitQrPayment).toHaveBeenCalledWith("SWK-QR-1", "123456789012", "guest-capability");
    expect(onChanged).toHaveBeenCalledWith(updated);
  });

  it("shows awaiting-review state without allowing a duplicate payment", () => {
    act(() => root.render(<QrPayment order={order({ status: "qr_review", reference: "123456789012" })} onChanged={vi.fn()} />));
    expect(host.textContent).toContain("not yet confirmed");
    expect(host.textContent).toContain("123456789012");
    expect(host.textContent).toContain("do not pay again");
    expect(host.querySelector("form")).toBeNull();
    expect(host.querySelector("img")).toBeNull();
  });

  it("does not offer payment after expiry or cancellation", () => {
    act(() => root.render(<QrPayment order={order({ expires_at: "2020-01-01T00:00:00" })} onChanged={vi.fn()} />));
    expect(host.textContent).toContain("expired");
    expect(host.querySelector("form")).toBeNull();
    act(() => root.render(<QrPayment order={{ ...order(), status: "cancelled" }} onChanged={vi.fn()} />));
    expect(host.textContent).toBe("");
  });
});
