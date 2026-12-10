import { useAppExplorer } from "@/features/explorer/components/app-view/AppExplorer";
import { useAuth } from "@/features/auth/Auth";
import { ALL, handleFilterChange, trackFilterApplied } from "./filterUtils";
import { ExplorerFilterCategory } from "./ExplorerFilterCategory";
import { ExplorerFilterContact } from "./ExplorerFilterContact";
import { ExplorerFilterModified } from "./ExplorerFilterModified";
import { ExplorerFilterSource } from "./ExplorerFilterSource";
import { SmartScroller } from "@gouvfr-lasuite/ui-components";
import { useTranslation } from "react-i18next";

export const ExplorerFilters = () => {
  const { filters, onFiltersChange } = useAppExplorer();
  const { user } = useAuth();
  const { t } = useTranslation();

  const onChange = (name: string, value: unknown) => {
    onFiltersChange?.(handleFilterChange(filters, name, value));
    trackFilterApplied(name, value, "explorer");
  };

  return (
    <div className="explorer__filters__container">
      <h2 className="explorer__filters__heading">
        {t("explorer.filters.heading")}
      </h2>
      <SmartScroller>
        <div className="explorer__filters">
          <ExplorerFilterCategory
            value={filters?.category ?? null}
            onChange={(value) => onChange("category", value)}
          />
          {/* Contacts and user search both require authentication. */}
          {user && (
            <ExplorerFilterContact
              value={filters?.contact}
              onChange={(value) => onChange("contact", value ?? ALL)}
            />
          )}
          <ExplorerFilterModified
            value={filters?.modified}
            onChange={(value) => onChange("modified", value ?? null)}
          />
          <ExplorerFilterSource
            value={filters?.source_app ?? null}
            onChange={(value) => onChange("source_app", value)}
          />
        </div>
      </SmartScroller>
    </div>
  );
};
