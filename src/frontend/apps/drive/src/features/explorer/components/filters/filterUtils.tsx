import posthog from "posthog-js";
import { ItemFilters } from "@/features/drivers/Driver";
import { ExplorerFilterModifiedValue } from "./ExplorerFilterModified";
import { presetRange, applyDateRange } from "../../utils/dateFilters";
export const ALL = "all";

export const handleFilterChange = (
  filters: ItemFilters = {},
  name: string,
  value: unknown,
) => {
  if (value === ALL || !value) {
    const newFilters = { ...filters };
    delete newFilters[name as keyof ItemFilters];
    return newFilters;
  } else {
    return { ...filters, [name]: value };
  }
};

/**
 * This function converts the filters object to a query params object.
 */
export const convertFiltersToQueryParams = (
  filters: ItemFilters,
): Omit<ItemFilters, "modified"> => {
  let newFilters = { ...filters };

  /**
   * Modified filter.
   */
  delete newFilters.modified;
  const actualDateRange =
    filters.modified?.customRange ?? presetRange(filters.modified?.key);
  newFilters = applyDateRange(newFilters, actualDateRange);

  return newFilters;
};

const POSTHOG_EVENT_FILTER_APPLIED = "filter_applied";

export type FilterContext = "explorer" | "search";

/**
 * The tracked value of a filter, null when it is cleared. A custom date range
 * is tracked as "custom": the dates themselves tell nothing about the usage.
 */
const toTrackedValue = (name: string, value: unknown) => {
  if (value === ALL || !value) {
    return null;
  }
  if (name === "modified") {
    const modified = value as ExplorerFilterModifiedValue;
    return modified.customRange ? "custom" : (modified.key ?? null);
  }
  return String(value);
};

/**
 * Track a filter being applied, changed or cleared. The contact is never sent:
 * it identifies a user.
 */
export const trackFilterApplied = (
  name: string,
  value: unknown,
  context: FilterContext,
) => {
  posthog.capture(POSTHOG_EVENT_FILTER_APPLIED, {
    filter: name,
    context,
    ...(name !== "contact" && { value: toTrackedValue(name, value) }),
  });
};
