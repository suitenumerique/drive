import { CellContext } from "@tanstack/react-table";
import { Item, TRANSIENT_UPLOAD_STATES } from "@/features/drivers/types";
import { memo, useState } from "react";
import { Button } from "@gouvfr-lasuite/ui-components";
import { More } from "@gouvfr-lasuite/ui-components/icons";
import { Draggable } from "@/features/explorer/components/Draggable";
import { useDisableDragGridItem } from "./hooks";
import { ItemActionDropdown } from "../item-actions/ItemActionDropdown";
import { useTranslation } from "react-i18next";
import { useEmbeddedExplorerGirdContext } from "./EmbeddedExplorerGrid";

export type EmbeddedExplorerGridActionsCellProps = CellContext<Item, unknown>;

const EmbeddedExplorerGridActionsCellComponent = (
  params: EmbeddedExplorerGridActionsCellProps,
) => {
  const item = params.row.original;
  const { t } = useTranslation();
  const disableDrag = useDisableDragGridItem(item);
  const [isOpen, setIsOpen] = useState(false);

  const { getItemActionMenuItems, isActionModalOpen, tabStopRowId } =
    useEmbeddedExplorerGirdContext();

  if (TRANSIENT_UPLOAD_STATES.includes(item.upload_state)) {
    return null;
  }

  return (
    <div
      onClick={(e) => {
        e.stopPropagation();
      }}
    >
      <Draggable
        id={params.cell.id}
        item={item}
        className="explorer__grid__item__actions"
        disabled={disableDrag || isActionModalOpen}
      >
        <ItemActionDropdown
          menuItems={getItemActionMenuItems(item)}
          isOpen={isOpen}
          setIsOpen={setIsOpen}
          trigger={
            <Button
              variant="tertiary"
              onClick={() => setIsOpen(!isOpen)}
              aria-label={t("explorer.grid.actions.button_aria_label", {
                name: item.title,
              })}
              icon={<More size={16} aria-hidden="true" />}
              size="nano"
              tabIndex={tabStopRowId === item.id ? 0 : -1}
            />
          }
        />
      </Draggable>
    </div>
  );
};

export const EmbeddedExplorerGridActionsCell = memo(
  EmbeddedExplorerGridActionsCellComponent,
);
