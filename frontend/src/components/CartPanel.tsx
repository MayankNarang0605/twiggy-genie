"use client";

import { AlertTriangle, Clock, ShoppingBag, UtensilsCrossed } from "lucide-react";
import type { CartData, OrderPreviewData } from "@/lib/types";
import { OrderPreviewCard } from "./OrderPreviewCard";

interface Props {
  cart: CartData | null;
  preview: OrderPreviewData | null;
  busy: boolean;
  onRequestPreview: () => void;
  onConfirmOrder: (highValueAck: boolean) => void;
}

export function CartPanel({
  cart,
  preview,
  busy,
  onRequestPreview,
  onConfirmOrder,
}: Props) {
  const hasItems = Boolean(cart && cart.items && cart.items.length > 0);

  return (
    <div className="flex h-full flex-col gap-4 overflow-y-auto p-4">
      {!hasItems && !preview ? (
        <div className="flex flex-1 flex-col items-center justify-center py-12 text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-stone-100 text-stone-400">
            <ShoppingBag className="h-6 w-6" />
          </div>
          <p className="mt-3 text-sm font-medium text-stone-700">Your cart is empty</p>
          <p className="mt-1 max-w-[210px] text-xs text-stone-500">
            Ask Genie to find dishes matching your diet, spice level, and budget.
          </p>
        </div>
      ) : null}

      {hasItems && cart && (
        <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
          {cart.restaurant && (
            <div className="mb-3 flex items-start justify-between gap-2 border-b border-stone-100 pb-3">
              <div>
                <div className="flex items-center gap-1.5 text-sm font-semibold text-stone-900">
                  <UtensilsCrossed className="h-3.5 w-3.5 text-brand-500" />
                  {cart.restaurant.name}
                </div>
                <p className="mt-0.5 text-xs text-stone-500">
                  {cart.restaurant.cuisine} · {cart.restaurant.city}
                </p>
              </div>
              {cart.eta_minutes ? (
                <span className="inline-flex items-center gap-1 rounded-lg bg-stone-50 px-2 py-1 text-xs font-medium text-stone-600 ring-1 ring-stone-200">
                  <Clock className="h-3 w-3 text-brand-500" />
                  {cart.eta_minutes}m
                </span>
              ) : null}
            </div>
          )}

          <ul className="space-y-2.5">
            {cart.items.map((item) => (
              <li key={item.item_id} className="flex items-start justify-between gap-2 text-xs">
                <div>
                  <p className="font-medium text-stone-900">
                    {item.quantity}× {item.name}
                  </p>
                  <div className="mt-0.5 flex flex-wrap gap-1">
                    {item.jain_friendly ? (
                      <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                        Jain
                      </span>
                    ) : item.veg_type === "veg" ? (
                      <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                        Veg
                      </span>
                    ) : item.veg_type === "egg" ? (
                      <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-700">
                        Egg
                      </span>
                    ) : (
                      <span className="rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-medium text-red-700">
                        Non-veg
                      </span>
                    )}
                    <span className="text-[10px] text-stone-400">₹{item.unit_price} each</span>
                  </div>
                </div>
                <span className="font-semibold tabular-nums text-stone-800">
                  ₹{item.line_total}
                </span>
              </li>
            ))}
          </ul>

          <div className="mt-4 space-y-1.5 border-t border-stone-100 pt-3 text-xs text-stone-600">
            <div className="flex justify-between">
              <span>Subtotal</span>
              <span className="tabular-nums">₹{cart.subtotal}</span>
            </div>
            <div className="flex justify-between">
              <span>Delivery fee</span>
              <span className="tabular-nums">
                {Number(cart.delivery_fee) === 0 ? "Free" : `₹${cart.delivery_fee}`}
              </span>
            </div>
            <div className="flex justify-between">
              <span>GST (5%)</span>
              <span className="tabular-nums">₹{cart.taxes}</span>
            </div>
            <div className="flex justify-between border-t border-stone-100 pt-2 text-sm font-bold text-stone-900">
              <span>Total</span>
              <span className="tabular-nums">₹{cart.total_amount}</span>
            </div>
          </div>

          {cart.warnings && cart.warnings.length > 0 && (
            <div className="mt-3 space-y-1.5">
              {cart.warnings.map((w, i) => (
                <div
                  key={i}
                  className="flex items-start gap-1.5 rounded-xl bg-amber-50 px-2.5 py-2 text-[11px] text-amber-900 ring-1 ring-amber-200/70"
                >
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          {!preview && (
            <button
              type="button"
              disabled={busy}
              onClick={onRequestPreview}
              className="mt-4 w-full rounded-xl bg-stone-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-stone-800 disabled:opacity-50"
            >
              {busy ? "Preparing preview…" : "Review Order Preview"}
            </button>
          )}
        </div>
      )}

      {preview && (
        <OrderPreviewCard
          preview={preview}
          busy={busy}
          onConfirm={onConfirmOrder}
        />
      )}
    </div>
  );
}
