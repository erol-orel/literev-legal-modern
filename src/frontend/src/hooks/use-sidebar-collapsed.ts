import { useState } from "react";

const STORAGE_KEY = "literev-sidebar-collapsed";

/**
 * Whether the desktop rail was left collapsed. Storage can be missing or
 * throw (private browsing, disabled storage): that reads as "expanded".
 */
function readCollapsed(): boolean {
  try {
    return window.localStorage?.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function storeCollapsed(collapsed: boolean): void {
  try {
    window.localStorage?.setItem(STORAGE_KEY, collapsed ? "1" : "0");
  } catch {
    // Storage unavailable: the rail keeps its state until the next reload.
  }
}

/** The desktop rail's collapsed state, remembered across visits. */
export function useSidebarCollapsed(): [boolean, () => void] {
  const [collapsed, setCollapsed] = useState(readCollapsed);
  const toggle = () => {
    const next = !collapsed;
    setCollapsed(next);
    storeCollapsed(next);
  };
  return [collapsed, toggle];
}
