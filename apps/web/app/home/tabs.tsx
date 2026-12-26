"use client";

import { useSearchParams } from "next/navigation";
import type { KeyboardEvent, ReactNode } from "react";
import { strings } from "../../lib/strings.ts";

const homeTabs = ["today", "records", "actions", "data"] as const;
export type HomeTab = (typeof homeTabs)[number];

// The open tab lives in the address, so reload, Back and a shared link all open it.
export function useHomeTab() {
  const requested = useSearchParams().get("tab");
  const tab = homeTabs.find((name) => name === requested) ?? "today";
  return {
    tab,
    openTab(next: HomeTab) {
      if (next !== tab) {
        window.history.pushState(null, "", `/?tab=${next}`);
      }
    },
  };
}

export function HomeTabs({ tab, openTab }: { tab: HomeTab; openTab: (next: HomeTab) => void }) {
  // Arrow keys move between the tabs; Enter or Space opens the focused one.
  function moveFocus(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const last = homeTabs.length - 1;
    const next = {
      ArrowLeft: index === 0 ? last : index - 1,
      ArrowRight: index === last ? 0 : index + 1,
      Home: 0,
      End: last,
    }[event.key];
    if (next !== undefined) {
      event.preventDefault();
      document.getElementById(`tab-${homeTabs[next]}`)?.focus();
    }
  }

  return (
    <div className="tabs" role="tablist" aria-label={strings.tabs.label}>
      {homeTabs.map((name, index) => (
        <button
          className="tab"
          key={name}
          id={`tab-${name}`}
          type="button"
          role="tab"
          aria-selected={name === tab}
          aria-controls={`panel-${name}`}
          tabIndex={name === tab ? 0 : -1}
          data-testid={`tab-${name}`}
          onClick={() => openTab(name)}
          onKeyDown={(event) => moveFocus(event, index)}
        >
          {strings.tabs[name]}
        </button>
      ))}
    </div>
  );
}

// Closed tabs stay in the page, hidden, so text typed in a form is still there later.
export function TabPanel({
  name,
  tab,
  children,
}: {
  name: HomeTab;
  tab: HomeTab;
  children: ReactNode;
}) {
  return (
    <section
      className="grid tab-panel"
      id={`panel-${name}`}
      role="tabpanel"
      aria-labelledby={`tab-${name}`}
      hidden={name !== tab}
      data-testid={`panel-${name}`}
    >
      {children}
    </section>
  );
}
