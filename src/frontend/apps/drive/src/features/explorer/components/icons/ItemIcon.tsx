import { Item, ItemType } from "@/features/drivers/types";
import folderIcon from "@/assets/folder/folder.svg";
import folderRestrictedIcon from "@/assets/folder/folder-restricted.svg";
import {
  FileIcon,
  FileIconContent,
  IconSize,
} from "@gouvfr-lasuite/ui-components";
import { itemToPreviewFile } from "../../utils/utils";

type ItemIconProps = {
  item: Item;
  size?: IconSize | number;
  type?: "mini" | "normal";
};

// Global icon component for all items, same logic as the one in the ui-kit ( FileIcon )
// but provide support for folders.
export const ItemIcon = ({
  item,
  size = IconSize.MEDIUM,
  type = "normal",
}: ItemIconProps) => {
  const extendedIcon = getItemExtendedIcon(item);
  if (extendedIcon) {
    return <FileIconContent icon={extendedIcon} size={size} />;
  }
  return <FileIcon file={itemToPreviewFile(item)} size={size} type={type} />;
};

/**
 * The ui-kit already provides lots of icons for different mime types.
 * Drive adds its own icons for folders, including restricted ones.
 * A suspicious file is handled by `FileIcon` through `isSuspicious`.
 *
 * This function returns the appropriate icon for those extended cases, if
 * the item is not an extended case, it returns null. That way we can use the
 * ui-kit icon as a fallback.
 */
export const getItemExtendedIcon = (item: Item): string | null => {
  if (item.is_restricted || item.type === ItemType.RESTRICTION) {
    return folderRestrictedIcon.src;
  }

  if (item.type === ItemType.FOLDER) {
    return folderIcon.src;
  }

  return null;
};
