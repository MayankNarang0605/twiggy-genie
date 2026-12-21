"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, CheckCircle2 } from "lucide-react";
import { SUPPORTED_ALLERGENS, SUPPORTED_CITIES, type UserProfile } from "@/lib/types";

export default function ProfilePage() {
  const router = useRouter();
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      const res = await fetch("/api/profile", { cache: "no-store" });
      if (res.status === 401) {
        router.push("/login");
        return;
      }
      if (res.ok) setProfile(await res.json());
    })();
  }, [router]);

  const toggleAllergen = (a: string) => {
    if (!profile) return;
    setProfile({
      ...profile,
      allergens: profile.allergens.includes(a)
        ? profile.allergens.filter((x) => x !== a)
        : [...profile.allergens, a],
    });
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profile) return;
    setSaving(true);
    setSaved(false);
    setError(null);
    try {
      const res = await fetch("/api/profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          full_name: profile.full_name,
          city: profile.city,
          address_text: profile.address_text,
          diet: profile.diet,
          allergens: profile.allergens,
          default_budget: Number(profile.default_budget),
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.error || "Could not update profile.");
        return;
      }
      setProfile(data);
      setSaved(true);
    } finally {
      setSaving(false);
    }
  };

  if (!profile) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas text-sm text-stone-500">
        Loading preferences…
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-canvas px-4 py-10">
      <div className="mx-auto max-w-xl rounded-3xl border border-stone-200 bg-white p-8 shadow-sm">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-stone-500 hover:text-stone-900"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Genie
        </Link>

        <h1 className="mt-4 text-xl font-bold text-stone-900">Preferences & Safety Profile</h1>
        <p className="mt-1 text-xs text-stone-500">
          Changes take effect immediately across both Genie and MCP tool calls.
        </p>

        {error && (
          <div className="mt-4 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}
        {saved && (
          <div className="mt-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
            <CheckCircle2 className="h-4 w-4" />
            Preferences saved.
          </div>
        )}

        <form onSubmit={handleSave} className="mt-5 space-y-4">
          <div>
            <label className="mb-1 block text-xs font-medium text-stone-700">Name</label>
            <input
              type="text"
              value={profile.full_name}
              onChange={(e) => setProfile({ ...profile, full_name: e.target.value })}
              className="w-full rounded-xl border border-stone-200 bg-canvas px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-stone-700">City</label>
              <select
                value={profile.city}
                onChange={(e) => setProfile({ ...profile, city: e.target.value })}
                className="w-full rounded-xl border border-stone-200 bg-canvas px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
              >
                {SUPPORTED_CITIES.map((c) => (
                  <option key={c} value={c}>{c}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-stone-700">
                Default Budget (₹)
              </label>
              <input
                type="number"
                min={0}
                max={50000}
                value={profile.default_budget}
                onChange={(e) =>
                  setProfile({ ...profile, default_budget: Number(e.target.value) })
                }
                className="w-full rounded-xl border border-stone-200 bg-canvas px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-stone-700">
              Delivery Address
            </label>
            <input
              type="text"
              value={profile.address_text}
              onChange={(e) => setProfile({ ...profile, address_text: e.target.value })}
              className="w-full rounded-xl border border-stone-200 bg-canvas px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-stone-700">Diet</label>
            <select
              value={profile.diet}
              onChange={(e) =>
                setProfile({ ...profile, diet: e.target.value as UserProfile["diet"] })
              }
              className="w-full rounded-xl border border-stone-200 bg-canvas px-3 py-2 text-sm focus:border-brand-500 focus:outline-none"
            >
              <option value="veg">Vegetarian</option>
              <option value="jain">Jain</option>
              <option value="eggetarian">Eggetarian</option>
              <option value="nonveg">Non-Vegetarian</option>
            </select>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-stone-700">
              Allergens
            </label>
            <div className="flex flex-wrap gap-1.5">
              {SUPPORTED_ALLERGENS.map((a) => {
                const active = profile.allergens.includes(a);
                return (
                  <button
                    key={a}
                    type="button"
                    onClick={() => toggleAllergen(a)}
                    className={`rounded-full px-3 py-1 text-xs font-medium ring-1 transition ${
                      active
                        ? "bg-amber-100 text-amber-900 ring-amber-400"
                        : "bg-stone-50 text-stone-600 ring-stone-200 hover:bg-stone-100"
                    }`}
                  >
                    {a.replace("_", " ")}
                  </button>
                );
              })}
            </div>
          </div>

          <button
            type="submit"
            disabled={saving}
            className="w-full rounded-xl bg-brand-500 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-600 disabled:opacity-50"
          >
            {saving ? "Saving…" : "Save preferences"}
          </button>
        </form>
      </div>
    </div>
  );
}
