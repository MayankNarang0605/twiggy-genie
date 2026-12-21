import { NextResponse } from "next/server";
import { getBackendBaseUrl, getSessionToken } from "@/lib/server-auth";

export async function POST() {
  const token = await getSessionToken();
  if (!token) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  const res = await fetch(`${getBackendBaseUrl()}/api/orders/preview`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
  });
  return NextResponse.json(await res.json(), { status: res.status });
}
