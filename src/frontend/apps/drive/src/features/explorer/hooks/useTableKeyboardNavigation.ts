import { Item } from "@/features/drivers/types";
import { Row, Table } from "@tanstack/react-table";
import { KeyboardEvent } from "react";

/**
 * Grid keyboard: arrows, Home and End move between rows and select (Shift
 * extends, Ctrl/Cmd only moves), Space selects, Enter opens. Only keys
 * pressed on a row of this table count: the controls inside a row, and the
 * portaled menus and modals React bubbles here, keep their keys.
 */
export const useTableKeyboardNavigation = ({
  table,
  tableRef,
  focusOnlyArrows = false,
  onOpenRow,
  onSelectRow,
}: {
  table: Table<Item>;
  tableRef: React.RefObject<HTMLTableElement | null>;
  // Arrows, Home and End move focus without selecting (SDK picker).
  focusOnlyArrows?: boolean;
  onOpenRow: (row: Row<Item>) => void;
  onSelectRow: (event: KeyboardEvent<HTMLTableElement>, row: Row<Item>) => void;
}) => {
  const onKeyDown = (event: KeyboardEvent<HTMLTableElement>) => {
    const target = event.target as HTMLTableRowElement;
    const body = tableRef.current?.tBodies[0];
    if (!body || target.parentElement !== body) {
      return;
    }
    const rows = table.getRowModel().rows;
    const index = target.sectionRowIndex;

    const nextIndex = {
      ArrowDown: index + 1,
      ArrowUp: index - 1,
      Home: 0,
      End: rows.length - 1,
    }[event.key];

    if (nextIndex !== undefined) {
      event.preventDefault();
      const next = rows[nextIndex];
      if (!next) {
        return;
      }
      body.rows.item(nextIndex)?.focus();
      if (!focusOnlyArrows && !event.ctrlKey && !event.metaKey) {
        onSelectRow(event, next);
      }
      return;
    }

    const row = rows[index];
    if (!row) {
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      onOpenRow(row);
    } else if (event.key === " ") {
      event.preventDefault();
      onSelectRow(event, row);
    }
  };

  return { onKeyDown };
};
