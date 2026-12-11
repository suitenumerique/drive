import { TreeItem } from "@/features/drivers/types";
import { useTreeContext } from "@gouvfr-lasuite/ui-components";
import { useRouter } from "next/router";
import { useGlobalExplorer } from "../../GlobalExplorerContext";
import { isUnmodifiedPrimaryClick } from "../explorerTreeItemActivation";

type ExplorerTreeNavItemProps = {
  icon: React.ReactNode;
  label: string;
  route: string;
};

export const ExplorerTreeNavItem = ({
  icon,
  label,
  route,
}: ExplorerTreeNavItemProps) => {
  const { setIsLeftPanelOpen } = useGlobalExplorer();
  const treeContext = useTreeContext<TreeItem>();
  const router = useRouter();
  const isActive = router.pathname === route;

  // Ctrl, Cmd or Shift click keeps the native link behavior (new tab or
  // window). Only a plain click navigates inside the app.
  const handleClick = (event: React.MouseEvent<HTMLAnchorElement>) => {
    if (!isUnmodifiedPrimaryClick(event)) {
      return;
    }
    event.preventDefault();
    router.push(route);
    treeContext?.treeData?.setSelectedNode(undefined);
    setIsLeftPanelOpen(false);
  };

  return (
    <li>
      <a
        href={route}
        className={`explorer__tree__nav__item ${isActive ? "active" : ""}`}
        aria-current={isActive ? "page" : undefined}
        onClick={handleClick}
      >
        <span className="explorer__tree__nav__item__icon" aria-hidden="true">
          {icon}
        </span>
        <span className="explorer__tree__nav__item__label">{label}</span>
      </a>
    </li>
  );
};
