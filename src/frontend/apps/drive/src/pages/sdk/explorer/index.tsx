import { Item, ItemType } from "@/features/drivers/types";
import {
  EmbeddedExplorer,
  useEmbeddedExplorer,
} from "@/features/explorer/components/embedded-explorer/EmbeddedExplorer";
import {
  getSdkPickerLayout,
  useSdkContext,
} from "@/features/layouts/components/sdk/SdkLayout";
import { PickerFooter } from "@/features/sdk/SdkPickerFooter";
import { useSyncExternalStore } from "react";

// Any file the user can read can be picked: the share modal tells the user
// when they can't change the sharing of a picked file.
const canPickItem = (item: Item) => item.type === ItemType.FILE;

export default function SdkExplorerPage() {
  const { token, recipients, skipShareModal } = useSdkContext();

  const itemsExplorer = useEmbeddedExplorer({
    isCompact: true,
    gridProps: {
      enableMetaKeySelection: true,
      disableItemDragAndDrop: true,
      gridActionsCell: () => <div />,
      displayMode: "sdk",
      canSelect: canPickItem,
    },
  });

  const selectedItems = useSyncExternalStore(
    itemsExplorer.selectionStore.subscribe,
    itemsExplorer.selectionStore.getSelectedItems,
    itemsExplorer.selectionStore.getSelectedItems,
  );

  return (
    <div className="sdk__explorer__page">
      <div className="sdk__explorer">
        <EmbeddedExplorer {...itemsExplorer} />
      </div>
      <PickerFooter
        token={token}
        selectedItems={selectedItems}
        recipients={recipients}
        skipShareModal={skipShareModal}
      />
    </div>
  );
}

SdkExplorerPage.getLayout = getSdkPickerLayout;
