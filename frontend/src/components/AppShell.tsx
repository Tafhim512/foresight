"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useApp } from "@/lib/store";
import { api } from "@/lib/api";

const LINKS = [
  { href: "/decide", label: "Decide" },
  { href: "/signals", label: "Signals" },
  { href: "/decisions", label: "My Decisions" },
  { href: "/data", label: "My Data" },
  { href: "/agents", label: "Agents" },
  { href: "/dashboard", label: "Overview" },
  { href: "/simulation", label: "Simulation" },
];

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { businesses, currentBusinessId, setCurrentBusiness, refresh, loading } = useApp();

  return (
    <div className="flex min-h-screen">
      <aside className="w-60 shrink-0 border-r p-4" style={{ borderColor: "var(--border)", background: "#0a1020" }}>
        <div className="mb-6 px-1">
          <div className="text-lg font-bold tracking-tight">Foresight</div>
          <div className="text-[11px] muted">Test decisions before reality</div>
        </div>

        <nav className="space-y-1">
          {LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className={`nav-link ${pathname === l.href ? "active" : ""}`}
            >
              {l.label}
            </Link>
          ))}
        </nav>

        <div className="mt-8">
          <div className="label">Business</div>
          {loading && <div className="text-xs muted">loading…</div>}
          <select
            className="input"
            value={currentBusinessId || ""}
            onChange={(e) => setCurrentBusiness(e.target.value || null)}
          >
            <option value="">— select —</option>
            {businesses.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
                {b.is_demo ? " (demo)" : ""}
              </option>
            ))}
          </select>
          <button className="btn mt-2 w-full" onClick={() => refresh()}>
            Refresh
          </button>
          <button
            className="btn w-full"
            style={{ marginTop: 8 }}
            onClick={async () => {
              await api.resetDemo();
              await refresh();
            }}
            title="Reload the fictional Nova Distribution demo data"
          >
            Reset demo data
          </button>
        </div>

        <div className="mt-8 rounded-lg p-3 text-[11px] muted" style={{ background: "#0d1726" }}>
          The simulation engine is the only source of truth for every number shown here. AI only
          interprets requests and explains results.
        </div>
      </aside>

      <main className="flex-1 overflow-x-hidden">{children}</main>
    </div>
  );
}
