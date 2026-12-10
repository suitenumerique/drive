import { DropdownMenu, useDropdownMenu } from "@gouvfr-lasuite/ui-components";
import { FileUp, FolderUp } from "@gouvfr-lasuite/ui-components/icons";
import { useTranslation } from "react-i18next";
export type ImportDropdownProps = {
  trigger: React.ReactNode;
  importMenu: ReturnType<typeof useDropdownMenu>;
};

export const ImportDropdown = ({
  trigger,
  importMenu,
}: ImportDropdownProps) => {
  const { t } = useTranslation();
  return (
    <DropdownMenu
      options={[
        {
          icon: <FileUp />,
          label: t("explorer.tree.import.files"),
          value: "info",
          callback: () => {
            document.getElementById("import-files")?.click();
          },
        },
        {
          icon: <FolderUp />,
          label: t("explorer.tree.import.folders"),
          value: "info",
          callback: () => {
            document.getElementById("import-folders")?.click();
          },
        },
      ]}
      {...importMenu}
      onOpenChange={importMenu.setIsOpen}
    >
      {trigger}
    </DropdownMenu>
  );
};
