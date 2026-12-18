import type { Driver } from "@/features/drivers/Driver";
import { Item, ItemType } from "@/features/drivers/types";

export type UploadChoice = "version" | "copy" | "cancel";
type Destination = { filename: string; versionOf?: Item };
const MAX_TITLE_LENGTH = 255;

export const uploadErrorCode = (code: string | undefined, isVersion: boolean) => {
  if (isVersion) {
    if (code === "user_quota_exceeded" || code === "user_override_quota_exceeded") {
      return "creator_quota_exceeded";
    }
    if (
      code === "organization_quota_exceeded" ||
      code === "no_organization" ||
      code === "not_activated"
    ) {
      return `creator_${code}`;
    }
  }
  return code ?? "unknown";
};

// Look beyond the current grid page and ignore the explorer's active filters.
export const createUploadLookup = (
  driver: Pick<Driver, "getChildren" | "getItems">,
  parentId: string | undefined,
  filenames: string[],
) => {
  const load = async (page: number, title?: string) => {
    const filters = title ? { title, page } : { page };
    if (parentId) return driver.getChildren(parentId, filters);
    const result = await driver.getItems({ ...filters, is_creator_me: true });
    // The title filter can also return nested files when their parent does not match.
    return {
      ...result,
      children: result.children.filter((item) => item.path === item.id),
    };
  };

  // Share one listing for batches in small folders. Otherwise filter on the server.
  const queuedNames = new Set(filenames.map((name) => name.trim()));
  let directory: Item[] | undefined;
  let checkSize = filenames.length > 1 && queuedNames.size === filenames.length;
  const search = async (title: string, signal: AbortSignal) => {
    if (checkSize) {
      checkSize = false;
      const first = await load(1);
      if (!first.pagination.hasMore) directory = first.children;
    }
    if (directory) return directory;
    const items: Item[] = [];
    for (let page = 1; ; page++) {
      signal.throwIfAborted();
      const result = await load(page, title);
      items.push(...result.children);
      if (!result.pagination.hasMore) return items;
    }
  };

  return async (
    filename: string,
    signal: AbortSignal,
    choose: () => Promise<UploadChoice>,
  ): Promise<Destination | undefined> => {
    const name = filename.trim();
    const items = await search(name, signal);
    signal.throwIfAborted();
    const matches = items.filter((item) => item.title === name);
    if (!matches.length) return { filename };

    // Never choose between several files by name.
    const [match] = matches;
    if (
      matches.length === 1 &&
      match.type === ItemType.FILE &&
      match.abilities.versions_create
    ) {
      const choice = await choose();
      if (choice === "cancel") return;
      if (choice === "version") return { filename, versionOf: match };
    }

    // Only the folder API renames copies automatically.
    if (parentId) return { filename };
    const dot = name.lastIndexOf(".");
    const extension = dot > 0 ? name.slice(dot) : "";
    const base = Array.from(name.slice(0, name.length - extension.length));
    const available = MAX_TITLE_LENGTH - Array.from(extension).length;
    let prefix: string | undefined;
    let taken = new Set<string>();
    for (let index = 1; ; index++) {
      const suffix = String(index).padStart(2, "0");
      // Reserve space for the suffix without breaking a Unicode character.
      const length = available - suffix.length - 1;
      if (length < 1) throw new Error("File extension too long");
      const stem = base.slice(0, length).join("") + "_";
      if (stem !== prefix) {
        prefix = stem;
        const copies = await search(prefix, signal);
        taken = new Set(copies.map((item) => item.title));
      }
      const candidate = stem + suffix + extension;
      if (!taken.has(candidate) && !queuedNames.has(candidate)) {
        queuedNames.add(candidate);
        return { filename: candidate };
      }
    }
  };
};
