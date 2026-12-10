import { Filter, FilterOption } from "@gouvfr-lasuite/ui-components";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Key } from "react-aria-components";
import { useConfig } from "@/features/config/ConfigProvider";
import { AppIcon } from "@/features/ui/components/icon/AppIcon";

export const ExplorerFilterSource = (props: {
  value: string | null;
  onChange: (value: Key | null) => void;
}) => {
  const { t } = useTranslation();
  const { config } = useConfig();

  // The apps come from the backend settings, which only list those mapped to
  // an external API client on this instance, with their label and icon.
  const options: FilterOption[] = useMemo(
    () =>
      (config?.ITEM_SOURCE_APPS ?? []).map(({ id, label, icon }) => ({
        label,
        value: id,
        render: () => (
          <div className="explorer__filters__item">
            <AppIcon icon={icon} className="explorer__filters__item__logo" />
            {label}
          </div>
        ),
      })),
    [config?.ITEM_SOURCE_APPS],
  );

  // No app creates items on this instance: the filter would have nothing to offer.
  if (options.length === 0) {
    return null;
  }

  return (
    <Filter
      label={t("explorer.filters.source.label")}
      resetLabel={t("explorer.filters.source.reset_name")}
      options={options}
      selectedKey={props.value ?? null} // undefined would trigger "uncontrolled components become controlled" warning.
      onSelectionChange={props.onChange}
    />
  );
};
