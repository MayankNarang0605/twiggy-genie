import { NextResponse } from "next/server";
import { getBackendBaseUrl, getSessionToken } from "@/lib/server-auth";

export async function POST(
  req: Request,
  context: { params: Promise<{ id: string }> }
) {
  const token = await getSessionToken();
  if (!token) return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  const { id } = await context.params;
  const body = await req.json().catch(() => ({ reason: "Cancelled by user." }));
  const res = await fetch(
    `${getBackendBaseUrl()}/api/orders/${encodeURIComponent(id)}/cancel`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
    }
  );
  return NextResponse.json(await res.json(), { status: res.status });
}
