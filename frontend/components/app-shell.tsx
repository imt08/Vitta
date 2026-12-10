"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";

import { ChatShell } from "@/components/chat-shell";

// Navigation for the whole app: a sidebar on a computer, a tab bar on a phone, and Vitta one
// tap away from every page. On a wide screen a question opens the chat in a drawer beside the
// page; on a phone it goes to the chat page, which has the whole screen to itself.

const WIDE = "(min-width: 900px)";

type NavItem = { href: string; label: string; icon: ReactNode };

const NAV: NavItem[] = [
  {
    href: "/",
    label: "Home",
    icon: <path d="M4 11.5 12 5l8 6.5V19a1 1 0 0 1-1 1h-4.5v-5h-5v5H5a1 1 0 0 1-1-1z" />,
  },
  {
    href: "/analysis",
    label: "Analysis",
    icon: <path d="M5 19V11M10 19V6M15 19v-5M20 19V9" />,
  },
  {
    href: "/wealth",
    label: "Wealth",
    icon: <path d="M12 4 4 8l8 4 8-4zM4 12l8 4 8-4M4 16l8 4 8-4" />,
  },
  {
    href: "/transactions",
    label: "Transactions",
    icon: <path d="M5 7h14M5 12h14M5 17h9" />,
  },
  {
    href: "/plan",
    label: "Plan",
    icon: (
      <>
        <circle cx="12" cy="12" r="7.5" />
        <circle cx="12" cy="12" r="3" />
      </>
    ),
  },
  {
    href: "/chat",
    label: "Chat",
    icon: <path d="M5 6.5A1.5 1.5 0 0 1 6.5 5h11A1.5 1.5 0 0 1 19 6.5v8a1.5 1.5 0 0 1-1.5 1.5H10l-4 3.5V16h0a1 1 0 0 1-1-1z" />,
  },
];

function Icon({ children }: { children: ReactNode }) {
  return (
    <svg
      className="nav-icon"
      viewBox="0 0 24 24"
      width="22"
      height="22"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

type AskContext = { ask: (question?: string) => void };

const AskCtx = createContext<AskContext>({ ask: () => undefined });

// `ask("How is my week going?")` from any widget; `ask()` just opens the conversation.
export function useAsk(): AskContext["ask"] {
  return useContext(AskCtx).ask;
}

type Drawer = { id: number; question: string | null } | null;

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [drawer, setDrawer] = useState<Drawer>(null);

  const ask = useCallback(
    (question?: string) => {
      const text = question?.trim() || null;
      if (window.matchMedia(WIDE).matches && pathname !== "/chat") {
        // A new id remounts the chat, so each question is sent once, on arrival.
        setDrawer({ id: Date.now(), question: text });
      } else {
        router.push(text ? `/chat?ask=${encodeURIComponent(text)}` : "/chat");
      }
    },
    [pathname, router],
  );

  useEffect(() => {
    if (!drawer) return;
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && setDrawer(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawer]);

  const isActive = (href: string) => (href === "/" ? pathname === "/" : pathname.startsWith(href));

  return (
    <AskCtx.Provider value={{ ask }}>
      <div className={`frame ${drawer ? "with-drawer" : ""}`}>
        <aside className="sidebar" aria-label="Main">
          <Link href="/" className="app-brand">
            <span className="brand-mark small" aria-hidden="true">V</span>
            <span>Vitta</span>
          </Link>
          <nav className="side-nav">
            {NAV.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className={isActive(item.href) ? "active" : ""}
                aria-current={isActive(item.href) ? "page" : undefined}
              >
                <Icon>{item.icon}</Icon>
                {item.label}
              </Link>
            ))}
          </nav>
          {pathname !== "/chat" ? (
            <button type="button" className="ask-button" onClick={() => ask()}>
              Ask Vitta
            </button>
          ) : null}
          <p className="side-note">
            <span className="status-dot" /> Demo finances
          </p>
        </aside>

        <div className="frame-main">{children}</div>

        {drawer ? (
          <aside className="chat-drawer" aria-label="Ask Vitta">
            <ChatShell
              key={drawer.id}
              embedded
              initialAsk={drawer.question}
              onClose={() => setDrawer(null)}
            />
          </aside>
        ) : null}

        <nav className="tab-bar" aria-label="Main">
          {NAV.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={isActive(item.href) ? "active" : ""}
              aria-current={isActive(item.href) ? "page" : undefined}
            >
              <Icon>{item.icon}</Icon>
              <span>{item.label}</span>
            </Link>
          ))}
        </nav>
      </div>
    </AskCtx.Provider>
  );
}
