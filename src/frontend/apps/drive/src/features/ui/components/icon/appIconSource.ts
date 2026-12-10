/**
 * Icons built into the frontend, named by the "icon" of an app of the
 * ITEM_SOURCE_APPS setting.
 */
export const BUILTIN_APP_ICON_NAMES = ["docs", "meet", "migrator"] as const;

export type BuiltinAppIconName = (typeof BUILTIN_APP_ICON_NAMES)[number];

export type AppIconSource =
  | { type: "url"; url: string }
  | { type: "builtin"; name: BuiltinAppIconName }
  | { type: "generic" };

const isBuiltinAppIconName = (icon: string): icon is BuiltinAppIconName =>
  (BUILTIN_APP_ICON_NAMES as readonly string[]).includes(icon);

/**
 * Read the "icon" of an app: an image URL when absolute or relative to the
 * frontend, else the name of a built-in icon. A missing or unknown icon falls
 * back to a generic one.
 */
export const getAppIconSource = (icon?: string | null): AppIconSource => {
  if (!icon) {
    return { type: "generic" };
  }
  if (/^(https?:\/\/|\/)/.test(icon)) {
    return { type: "url", url: icon };
  }
  if (isBuiltinAppIconName(icon)) {
    return { type: "builtin", name: icon };
  }
  return { type: "generic" };
};
