import { Item, ItemType, TreeItemData } from "@/features/drivers/types";
import {
  getNavigableItem,
  isFolderAccessDenied,
} from "@/features/drivers/utils";
import { DefaultRoute } from "@/utils/defaultRoutes";
import {
  TreeViewDataType,
  TreeViewNodeTypeEnum,
} from "@gouvfr-lasuite/ui-components";

type ExplorerTreeLocation = {
  pathname: string;
  itemId?: string;
  minimal?: boolean;
};

export type ExplorerTreeItemActivation =
  | { type: "link"; href: string; current: boolean }
  | { type: "preview" }
  | { type: "none" };

const withMinimal = (href: string, minimal: boolean | undefined) =>
  minimal ? `${href}?minimal=true` : href;

export const explorerTreeItemActivation = (
  item: TreeViewDataType<TreeItemData>,
  location: ExplorerTreeLocation,
): ExplorerTreeItemActivation => {
  if (item.nodeType === TreeViewNodeTypeEnum.SIMPLE_NODE) {
    if (item.id !== DefaultRoute.FAVORITES) {
      return { type: "none" };
    }
    return {
      type: "link",
      href: withMinimal("/explorer/items/favorites", location.minimal),
      current: location.pathname === "/explorer/items/favorites",
    };
  }

  if (item.nodeType !== TreeViewNodeTypeEnum.NODE) {
    return { type: "none" };
  }

  if (item.type === ItemType.FILE || isFolderAccessDenied(item)) {
    return { type: "preview" };
  }

  const navigableItem = getNavigableItem(item as Item);
  if (!navigableItem) {
    return { type: "none" };
  }

  const id = navigableItem.originalId ?? navigableItem.id;
  return {
    type: "link",
    href: withMinimal(`/explorer/items/${id}`, location.minimal),
    current: location.itemId === id,
  };
};

export const isUnmodifiedPrimaryClick = (event: {
  metaKey: boolean;
  ctrlKey: boolean;
  shiftKey: boolean;
  altKey: boolean;
  button: number;
}) =>
  !event.metaKey &&
  !event.ctrlKey &&
  !event.shiftKey &&
  !event.altKey &&
  event.button === 0;
