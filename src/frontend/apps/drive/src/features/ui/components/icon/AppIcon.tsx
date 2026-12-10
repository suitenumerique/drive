import { IconSize, iconSizeMap } from "@gouvfr-lasuite/ui-components";
import { Puzzle } from "@gouvfr-lasuite/ui-components/icons";
import { JSX, useState } from "react";
import { IconProps } from "./Icon";
import { DocsLogoIcon } from "./DocsLogoIcon";
import { MeetLogoIcon } from "./MeetLogoIcon";
import { MigratorLogoIcon } from "./MigratorLogoIcon";
import { BuiltinAppIconName, getAppIconSource } from "./appIconSource";

const BUILTIN_APP_ICONS: Record<
  BuiltinAppIconName,
  (props: IconProps) => JSX.Element
> = {
  docs: DocsLogoIcon,
  meet: MeetLogoIcon,
  migrator: MigratorLogoIcon,
};

/**
 * The icon of an app: a built-in icon, an image from a URL, or a generic icon
 * when the app has none, names an unknown one, or its image fails to load.
 */
export const AppIcon = ({
  icon,
  size = IconSize.SMALL,
  className,
}: {
  icon?: string | null;
  size?: IconSize;
  className?: string;
}) => {
  const [imageFailed, setImageFailed] = useState(false);
  const source = getAppIconSource(icon);

  if (source.type === "url" && !imageFailed) {
    const pixels = iconSizeMap[size];
    return (
      <img
        src={source.url}
        alt=""
        aria-hidden="true"
        width={pixels}
        height={pixels}
        className={className}
        onError={() => setImageFailed(true)}
      />
    );
  }

  if (source.type === "builtin") {
    const BuiltinIcon = BUILTIN_APP_ICONS[source.name];
    return <BuiltinIcon size={size} className={className} aria-hidden="true" />;
  }

  return <Puzzle size={size} className={className} aria-hidden="true" />;
};
