import { RefObject, useEffect, useRef } from "react";

// Module level: the grid remounts between the root views and items/[id].
let openedFolderId: string | null = null;

export const requestFocusAfterOpen = (folderId: string) => {
  openedFolderId = folderId;
};

/**
 * Once the folder opened with Enter is shown, focus its first row or its
 * empty state (`data-empty-focus`) so focus does not fall back to the page.
 */
export const useFocusAfterOpen = (
  folderId: string | null | undefined,
  items: { id: string }[] | undefined,
  containerRef: RefObject<HTMLElement | null>,
) => {
  useEffect(() => {
    // Placeholder data still lists the parent folder, the opened one included.
    if (
      !folderId ||
      folderId !== openedFolderId ||
      !items ||
      items.some((item) => item.id === folderId)
    ) {
      return;
    }
    const container = containerRef.current;
    // A background explorer can show the same folder as a modal (move dialog).
    // Only the explorer inside the open modal may consume the request.
    const modal = document.querySelector<HTMLElement>(
      '[role="dialog"][aria-modal="true"]',
    );
    if (!container || (modal && !modal.contains(container))) {
      return;
    }
    const target = container.querySelector<HTMLElement>(
      "tbody tr, [data-empty-focus]",
    );
    if (target) {
      openedFolderId = null;
      target.focus();
    }
  }, [folderId, items]);
};

/**
 * When the focused row or selection bar control is removed (deleted row,
 * cleared selection), send focus back to the grid's tab stop.
 */
export const useRestoreLostFocus = (
  tableRef: RefObject<HTMLTableElement | null>,
  deps: unknown[],
) => {
  const lastFocused = useRef<Element | null>(null);

  useEffect(() => {
    const onFocusIn = (event: FocusEvent) => {
      const target = event.target as Element;
      if (
        tableRef.current?.contains(target) ||
        target.closest?.(".explorer__selection-bar")
      ) {
        lastFocused.current = target;
      }
    };
    document.addEventListener("focusin", onFocusIn);
    return () => document.removeEventListener("focusin", onFocusIn);
  }, []);

  useEffect(() => {
    const last = lastFocused.current;
    if (
      !last ||
      last.isConnected ||
      document.activeElement !== document.body ||
      document.querySelector("[role='dialog'], [role='menu']")
    ) {
      return;
    }
    lastFocused.current = null;
    tableRef.current
      ?.querySelector<HTMLElement>('tbody tr[tabindex="0"]')
      ?.focus();
  }, deps);
};
