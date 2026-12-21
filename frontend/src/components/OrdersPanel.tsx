"use client";

import { CheckCircle2, Clock, Package, XCircle } from "lucide-react";
import { ORDER_STAGES, type OrderData } from "@/lib/types";

interface Props {
  orders: OrderData[];
  busyId: string | null;
  onCancel: (orderNumber: string) => void;
  onAdvance: (orderNumber: string) => void;
}

const STATUS_BADGE: Record<string, string> = {
  PLACED: "bg-blue-50 text-blue-700 ring-blue-200",
  ACCEPTED: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  PREPARING: "bg-amber-50 text-amber-700 ring-amber-200",
  OUT_FOR_DELIVERY: "bg-brand-50 text-brand-700 ring-brand-200",
  DELIVERED: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  CANCELLED: "bg-stone-100 text-stone-600 ring-stone-200",
};

export function OrdersPanel({ orders, busyId, onCancel, onAdvance }: Props) {
  if (!orders || orders.length === 0) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-6 text-center">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-stone-100 text-stone-400">
          <Package className="h-6 w-6" />
        </div>
        <p className="mt-3 text-sm font-medium text-stone-700">No orders yet</p>
        <p className="mt-1 max-w-[210px] text-xs text-stone-500">
          Confirmed orders will appear here with live lifecycle tracking.
        </p>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col gap-3 overflow-y-auto p-4">
      {orders.map((order) => {
        const stageIdx = ORDER_STAGES.indexOf(order.status as (typeof ORDER_STAGES)[number]);
        const canCancel = order.status === "PLACED" || order.status === "ACCEPTED";
        const canAdvance =
          order.status !== "DELIVERED" && order.status !== "CANCELLED";
        const isBusy = busyId === order.order_number;

        return (
          <div
            key={order.order_id}
            className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="font-mono text-xs font-bold text-stone-900">
                  {order.order_number}
                </p>
                <p className="mt-0.5 text-xs text-stone-500">
                  {order.restaurant.name || order.restaurant.restaurant_id}
                </p>
              </div>
              <span
                className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ${
                  STATUS_BADGE[order.status] || STATUS_BADGE.PLACED
                }`}
              >
                {order.status.replaceAll("_", " ")}
              </span>
            </div>

            {order.status !== "CANCELLED" && (
              <div className="mt-3 flex items-center gap-1">
                {ORDER_STAGES.map((stage, idx) => (
                  <div
                    key={stage}
                    title={stage.replaceAll("_", " ")}
                    className={`h-1.5 flex-1 rounded-full transition ${
                      idx <= stageIdx ? "bg-brand-500" : "bg-stone-200"
                    }`}
                  />
                ))}
              </div>
            )}

            <ul className="mt-3 space-y-1 text-xs text-stone-700">
              {order.items.map((item, i) => (
                <li key={`${item.dish_id}-${i}`} className="flex justify-between">
                  <span>
                    {item.quantity}× {item.name}
                  </span>
                  <span className="tabular-nums">₹{item.line_total}</span>
                </li>
              ))}
            </ul>

            <div className="mt-2.5 flex items-center justify-between border-t border-stone-100 pt-2 text-xs">
              <span className="inline-flex items-center gap-1 text-stone-500">
                <Clock className="h-3 w-3" />
                ETA {order.eta_minutes}m
              </span>
              <span className="font-bold tabular-nums text-stone-900">
                ₹{order.total_amount}
              </span>
            </div>

            {order.status_history && order.status_history.length > 0 && (
              <div className="mt-2.5 space-y-1 border-t border-stone-100 pt-2">
                {order.status_history.slice(-3).map((ev, i) => (
                  <div key={i} className="flex items-center gap-1.5 text-[10px] text-stone-500">
                    {ev.status === "CANCELLED" ? (
                      <XCircle className="h-3 w-3 text-stone-400" />
                    ) : (
                      <CheckCircle2 className="h-3 w-3 text-emerald-500" />
                    )}
                    <span className="font-medium text-stone-700">{ev.status}</span>
                    <span className="truncate">— {ev.note}</span>
                  </div>
                ))}
              </div>
            )}

            {(canCancel || canAdvance) && (
              <div className="mt-3 flex gap-2">
                {canAdvance && (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => onAdvance(order.order_number)}
                    className="flex-1 rounded-lg bg-stone-900 px-2.5 py-1.5 text-[11px] font-medium text-white hover:bg-stone-800 disabled:opacity-50"
                  >
                    Simulate Next Step
                  </button>
                )}
                {canCancel && (
                  <button
                    type="button"
                    disabled={isBusy}
                    onClick={() => onCancel(order.order_number)}
                    className="rounded-lg border border-stone-200 px-2.5 py-1.5 text-[11px] font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-50"
                  >
                    Cancel
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
