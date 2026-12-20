import { memo, useRef } from "react";
import { useTranslation } from "react-i18next";
import { flexRender, Row } from "@tanstack/react-table";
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
import { Draggable } from "@/features/explorer/components/Draggable";
import { Droppable } from "@/features/explorer/components/Droppable";
import { ItemThumbnail } from "@/features/explorer/components/icons/ItemThumbnail";
import { useIsItemSelected } from "@/features/explorer/stores/selectionStore";
import { timeAgo } from "@/features/explorer/utils/utils";
import { EmbeddedExplorerGridRowProps } from "./EmbeddedExplorerGridRow";
import { useDisableDragGridItem } from "./hooks";

/**
 * Grid view counterpart of EmbeddedExplorerGridRow: it shares the same
 * handlers and renders the name and actions cells of the row in its header.
 */
const EmbeddedExplorerGridCardComponent = ({
  row,
  isOvered,
  onClickRow,
  onContextMenuRow,
  onOver,
  onOpenRow,
}: EmbeddedExplorerGridRowProps & { onOpenRow: (row: Row<Item>) => void }) => {
  const { t } = useTranslation();
  const openButtonRef = useRef<HTMLButtonElement>(null);
  const item = row.original;
  const dropTarget = getDropTarget(item);
  const isSelected = useIsItemSelected(item.id);
  const disableDrag = useDisableDragGridItem(item);
  const isTransient = TRANSIENT_UPLOAD_STATES.includes(item.upload_state);

  const renderCell = (columnId: string) => {
    const cell = row
      .getVisibleCells()
      .find((visibleCell) => visibleCell.column.id === columnId);
    return cell && flexRender(cell.column.columnDef.cell, cell.getContext());
  };

  return (
    <Droppable
      id={`${row.id}_card`}
      item={item}
      as="li"
      disabled={
        isSelected ||
        dropTarget?.type !== ItemType.FOLDER ||
        !dropTarget.abilities?.children_create
      }
      onOver={(isOver, draggedItem) => onOver(item.id, isOver, draggedItem)}
    >
      <div
        className={clsx("explorer__grid__card", {
          selectable: !isTransient,
          selected: isSelected,
          over: isOvered,
          duplicating: isTransient,
          "explorer__grid__card--restricted": isUnavailableRestriction(item),
        })}
        data-id={item.id}
        onClick={(e) => onClickRow(e, row)}
        onContextMenu={(e) => onContextMenuRow(e, row)}
        onKeyDown={(e) => {
          if (e.target !== openButtonRef.current || isTransient) {
            return;
          }
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onOpenRow(row);
          }
        }}
      >
        <button
          ref={openButtonRef}
          type="button"
          className="explorer__grid__card__open explorer__grid__sr-only"
          data-focus-target
          aria-label={t("explorer.grid.open_aria_label", { name: item.title })}
          aria-disabled={isTransient}
          // Screen readers activate the button with a click, not a key press.
          onClick={(e) => {
            e.stopPropagation();
            if (!isTransient) {
              onOpenRow(row);
            }
          }}
        />
        <div className="explorer__grid__card__header">
          {renderCell("title")}
          {renderCell("actions")}
        </div>
        <Draggable
          id={`${row.id}_card`}
          item={item}
          disabled={isTransient || disableDrag}
        >
          <ItemThumbnail
            item={item}
            className="explorer__grid__card__preview"
          />
          <div className="explorer__grid__card__footer">
            {timeAgo(new Date(item.updated_at))}
          </div>
        </Draggable>
      </div>
    </Droppable>
  );
};

export const EmbeddedExplorerGridCard = memo(EmbeddedExplorerGridCardComponent);
