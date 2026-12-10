import {
  Filter,
  FilterOption,
  IconProps,
  IconSize,
} from "@gouvfr-lasuite/ui-components";
import { JSX, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Key } from "react-aria-components";
import { useConfig } from "@/features/config/ConfigProvider";
import { DocsLogoIcon } from "@/features/ui/components/icon/DocsLogoIcon";
import { MeetLogoIcon } from "@/features/ui/components/icon/MeetLogoIcon";
import { MigratorLogoIcon } from "@/features/ui/components/icon/MigratorLogoIcon";

// Apps the frontend knows how to display, in the order of the mockups. The
// backend only lists those mapped to an external API client on this instance.
const SOURCE_OPTIONS: {
  value: string;
  icon: (props: Partial<IconProps>) => JSX.Element;
}[] = [
  { value: "meet", icon: MeetLogoIcon },
  { value: "docs", icon: DocsLogoIcon },
  { value: "migrator", icon: MigratorLogoIcon },
];

export const ExplorerFilterSource = (props: {
  value: string | null;
  onChange: (value: Key | null) => void;
}) => {
  const { t } = useTranslation();
  const { config } = useConfig();

  const options: FilterOption[] = useMemo(() => {
    const apps = config?.ITEM_SOURCE_APPS ?? [];
    return SOURCE_OPTIONS.filter(({ value }) => apps.includes(value)).map(
      ({ value, icon: Icon }) => ({
        label: t(`explorer.filters.source.options.${value}`),
        value,
        render: () => (
          <div className="explorer__filters__item">
            <Icon
              className="explorer__filters__item__logo"
              size={IconSize.SMALL}
              aria-hidden="true"
            />
            {t(`explorer.filters.source.options.${value}`)}
          </div>
        ),
      }),
    );
  }, [config?.ITEM_SOURCE_APPS, t]);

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
