import {
  Item,
  ItemType,
  TreeItem,
  TreeItemData,
} from "@/features/drivers/types";
import {
  Icon,
  IconSize,
  NodeRendererProps,
  TreeDataItem,
  TreeViewDataType,
  TreeViewItem,
  TreeViewNodeTypeEnum,
} from "@gouvfr-lasuite/ui-components";
import { DroppableNodeTree } from "./DroppableNodeTree";
import {
  NavigationEventType,
  useGlobalExplorer,
} from "../GlobalExplorerContext";
import { ExplorerTreeItemActions } from "./ExplorerTreeItemActions";
import { useRouter } from "next/router";
import { useEffect, useId, useRef } from "react";
import { DefaultRoute } from "@/utils/defaultRoutes";
import { useIsMinimalLayout } from "@/utils/useLayout";
import { setFromRoute } from "../../utils/utils";
import folderIconTree from "@/assets/tree/folder.svg";
import { FolderRestricted } from "@gouvfr-lasuite/ui-components/icons";
import {
  getNavigableItem,
  isFolderAccessDenied,
  isUnavailableRestriction,
} from "@/features/drivers/utils";

import { UseItemActionMenuItemsReturn } from "../../hooks/useItemActionMenuItems";
import {
  ExplorerTreeItemActivation,
  explorerTreeItemActivation,
  isUnmodifiedPrimaryClick,
} from "./explorerTreeItemActivation";

type ExplorerTreeItemProps = NodeRendererProps<TreeDataItem<TreeItem>> & {
  getMenuItems: UseItemActionMenuItemsReturn["getMenuItems"];
};

export const ExplorerTreeItem = ({
  getMenuItems,
  ...props
}: ExplorerTreeItemProps) => {
  const { itemId, onNavigate, setPreviewItem, setPreviewItems } =
    useGlobalExplorer();
  const router = useRouter();
  const minimal = useIsMinimalLayout();

  const item: TreeViewDataType<TreeItemData> = props.node.data.value;
  const activation = explorerTreeItemActivation(item, {
    pathname: router.pathname,
    itemId,
    minimal,
  });

  // Keyboard focus sits on the treeitem row, which the UI kit renders, so the
  // current page has to be exposed there rather than on the nested link.
  const itemRef = useRef<HTMLDivElement>(null);
  const isCurrentPage = activation.type === "link" && activation.current;
  useEffect(() => {
    const row = itemRef.current?.closest("[role='treeitem']");
    if (!isCurrentPage || !row) {
      return;
    }
    row.setAttribute("aria-current", "page");
    return () => row.removeAttribute("aria-current");
  }, [isCurrentPage]);

  // The action button is shown while the row has focus, so the row is named
  // by its title only.
  const titleId = useId();
  useEffect(() => {
    const row = itemRef.current?.closest("[role='treeitem']");
    if (!row) {
      return;
    }
    row.setAttribute("aria-labelledby", titleId);
    return () => row.removeAttribute("aria-labelledby");
  }, [titleId]);

  const activate = () => {
    if (activation.type === "preview") {
      setPreviewItems([item as Item]);
      setPreviewItem(item as Item);
      return;
    }
    if (activation.type !== "link") {
      return;
    }
    if (item.nodeType === TreeViewNodeTypeEnum.SIMPLE_NODE) {
      router.push(activation.href);
      return;
    }
    const navigableItem = getNavigableItem(item as Item);
    if (!navigableItem) {
      return;
    }
    setFromRoute(DefaultRoute.FAVORITES);
    onNavigate({
      type: NavigationEventType.ITEM,
      item: navigableItem,
    });
  };

  return (
    <>
      <DroppableNodeTree id={props.node.id} item={item} nodeTree={props}>
        <TreeViewItem {...props} testId={`tree_item`} onClick={activate}>
          <div
            ref={itemRef}
            className="explorer__tree__item"
            data-testid="tree_item_content"
          >
            <ExplorerTreeItemMain
              item={item}
              activation={activation}
              titleId={titleId}
            />

            {item?.nodeType === TreeViewNodeTypeEnum.NODE && (
              <ExplorerTreeItemActions
                item={item as Item}
                getMenuItems={getMenuItems}
              />
            )}
          </div>
        </TreeViewItem>
      </DroppableNodeTree>
    </>
  );
};

const ExplorerTreeItemMain = ({
  item,
  activation,
  titleId,
}: {
  item: TreeViewDataType<TreeItemData>;
  activation: ExplorerTreeItemActivation;
  titleId: string;
}) => {
  const style =
    item.nodeType === TreeViewNodeTypeEnum.NODE &&
    isUnavailableRestriction(item) &&
    !isFolderAccessDenied(item)
      ? { opacity: 0.5, cursor: "not-allowed" }
      : undefined;

  const content = (
    <>
      <span className="explorer__tree__item__icon" aria-hidden="true">
        <ExplorerTreeItemIcon item={item} />
        {item.nodeType === TreeViewNodeTypeEnum.SIMPLE_NODE && (
          <Icon
            size={IconSize.SMALL}
            name={"star_border"}
            color="var(--c--contextuals--content--semantic--neutral--tertiary)"
          />
        )}
      </span>
      {item.nodeType === TreeViewNodeTypeEnum.NODE && (
        <span id={titleId} className="explorer__tree__item__title">
          {item.title}
        </span>
      )}
      {item.nodeType === TreeViewNodeTypeEnum.SIMPLE_NODE && (
        <span id={titleId} className="explorer__tree__item__title">
          {item.label}
        </span>
      )}
    </>
  );

  if (activation.type === "link") {
    return (
      <a
        href={activation.href}
        className="explorer__tree__item__content"
        tabIndex={-1}
        draggable={false}
        style={style}
        onClick={(event) => {
          // A plain click is handled by the row so the app navigates in
          // place. Modified clicks keep the browser's new tab behavior.
          if (isUnmodifiedPrimaryClick(event)) {
            event.preventDefault();
          } else {
            event.stopPropagation();
          }
        }}
      >
        {content}
      </a>
    );
  }

  if (activation.type === "preview") {
    return (
      <button
        type="button"
        className="explorer__tree__item__content"
        tabIndex={-1}
        style={style}
      >
        {content}
      </button>
    );
  }

  return (
    <div className="explorer__tree__item__content" style={style}>
      {content}
    </div>
  );
};

export const ExplorerTreeItemIcon = ({
  item,
}: {
  item: TreeViewDataType<TreeItem>;
  size?: IconSize;
}) => {
  if (item.nodeType === TreeViewNodeTypeEnum.NODE) {
    if (item.is_restricted || item.type === ItemType.RESTRICTION) {
      return <FolderRestricted size={IconSize.SMALL} />;
    }
    return (
      <img
        className="c__file-icon icon--small"
        src={folderIconTree.src}
        alt=""
      />
    );
  }

  return null;
};
