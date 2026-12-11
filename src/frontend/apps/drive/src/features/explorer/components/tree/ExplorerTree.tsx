import {
  useModal,
  HorizontalSeparator,
  IconSize,
  OpenMap,
  TreeDataItem,
  TreeView,
  TreeViewDataType,
  TreeViewMoveResult,
  TreeViewNodeTypeEnum,
  useTreeContext,
} from "@gouvfr-lasuite/ui-components";
import { useTranslation } from "react-i18next";
import {
  getOriginalIdFromTreeId,
  useGlobalExplorer,
} from "../GlobalExplorerContext";
import { Item, ItemType, TreeItem } from "@/features/drivers/types";
import { getDropTarget } from "@/features/drivers/utils";
import {
  DefaultRoute,
  getDefaultRoute,
  ORDERED_DEFAULT_ROUTES,
} from "@/utils/defaultRoutes";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ExplorerTreeItem } from "./ExplorerTreeItem";
import { useMoveItems } from "../../api/useMoveItem";
import { ExplorerTreeActions } from "./ExplorerTreeActions";
import { ExplorerTreeNav } from "./nav/ExplorerTreeNav";
import { addItemsMovedToast } from "../toasts/addItemsMovedToast";
import { ExplorerTreeMoveConfirmationModal } from "./ExplorerTreeMoveConfirmationModal";
import { canDrop } from "../ExplorerDndProvider";
import React from "react";
import { useAuth } from "@/features/auth/Auth";
import { ExplorerTreeNavItem } from "./nav/ExplorerTreeNavItem";
import { useRouter } from "next/router";
import { useItemActionMenuItems } from "../../hooks/useItemActionMenuItems";
import { useAppRestrictionUpdated } from "../app-view/useAppRestrictionUpdated";
import { useSelectionStore } from "../../stores/selectionStore";

const onExplorerTreeRowKeyDown = (
  event: React.KeyboardEvent<HTMLDivElement>,
) => {
  // The tree captures Tab to leave the widget. Tab from a row goes to its
  // action button, and Shift+Tab from that button goes back to the row.
  const inActions = !!(event.target as Element).closest(
    ".explorer__tree__item__actions",
  );

  if (event.key === "Tab") {
    const hasActionButton = !!event.currentTarget.querySelector(
      ".explorer__tree__item__actions button",
    );
    if (!event.shiftKey && !inActions && hasActionButton) {
      event.stopPropagation();
      return;
    }
    // The row has tabIndex -1, so the browser's Shift+Tab would land on the
    // tree container instead of the row.
    if (event.shiftKey && inActions) {
      event.preventDefault();
      event.stopPropagation();
      event.currentTarget.focus();
    }
    return;
  }

  if (inActions) {
    event.stopPropagation();
    return;
  }

  if (event.key === "Enter" && event.target === event.currentTarget) {
    event.currentTarget
      .querySelector<HTMLElement>(".explorer__tree__item__content")
      ?.click();
  }
};

export const ExplorerTree = () => {
  const move = useMoveItems();
  const moveConfirmationModal = useModal();
  const router = useRouter();
  const [moveState, setMoveState] = useState<{
    moveCallback: () => void;
    sourceItem: Item;
    targetItem: Item;
  }>();

  const treeContext = useTreeContext<TreeItem>();
  const [initialOpenState, setInitialOpenState] = useState<
    OpenMap | undefined
  >(undefined);

  const { t } = useTranslation();
  const { itemId, treeIsInitialized } = useGlobalExplorer();
  const selectionStore = useSelectionStore();
  const updateAppAfterRestriction = useAppRestrictionUpdated();
  const { getMenuItems, modals: actionModals } = useItemActionMenuItems({
    onRestrictionUpdated: async () => {
      selectionStore.clear();
      await updateAppAfterRestriction();
    },
  });
  const defaultSelectedNodeId = useMemo(() => {
    const defaultRoute = getDefaultRoute(router.pathname);
    if (defaultRoute) {
      return defaultRoute.id;
    }
    return itemId;
  }, [itemId, router.pathname]);

  // Initialize the opened nodes when the tree is initialized.
  useEffect(() => {
    if (!treeIsInitialized) {
      return;
    }
    if (initialOpenState) {
      return;
    }
    const initialOpenedNodes: OpenMap = {};

    // Browse the data to initialize the opened nodes
    const openLoadedNodes = (
      items: TreeDataItem<TreeViewDataType<TreeItem>>[],
    ) => {
      items.forEach((item) => {
        if (
          item.value.childrenCount &&
          item.value.childrenCount > 0 &&
          item.value.children &&
          item.value.children.length > 0
        ) {
          initialOpenedNodes[item.value.id] = true;

          if (item.value.children) {
            openLoadedNodes(item.children!);
          }
        }
      });
    };

    const treeData = treeContext!.treeData.nodes;
    openLoadedNodes(treeData);
    setInitialOpenState(initialOpenedNodes);
  }, [treeContext?.treeData.nodes]);

  const handleMove = (result: TreeViewMoveResult) => {
    const parent = treeContext?.treeData.getNode(result.targetModeId) as
      | Item
      | undefined;
    const target = parent ? getDropTarget(parent) : undefined;
    if (parent && !target) return;
    move.mutate(
      {
        ids: [getOriginalIdFromTreeId(result.sourceId)],
        parentId:
          parent?.type === ItemType.RESTRICTION
            ? target?.id
            : result.targetModeId
              ? getOriginalIdFromTreeId(result.targetModeId)
              : undefined,
        oldParentId: result.oldParentId
          ? getOriginalIdFromTreeId(result.oldParentId)
          : itemId,
      },
      {
        onSuccess: () => {
          addItemsMovedToast(1);
        },
      },
    );
  };

  return (
    <div className="explorer__tree">
      <ExplorerTreeActions />
      <HorizontalSeparator withPadding={false} />
      <nav
        className="explorer__tree__locations"
        aria-label={t("explorer.tree.locations")}
      >
        <ExplorerTreeNavDefault />

        {initialOpenState && (
          <TreeView
            rowProps={{ onKeyDown: onExplorerTreeRowKeyDown }}
            selectedNodeId={defaultSelectedNodeId}
            afterMove={handleMove}
            beforeMove={(moveResult, moveCallback) => {
              // TODO: this comes from the tree in the ui-kit, it needs to be explained in the documentation
              if (!moveResult.newParentId || !moveResult.oldParentId) {
                return;
              }

              const parentEntry = treeContext?.treeData.getNode(
                moveResult.newParentId,
              ) as Item | undefined;
              const parent = parentEntry
                ? getDropTarget(parentEntry)
                : undefined;
              const oldParent = treeContext?.treeData.getNode(
                moveResult.oldParentId,
              ) as Item | undefined;

              if (!parent || !oldParent) {
                return;
              }

              const oldParentPath = oldParent.path.split(".");
              const parentPath = parent.path.split(".");

              // If the workspace is the same as the old workspace, we don't need to confirm the move
              if (parentPath[0] === oldParentPath[0]) {
                moveCallback();
                return;
              }

              setMoveState({
                moveCallback,
                sourceItem: oldParent,
                targetItem: parent,
              });
              moveConfirmationModal.open();
            }}
            canDrag={(args) => {
              const item = args.value as TreeItem;
              if (item.nodeType !== TreeViewNodeTypeEnum.NODE) {
                return false;
              }

              return item.abilities?.move ?? false;
            }}
            paddingTop={0}
            canDrop={(args) => {
              const parent = args.parentNode?.data.value as Item | undefined;
              const activeItem = args.dragNodes[0].data.value as Item;
              const canDropResult = parent ? canDrop(activeItem, parent) : true;

              const result =
                args.index === 0 &&
                args.parentNode?.willReceiveDrop === true &&
                canDropResult;

              return result;
            }}
            renderNode={(props) => (
              <ExplorerTreeItem {...props} getMenuItems={getMenuItems} />
            )}
            rootNodeId={"root"}
          />
        )}
        <ExplorerTreeNav />
      </nav>
      {actionModals}
      {moveState && moveConfirmationModal.isOpen && (
        <ExplorerTreeMoveConfirmationModal
          isOpen={moveConfirmationModal.isOpen}
          onClose={() => {
            moveConfirmationModal.close();
            setMoveState(undefined);
          }}
          sourceItem={moveState.sourceItem}
          targetItem={moveState.targetItem}
          onMove={() => {
            moveState.moveCallback();
            moveConfirmationModal.close();
          }}
        />
      )}
    </div>
  );
};

type ExplorerTreeNavNode = {
  id: string;
  label: string;
  route: string;
  icon: React.ReactNode | string;
};

export const ExplorerTreeNavDefault = () => {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [nodes, setNodes] = useState<ExplorerTreeNavNode[]>([]);

  const initTree = useCallback(async () => {
    if (!user) {
      return;
    }

    const nodes: ExplorerTreeNavNode[] = ORDERED_DEFAULT_ROUTES.filter(
      (route) => route.id !== DefaultRoute.FAVORITES,
    ).map((route) => ({
      id: route.id,
      label: t(route.label),
      route: route.route,
      icon: <route.icon size={IconSize.SMALL} />,
    }));

    setNodes(nodes);
  }, [user, t]);

  useEffect(() => {
    initTree();
  }, [initTree]);

  if (nodes.length === 0) {
    return null;
  }

  return (
    <ul className="explorer__tree__nav">
      {nodes.map((node) => (
        <ExplorerTreeNavItem key={node.id} {...node} />
      ))}
    </ul>
  );
};
