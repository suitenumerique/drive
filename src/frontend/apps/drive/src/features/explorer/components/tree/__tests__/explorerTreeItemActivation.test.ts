import { ItemType, TreeItemData } from "@/features/drivers/types";
import { DefaultRoute } from "@/utils/defaultRoutes";
import {
  TreeViewDataType,
  TreeViewNodeTypeEnum,
} from "@gouvfr-lasuite/ui-components";
import { explorerTreeItemActivation } from "../explorerTreeItemActivation";

const node = (
  value: Record<string, unknown>,
): TreeViewDataType<TreeItemData> =>
  value as TreeViewDataType<TreeItemData>;

describe("explorerTreeItemActivation", () => {
  it("links the favorites entry and marks it as the current page", () => {
    expect(
      explorerTreeItemActivation(
        node({
          nodeType: TreeViewNodeTypeEnum.SIMPLE_NODE,
          id: DefaultRoute.FAVORITES,
          label: "Starred",
        }),
        { pathname: "/explorer/items/favorites" },
      ),
    ).toEqual({
      type: "link",
      href: "/explorer/items/favorites",
      current: true,
    });
  });

  it("keeps the minimal layout on favorite folder links", () => {
    expect(
      explorerTreeItemActivation(
        node({
          nodeType: TreeViewNodeTypeEnum.NODE,
          id: "favorites::folder-1",
          originalId: "folder-1",
          type: ItemType.FOLDER,
          title: "Notes",
        }),
        {
          pathname: "/explorer/items/[id]",
          itemId: "folder-1",
          minimal: true,
        },
      ),
    ).toEqual({
      type: "link",
      href: "/explorer/items/folder-1?minimal=true",
      current: true,
    });
  });

  it("previews files instead of navigating", () => {
    expect(
      explorerTreeItemActivation(
        node({
          nodeType: TreeViewNodeTypeEnum.NODE,
          id: "favorites::file-1",
          originalId: "file-1",
          type: ItemType.FILE,
          title: "Notes.odt",
        }),
        { pathname: "/explorer/items/favorites" },
      ),
    ).toEqual({ type: "preview" });
  });

  it("does not link a folder the user cannot open", () => {
    expect(
      explorerTreeItemActivation(
        node({
          nodeType: TreeViewNodeTypeEnum.NODE,
          id: "favorites::missing",
          originalId: "missing",
          type: ItemType.RESTRICTION,
          title: "Missing",
          target: { id: "gone", can_access: false, deleted: true },
        }),
        { pathname: "/explorer/items/favorites" },
      ),
    ).toEqual({ type: "none" });
  });

  it("links an accessible restriction to its target folder", () => {
    expect(
      explorerTreeItemActivation(
        node({
          nodeType: TreeViewNodeTypeEnum.NODE,
          id: "favorites::restriction-1",
          originalId: "restriction-1",
          type: ItemType.RESTRICTION,
          title: "Shared notes",
          target: {
            id: "folder-9",
            can_access: true,
            deleted: false,
          },
        }),
        { pathname: "/explorer/items/[id]", itemId: "folder-9" },
      ),
    ).toEqual({
      type: "link",
      href: "/explorer/items/folder-9",
      current: true,
    });
  });
});
