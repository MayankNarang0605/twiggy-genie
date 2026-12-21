"use client";

import { useState } from "react";
import { CheckCircle2, ChevronDown, ChevronRight, Loader2, ShieldAlert, Wrench } from "lucide-react";
import type { ToolCallTrace } from "@/lib/types";

interface Props {
  traces: ToolCallTrace[];
}

export function ToolTracePanel({ traces }: Props) {
  const [open, setOpen] = useState(false);

  if (!traces || traces.length === 0) return null;

  const hasError = traces.some((t) => t.ok === false || t.status === "error");
  const isRunning = traces.some((t) => t.status === "running");

  return (
    <div className="mb-2 rounded-xl border border-stone-200/80 bg-white/80 text-xs">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-stone-600 hover:text-stone-900"
      >
        <span className="flex items-center gap-1.5 font-medium">
          {isRunning ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-500" />
          ) : hasError ? (
            <ShieldAlert className="h-3.5 w-3.5 text-amber-600" />
          ) : (
            <Wrench className="h-3.5 w-3.5 text-emerald-600" />
          )}
          <span>
            {traces.length} MCP tool {traces.length === 1 ? "call" : "calls"}
          </span>
        </span>
        {open ? (
          <ChevronDown className="h-3.5 w-3.5 text-stone-400" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5 text-stone-400" />
        )}
      </button>

      {open && (
        <div className="divide-y divide-stone-100 border-t border-stone-100 px-3 py-1.5">
          {traces.map((t, idx) => (
            <div key={`${t.tool}-${idx}`} className="py-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 font-mono text-[11px] font-semibold text-stone-800">
                  {t.status === "running" ? (
                    <Loader2 className="h-3 w-3 animate-spin text-brand-500" />
                  ) : t.ok ? (
                    <CheckCircle2 className="h-3 w-3 text-emerald-600" />
                  ) : (
                    <ShieldAlert className="h-3 w-3 text-amber-600" />
                  )}
                  {t.tool}
                </span>
                {typeof t.duration_ms === "number" && (
                  <span className="text-[10px] text-stone-400">{t.duration_ms} ms</span>
                )}
              </div>
              {t.summary && (
                <p className="mt-0.5 pl-4 text-[11px] text-stone-500">{t.summary}</p>
              )}
              {t.code && !t.ok && (
                <span className="ml-4 mt-1 inline-block rounded bg-amber-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-amber-800">
                  {t.code}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
