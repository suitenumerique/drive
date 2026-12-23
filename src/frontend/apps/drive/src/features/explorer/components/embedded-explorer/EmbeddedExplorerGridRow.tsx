import { memo } from "react";
import { Row, flexRender } from "@tanstack/react-table";
import clsx from "clsx";
import {
  getDropTarget,
  isUnavailableRestriction,
} from "@/features/drivers/utils";
import {
  Item,
  ItemType,
  TRANSIENT_UPLOAD_STATES,
} from "@/features/drivers/types";
import { Droppable } from "@/features/explorer/components/Droppable";
import { useIsItemSelected } from "@/features/explorer/stores/selectionStore";

export type EmbeddedExplorerGridRowProps = {
  row: Row<Item>;
  isOvered: boolean;
  isTabStop: boolean;
  selectable: boolean;
  onClickRow: (
    e: React.MouseEvent<HTMLTableRowElement>,
    row: Row<Item>,
  ) => void;
  onContextMenuRow: (
    e: React.MouseEvent<HTMLTableRowElement>,
    row: Row<Item>,
  ) => void;
  onFocusRow: (rowId: string) => void;
  onOver: (rowId: string, isOver: boolean, draggedItem: Item) => void;
};

const EmbeddedExplorerGridRowComponent = ({
  row,
  isOvered,
  isTabStop,
  selectable,
  onClickRow,
  onContextMenuRow,
  onFocusRow,
  onOver,
}: EmbeddedExplorerGridRowProps) => {
  const item = row.original;
  const dropTarget = getDropTarget(item);
  const isSelected = useIsItemSelected(item.id);
  const isTransient = TRANSIENT_UPLOAD_STATES.includes(item.upload_state);

  return (
    <tr
      className={clsx({
        selectable: !isTransient,
        selected: isSelected,
        over: isOvered,
        duplicating: isTransient,
        "explorer__grid__row--restricted": isUnavailableRestriction(item),
      })}
      data-id={item.id}
      tabIndex={isTabStop ? 0 : -1}
      aria-selected={selectable ? isSelected : undefined}
      onClick={(e) => onClickRow(e, row)}
      onContextMenu={(e) => onContextMenuRow(e, row)}
      onFocus={() => onFocusRow(item.id)}
    >
      {row.getVisibleCells().map((cell, index) => {
        const isFirstCell = index === 0;
        return (
          <td
            key={cell.id}
            className={clsx("", {
              "c__datagrid__row__cell--actions": cell.column.id === "actions",
              "c__datagrid__row__cell--title": isFirstCell,
            })}
          >
            <Droppable
              id={cell.id}
              item={item}
              disabled={
                isSelected ||
                dropTarget?.type !== ItemType.FOLDER ||
                !dropTarget.abilities?.children_create
              }
              onOver={(isOver, draggedItem) =>
                onOver(item.id, isOver, draggedItem)
              }
            >
              {flexRender(cell.column.columnDef.cell, cell.getContext())}
            </Droppable>
          </td>
        );
      })}
    </tr>
  );
};

export const EmbeddedExplorerGridRow = memo(EmbeddedExplorerGridRowComponent);
