import { redirect } from "next/navigation";
import { GenieWorkspace } from "@/components/GenieWorkspace";
import { getBackendBaseUrl, getSessionToken } from "@/lib/server-auth";
import type { UserProfile } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const token = await getSessionToken();
  if (!token) redirect("/login");

  let user: UserProfile | null = null;
  try {
    const res = await fetch(`${getBackendBaseUrl()}/api/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    if (res.ok) {
      user = await res.json();
    }
  } catch {
    user = null;
  }

  if (!user) redirect("/login");

  return <GenieWorkspace initialUser={user} />;
}
