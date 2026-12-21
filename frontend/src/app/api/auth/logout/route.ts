import { NextResponse } from "next/server";
import { getBackendBaseUrl, getSessionToken, SESSION_COOKIE_NAME } from "@/lib/server-auth";

export async function POST() {
  const token = await getSessionToken();
  if (token) {
    try {
      await fetch(`${getBackendBaseUrl()}/api/auth/logout`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
    } catch {
      // Clear local cookie even if backend is temporarily unreachable
    }
  }
  const response = NextResponse.json({ status: "logged_out" });
  response.cookies.delete(SESSION_COOKIE_NAME);
  return response;
}
