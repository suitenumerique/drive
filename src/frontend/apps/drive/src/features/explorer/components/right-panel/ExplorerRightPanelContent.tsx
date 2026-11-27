import { Item, ItemUploadState } from "@/features/drivers/types";
import { ItemIcon } from "../icons/ItemIcon";
import { ItemThumbnail } from "../icons/ItemThumbnail";
import { Button, IconSize } from "@gouvfr-lasuite/ui-components";
import { Shared, XMark } from "@gouvfr-lasuite/ui-components/icons";
import { useGlobalExplorer } from "../GlobalExplorerContext";
import { useItemActionMenuItems } from "../../hooks/useItemActionMenuItems";
import { useAppRestrictionUpdated } from "../app-view/useAppRestrictionUpdated";
import { useSelectionStore } from "../../stores/selectionStore";
import { useSelectedItems } from "../../stores/selectionStore";
import { InfoRow } from "@/features/ui/components/info/InfoRow";
import { useTranslation } from "react-i18next";

import multipleSelection from "@/assets/mutliple-selection.png";
import emptySelection from "@/assets/empty-selection.png";
import { ItemInfo } from "@/features/items/components/ItemInfo";

type ExplorerRightPanelContentProps = {
  item?: Item;
};

export const ExplorerRightPanelContent = ({
  item,
}: ExplorerRightPanelContentProps) => {
  const selectionStore = useSelectionStore();
  const updateAppAfterRestriction = useAppRestrictionUpdated();
  const { openShareModal, modals } = useItemActionMenuItems({
    onRestrictionUpdated: async () => {
      selectionStore.clear();
      await updateAppAfterRestriction();
    },
  });

  return (
    <>
      <RightPanelSelectionContent item={item} onShare={openShareModal} />
      {modals}
    </>
  );
};

const RightPanelCloseButton = () => {
  const { setRightPanelOpen } = useGlobalExplorer();
  const { t } = useTranslation();

  return (
    <Button
      size="nano"
      variant="tertiary"
      icon={<XMark size={24} aria-hidden="true" />}
      aria-label={t("explorer.rightPanel.close")}
      onClick={() => setRightPanelOpen(false)}
    />
  );
};

const RightPanelSelectionContent = ({
  item,
  onShare,
}: ExplorerRightPanelContentProps & {
  onShare: (item: Item) => void;
}) => {
  const selectedItems = useSelectedItems();
  const { t } = useTranslation();

  const firstSelectedItem = item ?? selectedItems[0];

  const showWarning =
    firstSelectedItem?.upload_state === ItemUploadState.SUSPICIOUS ||
    firstSelectedItem?.upload_state ===
      ItemUploadState.FILE_TOO_LARGE_TO_ANALYZE;

  if (!firstSelectedItem) {
    return (
      <div className="explorer__right-panel__empty-selection">
        <div className="explorer__right-panel__multiple-selection__close">
          <RightPanelCloseButton />
        </div>
        <img
          src={emptySelection.src}
          alt={t("explorer.rightPanel.empty.alt")}
        />
        <div className="explorer__right-panel__empty-selection__text">
          {t("explorer.rightPanel.empty.text")}
        </div>
      </div>
    );
  }

  if (selectedItems.length > 1) {
    return (
      <div className="explorer__right-panel__multiple-selection">
        <div className="explorer__right-panel__multiple-selection__close">
          <RightPanelCloseButton />
        </div>
        <img src={multipleSelection.src} alt={selectedItems[0].title} />
        <div className="explorer__right-panel__multiple-selection__text">
          {t("explorer.rightPanel.multipleSelection.text")}
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="explorer__right-panel" data-testid="right-panel">
        <div className="explorer__right-panel__section p">
          <div className="explorer__right-panel__item-title">
            <div className="explorer__right-panel__item-title__close">
              <RightPanelCloseButton />
            </div>
            <div className="explorer__right-panel__item-title__icon">
              <ItemIcon
                item={firstSelectedItem}
                size={IconSize.MEDIUM}
                type="mini"
              />
            </div>
            <div className="explorer__right-panel__item-title__text">
              {firstSelectedItem.title}
            </div>
          </div>
          <ItemThumbnail
            key={firstSelectedItem.id}
            item={firstSelectedItem}
            className="explorer__right-panel__item-type"
            iconSize={64}
          />
          {showWarning && (
            <div className="explorer__right-panel__suspicious-warning">
              <div className="explorer__right-panel__suspicious-warning__text">
                {t(
                  `explorer.rightPanel.${firstSelectedItem.upload_state}.text`,
                )}
              </div>
            </div>
          )}
          {
            <InfoRow
              label={t("explorer.rightPanel.sharing")}
              rightContent={
                firstSelectedItem?.nb_accesses &&
                firstSelectedItem?.nb_accesses > 1 ? (
                  <Button
                    variant="secondary"
                    icon={<Shared aria-hidden="true" />}
                    aria-label={t("explorer.rightPanel.share_count", {
                      count: firstSelectedItem.nb_accesses,
                    })}
                    onClick={() => onShare(firstSelectedItem)}
                  >
                    {firstSelectedItem?.nb_accesses}
                  </Button>
                ) : (
                  <Button
                    variant="tertiary"
                    onClick={() => onShare(firstSelectedItem)}
                  >
                    {t("explorer.rightPanel.share")}
                  </Button>
                )
              }
            />
          }
        </div>

        <ItemInfo item={firstSelectedItem} />
      </div>
    </>
  );
};
