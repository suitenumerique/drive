import {
  DndContext,
  DragEndEvent,
  DragOverlay,
  DragStartEvent,
  Modifier,
  MouseSensor,
  TouchSensor,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import { getEventCoordinates } from "@dnd-kit/utilities";
import { useMoveItems } from "../api/useMoveItem";
import {
  itemToTreeItem,
  useGlobalExplorer,
  getOriginalIdFromTreeId,
} from "./GlobalExplorerContext";
import { Item, ItemType, TreeItem } from "@/features/drivers/types";
import { getDropTarget } from "@/features/drivers/utils";
import { ExplorerDragOverlay } from "./tree/ExploreDragOverlay";
import {
  TreeViewNodeTypeEnum,
  useTreeContext,
  useModal,
} from "@gouvfr-lasuite/ui-components";
import { addItemsMovedToast } from "./toasts/addItemsMovedToast";
import { createContext, useContext, useState } from "react";
import {
  ConfirmationMoveState,
  ExplorerTreeMoveConfirmationModal,
} from "./tree/ExplorerTreeMoveConfirmationModal";
import { DefaultRoute } from "@/utils/defaultRoutes";
import { useMutationCreateFavoriteItem } from "../hooks/useMutations";
import { useSelectionCount, useSelectionStore } from "../stores/selectionStore";

const activationConstraint = {
  distance: 20,
};

type ExplorerDndProviderProps = {
  children: React.ReactNode;
};

type DndContextType = {
  overedItemIds: Record<string, boolean>;
  setOveredItemIds: React.Dispatch<
    React.SetStateAction<Record<string, boolean>>
  >;
};

const DragItemContext = createContext<DndContextType | undefined>(undefined);

export const useDragItemContext = () => {
  const context = useContext(DragItemContext);
  if (!context) {
    throw new Error("useDndContext must be used within an ExplorerDndProvider");
  }
  return context;
};

export const ExplorerDndProvider = ({ children }: ExplorerDndProviderProps) => {
  const moveConfirmationModal = useModal();
  const [overedItemIds, setOveredItemIds] = useState<Record<string, boolean>>(
    {},
  );
  const [moveState, setMoveState] = useState<ConfirmationMoveState | undefined>(
    undefined,
  );
  const { itemId } = useGlobalExplorer();
  const selectionStore = useSelectionStore();
  const setSelectedItems = selectionStore.setSelectedItems;
  const { mutateAsync: createFavoriteItem } = useMutationCreateFavoriteItem();

  const treeContext = useTreeContext<TreeItem>();

  const moveItems = useMoveItems();
  const mouseSensor = useSensor(MouseSensor, {
    activationConstraint,
  });

  const touchSensor = useSensor(TouchSensor, {
    activationConstraint,
  });
  // Pointer drag only. KeyboardSensor started a drag on Space and Enter,
  // which the grid now uses to select and open a row.
  const sensors = useSensors(mouseSensor, touchSensor);
  const handleCreateFavoriteItem = async (item: Item) => {
    await createFavoriteItem(item.id);
    // Generate a unique tree ID for the favorite item
    const itemTree = itemToTreeItem(item, DefaultRoute.FAVORITES, true);
    treeContext?.treeData.addChild(DefaultRoute.FAVORITES, itemTree);
  };

  const handleDragStart = (ev: DragStartEvent) => {
    document.body.style.cursor = "grabbing";
    const item = ev.active.data.current?.item as Item;
    if (!item) {
      return;
    }

    if (selectionStore.getSelectedItems().length > 0) {
      return;
    }

    setSelectedItems([item]);
  };

  const handleMoveConfirmation = async (newParentId: string) => {
    const currentSelected = selectionStore.getSelectedItems();
    currentSelected
      .map((item) => item.id)
      .forEach((id) => {
        treeContext?.treeData.moveNode(id, newParentId, 0);
      });

    setOveredItemIds({});
    const ids = currentSelected.map((item) => item.id);
    await moveItems
      .mutateAsync(
        {
          ids: ids,
          parentId: newParentId,
          oldParentId: itemId,
        },
        {
          onSuccess: () => {
            addItemsMovedToast(ids.length);
            // Reset the selected items after the move
            setSelectedItems([]);
          },
        },
      )
      .catch(() => {
        // The error feedback is already handled by the mutation's onError.
      });
  };

  const handleDragEnd = async ({ active, over }: DragEndEvent) => {
    document.body.style.cursor = "default";

    const activeItemRaw = active.data.current?.item as Item;
    const overItemRaw = over?.data.current?.item as Item;

    // Extract the original item ID from the tree ID (handles favorites path format)
    const activeItem = {
      ...activeItemRaw,
      id: getOriginalIdFromTreeId(activeItemRaw.id),
    };
    const overItemId = overItemRaw?.id
      ? getOriginalIdFromTreeId(overItemRaw.id)
      : undefined;

    if (overItemId === DefaultRoute.FAVORITES && activeItem) {
      await handleCreateFavoriteItem(activeItem);
      return;
    }

    if (!activeItem || !overItemRaw || !overItemId) {
      return;
    }

    const overItem = getDropTarget({ ...overItemRaw, id: overItemId });
    if (!overItem) return;

    if (activeItem.id === overItem.id) {
      return;
    }

    const canDropResult = canDrop(activeItem, overItem);

    if (!canDropResult) {
      return;
    }

    const pathActiveItemSegments = activeItem.path.split(".");
    const pathOverItemSegments = overItem.path.split(".");

    if (pathActiveItemSegments[0] !== pathOverItemSegments[0]) {
      setMoveState({
        sourceItem: activeItem,
        targetItem: overItem,
      });
      setOveredItemIds({});
      moveConfirmationModal.open();
      return;
    }

    await handleMoveConfirmation(overItem.id);
  };

  return (
    <>
      <DndContext
        sensors={sensors}
        modifiers={[snapToTopLeft]}
        onDragStart={handleDragStart}
        onDragEnd={handleDragEnd}
      >
        <DragOverlay dropAnimation={null}>
          <SelectionCountDragOverlay />
        </DragOverlay>
        <DragItemContext.Provider
          value={{
            overedItemIds,
            setOveredItemIds,
          }}
        >
          {children}
        </DragItemContext.Provider>
      </DndContext>
      {moveState && moveConfirmationModal.isOpen && (
        <ExplorerTreeMoveConfirmationModalWithCount
          isOpen={moveConfirmationModal.isOpen}
          onClose={() => {
            moveConfirmationModal.close();
            setMoveState(undefined);
          }}
          sourceItem={moveState.sourceItem}
          targetItem={moveState.targetItem}
          onMove={() => {
            handleMoveConfirmation(moveState.targetItem.id);
            moveConfirmationModal.close();
          }}
        />
      )}
    </>
  );
};

const SelectionCountDragOverlay = () => {
  const count = useSelectionCount();
  return <ExplorerDragOverlay count={count} />;
};

const ExplorerTreeMoveConfirmationModalWithCount = (
  props: Omit<
    React.ComponentProps<typeof ExplorerTreeMoveConfirmationModal>,
    "itemsCount"
  >,
) => {
  const count = useSelectionCount();
  return <ExplorerTreeMoveConfirmationModal {...props} itemsCount={count} />;
};

export const snapToTopLeft: Modifier = ({
  activatorEvent,
  draggingNodeRect,
  transform,
}) => {
  if (draggingNodeRect && activatorEvent) {
    const activatorCoordinates = getEventCoordinates(activatorEvent);

    if (!activatorCoordinates) {
      return transform;
    }

    const offsetX = activatorCoordinates.x - draggingNodeRect.left;
    const offsetY = activatorCoordinates.y - draggingNodeRect.top;

    return {
      ...transform,
      x: transform.x + offsetX - 5,
      y: transform.y + offsetY - 5,
    };
  }

  return transform;
};

export const canDrop = (
  activeItem: Item,
  overItem: Item | TreeItem,
): boolean => {
  if ("type" in overItem && overItem.type === ItemType.RESTRICTION) {
    const target = getDropTarget(overItem as Item);
    return target ? canDrop(activeItem, target) : false;
  }
  // Extract the original item ID from the tree ID (handles favorites path format)
  const overItemId = overItem?.id
    ? getOriginalIdFromTreeId(overItem.id)
    : undefined;
  const activeItemId = getOriginalIdFromTreeId(activeItem.id);

  if (overItemId === DefaultRoute.FAVORITES) {
    return true;
  }
  if (activeItemId === overItemId) {
    return false;
  }

  if ("nodeType" in overItem) {
    if (overItem.nodeType !== TreeViewNodeTypeEnum.NODE) {
      return false;
    }
  }

  const activePath = activeItem.path;
  const overPath = overItem.path;

  // A location entry cannot be moved inside the folder it points to.
  if (
    activeItem.target &&
    overPath?.split(".").includes(activeItem.target.id)
  ) {
    return false;
  }

  const canCreateChildren = overItem.abilities?.children_create;
  const canMove = activeItem.abilities?.move;

  if (!canCreateChildren || !canMove) {
    return false;
  }

  if (!activePath || !overPath) {
    return false;
  }

  const activePathSegments = activePath.split(".");
  const overPathSegments = overPath.split(".");

  // Cannot drop an item into its children
  if (overPath.startsWith(activePath)) {
    return false;
  }

  if (overPathSegments.length < 1) {
    return false;
  }

  // Check if the active item is a direct child of the over item
  // by removing the last segment from active path and comparing with over path
  const activePathWithoutLastSegment = activePathSegments
    .slice(0, -1)
    .join(".");

  // Cannot drop an item into its direct parent
  if (activePathWithoutLastSegment === overPath) {
    return false;
  }

  return true;
};
