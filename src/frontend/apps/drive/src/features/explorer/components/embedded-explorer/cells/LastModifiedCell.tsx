import { CellContext } from "@tanstack/react-table";
import { Item } from "@/features/drivers/types";
import { Tooltip } from "@gouvfr-lasuite/ui-components";
import { timeAgo } from "@/features/explorer/utils/utils";
import { Draggable } from "@/features/explorer/components/Draggable";
import { useDisableDragGridItem } from "@/features/explorer/components/embedded-explorer/hooks";

export const LastModifiedCell = (params: CellContext<Item, unknown>) => {
  const item = params.row.original;
  const disableDrag = useDisableDragGridItem(item);

  const updatedAt = new Date(item.updated_at);

  return (
    // Keyboard focus lands on the drag wrapper, so the tooltip must wrap it
    // to open on focus and describe it.
    <Tooltip content={updatedAt.toLocaleString()}>
      <Draggable id={params.cell.id} item={item} disabled={disableDrag}>
        <div className="explorer__grid__item__cell-value">
          <span>{timeAgo(updatedAt)}</span>
        </div>
      </Draggable>
    </Tooltip>
  );
};
