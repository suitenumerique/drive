import { Button, useModal } from "@gouvfr-lasuite/ui-components";
import { ArrowRight, Trash, XMark } from "@gouvfr-lasuite/ui-components/icons";
import { useTranslation } from "react-i18next";
import { useRef, useEffect } from "react";
import { useGlobalExplorer } from "@/features/explorer/components/GlobalExplorerContext";
import {
  useSelectedItems,
  useSetSelectedItems,
} from "@/features/explorer/stores/selectionStore";
import { useAppExplorer } from "@/features/explorer/components/app-view/AppExplorer";
import { addToast } from "@/features/ui/components/toaster/Toaster";
import { ToasterItem } from "@/features/ui/components/toaster/Toaster";
import { useDeleteItem } from "@/features/explorer/hooks/useDeleteItem";
import { ExplorerMoveFolder } from "@/features/explorer/components/modals/move/ExplorerMoveFolderModal";
import { baseApiUrl } from "@/features/api/utils";
import { getCSRFToken } from "@/features/api/fetchApi";

export const ExplorerSelectionBar = () => {
  const { t } = useTranslation();
  const { setRightPanelForcedItem } = useGlobalExplorer();
  const selectedItems = useSelectedItems();
  const setSelectedItems = useSetSelectedItems();
  const { selectionBarActions } = useAppExplorer();

  const handleClearSelection = () => {
    setSelectedItems([]);
    setRightPanelForcedItem(undefined);
  };

  return (
    <div className="explorer__selection-bar">
      <div className="explorer__selection-bar__left">
        <div className="explorer__selection-bar__caption">
          {t("explorer.selectionBar.caption", {
            count: selectedItems.length,
          })}
        </div>
        <div className="explorer__selection-bar__actions">
          {selectionBarActions ? (
            selectionBarActions
          ) : (
            <ExplorerSelectionBarActions />
          )}
        </div>
      </div>
      <div className="explorer__selection-bar__actions">
        <Button
          onClick={handleClearSelection}
          icon={<XMark size={16} aria-hidden="true" />}
          variant="tertiary"
          size="small"
          aria-label={t("explorer.selectionBar.reset_selection")}
        />
      </div>
    </div>
  );
};

export const ExplorerSelectionBarActions = () => {
  const { t } = useTranslation();
  const { item } = useGlobalExplorer();
  const selectedItems = useSelectedItems();
  const setSelectedItems = useSetSelectedItems();
  const moveModal = useModal();
  const apiUrl = baseApiUrl();
  const bulkDlFormRef = useRef<HTMLFormElement>(null);

  const { deleteItems, modals: deleteModals, isPending } = useDeleteItem();

  const handleDelete = async () => {
    let canDelete = true;
    for (const item of selectedItems) {
      if (!item.abilities?.destroy) {
        canDelete = false;
      }
    }
    if (canDelete) {
      const deletedIds = selectedItems.map(
        (item) => item.originalId ?? item.id,
      );
      if (await deleteItems(deletedIds)) setSelectedItems([]);
    } else {
      addToast(
        <ToasterItem type="error">
          <Trash aria-hidden="true" />
          <span>{t("explorer.actions.delete.low_rights_toast")}</span>
        </ToasterItem>,
      );
    }
  };

  const handleBulkDownload = () => {
    // The browser must send the request itself to download the zip as it streams,
    // which a fetch cannot do; a form, since the route expects a POST.
    bulkDlFormRef.current?.submit();
  };

  const renderBulkDownloadHiddenInputs = () => (
    <>
      <input value={getCSRFToken()} name="csrfmiddlewaretoken" type="hidden" />
      {selectedItems.map((item) => (
        <input name="ids" key={item.id} value={item.id} type="hidden" />
      ))}
    </>
  );

  // Add event listener when component mounts and remove when unmounts
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (document.querySelector('[role="dialog"]')) return;
      if ((event.metaKey || event.ctrlKey) && event.key === "Backspace") {
        event.preventDefault();
        handleDelete();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [selectedItems]);

  return (
    <>
      {selectedItems.length > 1 && (
        <>
          <Button
            onClick={handleBulkDownload}
            icon={<span className="material-icons">download</span>}
            variant="tertiary"
            size="small"
            aria-label={t("explorer.selectionBar.download")}
          />
          <form
            method="POST"
            action={`${apiUrl}items/downloads/`}
            ref={bulkDlFormRef}
            hidden
          >
            {renderBulkDownloadHiddenInputs()}
          </form>
        </>
      )}
      <Button
        onClick={handleDelete}
        disabled={isPending}
        icon={<Trash size={16} aria-hidden="true" />}
        variant="tertiary"
        size="small"
        aria-label={t("explorer.selectionBar.delete")}
      />
      <Button
        onClick={moveModal.open}
        icon={<ArrowRight size={16} aria-hidden="true" />}
        variant="tertiary"
        size="small"
        aria-label={t("explorer.selectionBar.move")}
      />

      {deleteModals}
      {moveModal.isOpen && (
        <ExplorerMoveFolder
          {...moveModal}
          itemsToMove={selectedItems}
          initialFolderId={item?.id}
        />
      )}
    </>
  );
};
