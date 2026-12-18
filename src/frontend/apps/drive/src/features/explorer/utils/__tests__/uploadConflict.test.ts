import { Item, ItemType } from "@/features/drivers/types";
import { createUploadLookup, uploadErrorCode } from "../uploadConflict";

describe("upload errors", () => {
  it.each([
    ["user_quota_exceeded", "creator_quota_exceeded"],
    ["user_override_quota_exceeded", "creator_quota_exceeded"],
    ["organization_quota_exceeded", "creator_organization_quota_exceeded"],
    ["no_organization", "creator_no_organization"],
    ["not_activated", "creator_not_activated"],
    ["item_locked", "item_locked"],
    ["permission_denied", "permission_denied"],
  ])("selects the right message for %s", (code, versionCode) => {
    expect(uploadErrorCode(code, true)).toBe(versionCode);
    expect(uploadErrorCode(code, false)).toBe(code);
  });
});

const name = "budget.txt";
const target = {
  id: "original",
  path: "original",
  type: ItemType.FILE,
  title: name,
  abilities: { versions_create: true },
} as Item;
const page = (children: Item[], hasMore = false) => ({
  children,
  pagination: { currentPage: 1, hasMore },
});

describe("upload conflicts", () => {
  const driver = { getItems: jest.fn(), getChildren: jest.fn() };
  const choose = jest.fn();
  const signal = new AbortController().signal;

  beforeEach(() => {
    jest.resetAllMocks();
  });

  it("finds the exact title on a later page of the destination", async () => {
    driver.getChildren
      .mockResolvedValueOnce(page([{ ...target, title: "Budget.txt" }], true))
      .mockResolvedValueOnce(page([target]));
    choose.mockResolvedValue("version");
    const lookup = createUploadLookup(driver, "folder", [name]);
    await expect(lookup(name, signal, choose)).resolves.toEqual({
      filename: name,
      versionOf: target,
    });
    expect(driver.getChildren).toHaveBeenLastCalledWith("folder", {
      title: name,
      page: 2,
    });
    expect(driver.getItems).not.toHaveBeenCalled();
  });

  it.each([
    { reason: "a folder", items: [{ ...target, type: ItemType.FOLDER }] },
    { reason: "no permission", items: [{ ...target, abilities: {} }] },
    { reason: "several matches", items: [target, { ...target, id: "other" }] },
    { reason: "a partial match", items: [{ ...target, title: "old-" + name }] },
  ])("never proposes a version for $reason", async ({ items }) => {
    driver.getChildren.mockResolvedValue(page(items as Item[]));
    const lookup = createUploadLookup(driver, "folder", [name]);
    await expect(lookup(name, signal, choose)).resolves.toEqual({ filename: name });
    expect(choose).not.toHaveBeenCalled();
  });

  it("lets the server rename a copy inside a folder", async () => {
    driver.getChildren.mockResolvedValue(page([target]));
    choose.mockResolvedValue("copy");
    const lookup = createUploadLookup(driver, "folder", [name]);
    await expect(lookup(name, signal, choose)).resolves.toEqual({ filename: name });
    expect(choose).toHaveBeenCalledTimes(1);
  });

  it("excludes nested matches from the root and checks occupied suffixes", async () => {
    driver.getItems
      .mockResolvedValueOnce(page([target, { ...target, path: "folder.nested" }]))
      .mockResolvedValueOnce(page([{ ...target, title: "budget_01.txt" }]));
    choose.mockResolvedValue("copy");
    const lookup = createUploadLookup(driver, undefined, [name]);
    await expect(lookup(name, signal, choose)).resolves.toEqual({
      filename: "budget_02.txt",
    });
    expect(driver.getItems).toHaveBeenCalledWith({
      is_creator_me: true,
      title: name,
      page: 1,
    });
    expect(choose).toHaveBeenCalledTimes(1);
  });

  it.each([
    [".env", ".env_01"],
    ["archive.tar.gz", "archive.tar_01.gz"],
    ["📂".repeat(251) + ".txt", "📂".repeat(248) + "_01.txt"],
  ])("preserves the extension and the title limit for %s", async (title, copy) => {
    driver.getItems.mockResolvedValue(page([{ ...target, title }]));
    choose.mockResolvedValue("copy");
    const lookup = createUploadLookup(driver, undefined, [title]);
    await expect(lookup(title, signal, choose)).resolves.toEqual({
      filename: copy,
    });
  });

  it("shares the listing and avoids other names in the batch", async () => {
    driver.getItems.mockResolvedValue(page([target]));
    choose.mockResolvedValue("copy");
    const other = "budget_01.txt";
    const lookup = createUploadLookup(driver, undefined, [name, other]);
    await expect(lookup(name, signal, choose)).resolves.toEqual({
      filename: "budget_02.txt",
    });
    await expect(lookup(other, signal, choose)).resolves.toEqual({
      filename: other,
    });
    expect(driver.getItems).toHaveBeenCalledTimes(1);
  });

  it("cancels only the current file", async () => {
    driver.getChildren.mockResolvedValue(page([target]));
    choose.mockResolvedValue("cancel");
    const lookup = createUploadLookup(driver, "folder", [name, "next"]);
    await expect(lookup(name, signal, choose)).resolves.toBeUndefined();
    await expect(lookup("next", signal, choose)).resolves.toEqual({
      filename: "next",
    });
  });

  it("stops a cancelled search before opening the dialog", async () => {
    const controller = new AbortController();
    driver.getChildren.mockResolvedValue(page([target], true));
    const lookup = createUploadLookup(driver, "folder", [name]);
    const result = lookup(name, controller.signal, choose);
    controller.abort();
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
    expect(choose).not.toHaveBeenCalled();
    expect(driver.getChildren).toHaveBeenCalledTimes(1);
  });
});
