import { useState } from "react";
import { Alert, Button, Input, Money } from "@/components/ui";
import { storeApi } from "@/services/store";
import { errorMessage } from "@/services/api";
import { date } from "@/utils/format";
import type { OrderDetail } from "@/types";

export function QrPayment({ order, orderKey, onChanged }: { order: OrderDetail; orderKey?: string; onChanged: (order: OrderDetail) => void }) {
  const [reference, setReference] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const qr = order.qr_payment;
  if (!qr || order.status !== "payment_pending") return null;
  const reviewing = qr.status === "qr_review";
  const expired = !reviewing && Date.now() >= Date.parse(qr.expires_at + "Z");
  return <section className="card mx-auto mt-8 max-w-xl p-6" aria-label="UPI QR payment">
    <h2 className="text-2xl">{reviewing ? "Payment awaiting review" : "Scan and pay by UPI"}</h2>
    {reviewing ? <>
      <p className="mt-3 text-sm text-kajal-700">Your transaction reference <strong>{qr.reference}</strong> has been submitted. The store will check receipt and confirm your order. Please do not pay again.</p>
      <p className="mt-2 text-sm text-kajal-500">Payment is not yet confirmed. Contact the store if you need to correct the reference.</p>
    </> : expired ? <Alert tone="warning" className="mt-4">The payment window has expired. Please contact the store if you already paid; do not pay this QR again.</Alert> : <>
      <p className="mt-3 text-sm text-kajal-700">Pay exactly <Money value={order.grand_total} className="font-semibold" />{qr.payee_name ? <> to <strong>{qr.payee_name}</strong></> : ""}. Check the recipient name in your UPI app before paying.</p>
      <img src={qr.image_url} alt="Scan this QR code in your UPI app to pay for your order" className="mx-auto my-5 max-h-80 max-w-full rounded-xl border bg-white p-3 object-contain" />
      <a href={qr.image_url} target="_blank" rel="noreferrer" className="link-underline block text-center text-sm">Open QR image to save or scan</a>
      <p className="mt-4 text-sm text-kajal-500">On the same phone, save the image and use your UPI app’s scan-from-gallery option. Complete payment by {date(qr.expires_at, "long")}. Enter the transaction reference / UTR from your successful payment below.</p>
      <form className="mt-5 space-y-4" onSubmit={async (e) => {
        e.preventDefault(); setBusy(true); setError(null);
        try { onChanged(await storeApi.submitQrPayment(order.order_number, reference.trim(), orderKey ?? order.order_key)); }
        catch (err) { setError(errorMessage(err)); }
        finally { setBusy(false); }
      }}>
        <Input label="UPI transaction reference / UTR" value={reference} onChange={(e) => setReference(e.target.value)} minLength={6} maxLength={64} pattern="[A-Za-z0-9-]+" required autoComplete="off" hint="Submitting a reference does not automatically mark your order as paid." />
        {error && <Alert tone="error">{error}</Alert>}
        <Button type="submit" loading={busy} block>Submit payment reference</Button>
      </form>
    </>}
  </section>;
}
