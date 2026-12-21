import { NextResponse } from "next/server";
import {
  buildAuthCookieOptions,
  getBackendBaseUrl,
  SESSION_COOKIE_NAME,
} from "@/lib/server-auth";

export async function POST(req: Request) {
  try {
    const body = await req.json();
    const res = await fetch(`${getBackendBaseUrl()}/api/auth/register`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) {
      return NextResponse.json(
        { error: data.error || data.detail || "Registration failed" },
        { status: res.status }
      );
    }
    const response = NextResponse.json({ user: data.user }, { status: 201 });
    response.cookies.set(SESSION_COOKIE_NAME, data.token, buildAuthCookieOptions());
    return response;
  } catch {
    return NextResponse.json({ error: "Unable to reach backend server." }, { status: 502 });
  }
}
