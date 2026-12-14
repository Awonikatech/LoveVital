import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Payments from "@/pages/admin/Payments";
import { adminApi, type GatewaySettings } from "@/services/admin";

vi.mock("@/services/admin", () => ({ adminApi: {
  paymentGateway: vi.fn(), savePaymentOptions: vi.fn(), savePaymentGateway: vi.fn(),
} }));

const settings: GatewaySettings = {
  mode: "mock", source: "env", key_id: "", key_secret_set: false, key_secret_hint: null,
  webhook_secret_set: false, webhook_secret_hint: null, webhook_url: "/api/v1/payments/razorpay/webhook",
  webhook_events: [], production: false,
  options: { gateway_enabled: true, cod_enabled: true, qr_enabled: false, qr_image_url: "", qr_payee_name: "" },
};

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(["admin", "payment-gateway"], settings);
  vi.mocked(adminApi.paymentGateway).mockResolvedValue(settings);
  vi.mocked(adminApi.savePaymentOptions).mockResolvedValue(settings);
  return render(<QueryClientProvider client={client}><Payments /></QueryClientProvider>);
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe("Admin payment options", () => {
  it("turns off the gateway independently of its saved keys and COD", async () => {
    show();
    await userEvent.click(screen.getByRole("switch", { name: "Enable Razorpay payment gateway" }));
    await userEvent.click(screen.getByRole("button", { name: "Save checkout payment options" }));
    await waitFor(() => expect(adminApi.savePaymentOptions).toHaveBeenCalledWith({ ...settings.options, gateway_enabled: false }));
    expect(adminApi.savePaymentGateway).not.toHaveBeenCalled();
  });

  it("requires an uploaded QR before allowing QR payments to be enabled", async () => {
    show();
    await userEvent.click(screen.getByRole("switch", { name: "Enable UPI QR payments" }));
    expect(screen.getByText("Upload your payment QR image before enabling this option.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save checkout payment options" })).toBeDisabled();
    expect(adminApi.savePaymentOptions).not.toHaveBeenCalled();
  });
});
