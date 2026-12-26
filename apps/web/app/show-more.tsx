"use client";

import { useState } from "react";
import { formatNumber } from "../lib/format.ts";
import { strings } from "../lib/strings.ts";

const PAGE_SIZE = 100;

// An import can add thousands of records. Long lists start with the newest ones, so
// the page stays quick; `list` names what is listed, and another list starts over.
export function useShownCount(list: string) {
  const [state, setState] = useState({ list, shown: PAGE_SIZE });
  const shown = state.list === list ? state.shown : PAGE_SIZE;
  return { shown, showMore: () => setState({ list, shown: shown + PAGE_SIZE }) };
}

export function ShowMore({ shown, total, onShowMore }: {
  shown: number;
  total: number;
  onShowMore: () => void;
}) {
  return total > shown ? (
    <button
      className="secondary"
      type="button"
      data-testid="show-more-button"
      onClick={onShowMore}
    >
      {strings.common.showMore(formatNumber(shown), formatNumber(total))}
    </button>
  ) : null;
}
