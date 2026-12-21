"use client";

import { useState } from "react";
import { AlertTriangle, CheckCircle2, Clock, MapPin, ShieldCheck } from "lucide-react";
import type { OrderPreviewData } from "@/lib/types";

interface Props {
  preview: OrderPreviewData;
  busy: boolean;
  onConfirm: (highValueAck: boolean) => void;
}

export function OrderPreviewCard({ preview, busy, onConfirm }: Props) {
  const [hvChecked, setHvChecked] = useState(false);
  const needsHvAck = Boolean(preview.requires_high_value_ack);
  const canConfirm = !busy && (!needsHvAck || hvChecked);

  return (
    <div className="rounded-2xl border border-brand-200 bg-brand-50/60 p-4 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <div>
          <span className="inline-flex items-center gap-1 rounded-full bg-brand-100 px-2 py-0.5 text-[11px] font-semibold text-brand-700">
            <ShieldCheck className="h-3.5 w-3.5" />
            Order Preview Ready
          </span>
          <h4 className="mt-1.5 text-sm font-semibold text-stone-900">
            {preview.restaurant.name}
          </h4>
          <p className="text-xs text-stone-500">
            {preview.restaurant.cuisine} · {preview.restaurant.city}
          </p>
        </div>
        <div className="flex items-center gap-1 rounded-lg bg-white px-2 py-1 text-xs font-medium text-stone-700 ring-1 ring-stone-200">
          <Clock className="h-3.5 w-3.5 text-brand-500" />
          ~{preview.eta_minutes} min
        </div>
      </div>

      <div className="mt-3 flex items-start gap-1.5 text-xs text-stone-600">
        <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-stone-400" />
        <span>{preview.delivery_address}</span>
      </div>

      <ul className="mt-3 space-y-1.5 border-y border-brand-200/70 py-2.5 text-xs">
        {preview.items.map((item) => (
          <li key={item.dish_id} className="flex justify-between gap-2 text-stone-800">
            <span>
              <span className="font-semibold">{item.quantity}×</span> {item.name}
            </span>
            <span className="font-medium tabular-nums">₹{item.line_total}</span>
          </li>
        ))}
      </ul>

      <div className="mt-2.5 space-y-1 text-xs text-stone-600">
        <div className="flex justify-between">
          <span>Subtotal</span>
          <span className="tabular-nums">₹{preview.subtotal}</span>
        </div>
        <div className="flex justify-between">
          <span>Delivery fee</span>
          <span className="tabular-nums">
            {Number(preview.delivery_fee) === 0 ? "Free" : `₹${preview.delivery_fee}`}
          </span>
        </div>
        <div className="flex justify-between">
          <span>GST (5%)</span>
          <span className="tabular-nums">₹{preview.taxes}</span>
        </div>
        <div className="flex justify-between border-t border-brand-200/70 pt-1.5 text-sm font-bold text-stone-900">
          <span>Total to pay</span>
          <span className="tabular-nums">₹{preview.total_amount}</span>
        </div>
      </div>

      {preview.budget_warning && (
        <div className="mt-3 flex items-start gap-2 rounded-xl bg-amber-50 p-2.5 text-xs text-amber-900 ring-1 ring-amber-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <span>{preview.budget_warning}</span>
        </div>
      )}

      {needsHvAck && (
        <label className="mt-3 flex cursor-pointer items-start gap-2 rounded-xl bg-white p-2.5 text-xs text-stone-800 ring-1 ring-amber-300">
          <input
            type="checkbox"
            checked={hvChecked}
            onChange={(e) => setHvChecked(e.target.checked)}
            className="mt-0.5 h-4 w-4 rounded border-stone-300 accent-brand-500"
          />
          <span>
            I explicitly approve placing this high-value order totaling{" "}
            <strong>₹{preview.total_amount}</strong> (above ₹2,000).
          </span>
        </label>
      )}

      <button
        type="button"
        disabled={!canConfirm}
        onClick={() => onConfirm(hvChecked)}
        className="mt-3 flex w-full items-center justify-center gap-1.5 rounded-xl bg-brand-500 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-600 disabled:cursor-not-allowed disabled:opacity-50"
      >
        <CheckCircle2 className="h-4 w-4" />
        {busy ? "Placing Order…" : `Confirm & Place Order · ₹${preview.total_amount}`}
      </button>
    </div>
  );
}
