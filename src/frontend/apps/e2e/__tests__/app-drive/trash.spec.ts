import test, { expect, Page } from "@playwright/test";
import { clearDb, login } from "./utils-common";
import {
  createFolderInCurrentFolder,
  createFileFromTemplate,
} from "./utils-item";
import { clickToMyFiles, clickToTrash } from "./utils-navigate";
import {
  clickOnRowItemActions,
  expectRowItem,
  expectRowItemIsNotVisible,
  getRowItem,
} from "./utils-embedded-grid";

test("Right panel opened in my-files is hidden when navigating to trash", async ({
  page,
}) => {
  await clearDb();
  await login(page, "drive@example.com");
  await page.goto("/");
  await clickToMyFiles(page);

  const folderName = "Folder for right panel test";
  await createFolderInCurrentFolder(page, folderName);

  // Open the right panel from "my files"
  await clickOnRowItemActions(page, folderName, "Info");
  await expect(page.getByTestId("right-panel")).toBeVisible();

  // Navigate to trash — the panel must be hidden there
  await clickToTrash(page);
  await expect(page.getByTestId("right-panel")).not.toBeVisible();

  // Navigate back to my files — the panel should be visible again
  await clickToMyFiles(page);
  await expect(page.getByTestId("right-panel")).toBeVisible();
});

// Deleting an item first fetches its deletion info, then sends the DELETE.
// Wait for the DELETE before leaving the page: opening the trash too early
// cancels the deletion and the trash is loaded empty.
const deleteItem = async (page: Page, itemName: string) => {
  const deleted = page.waitForResponse(
    (response) =>
      /\/items\/[^/]+\/$/.test(new URL(response.url()).pathname) &&
      response.request().method() === "DELETE",
  );
  await clickOnRowItemActions(page, itemName, "Delete");
  expect((await deleted).ok()).toBeTruthy();
};

test("View info action is absent from the context menu in trash", async ({
  page,
}) => {
  await clearDb();
  await login(page, "drive@example.com");
  await page.goto("/");
  await clickToMyFiles(page);

  const folderName = "Folder for view info test";
  await createFolderInCurrentFolder(page, folderName);
  await deleteItem(page, folderName);

  await clickToTrash(page);
  const row = await getRowItem(page, folderName);
  await row.click({ button: "right" });
  await expect(page.getByRole("menu")).toBeVisible();
  await expect(
    page.getByRole("menuitem", { name: "Information" }),
  ).not.toBeVisible();
});

test("Checks that hard deleting an item from the trash refreshes the list", async ({
  page,
}) => {
  await clearDb();
  await login(page, "drive@example.com");
  await page.goto("/");
  await clickToMyFiles(page);

  const folderName = "Folder to hard delete";
  await createFolderInCurrentFolder(page, folderName);
  await deleteItem(page, folderName);

  await clickToTrash(page);
  await expectRowItem(page, folderName);

  // Trash actions cell uses a different button structure than the regular grid
  const row = await getRowItem(page, folderName);
  await row.getByRole("button").last().click();
  await page.getByRole("menuitem", { name: "Delete forever" }).click();
  await page.getByRole("button", { name: "Delete forever" }).click();

  await expectRowItemIsNotVisible(page, folderName);
});

test("Checks that hard deleting an item from the trash via the selection bar refreshes the list", async ({
  page,
}) => {
  await clearDb();
  await login(page, "drive@example.com");
  await page.goto("/");
  await clickToMyFiles(page);

  const folderName = "Folder to hard delete from bar";
  await createFolderInCurrentFolder(page, folderName);
  await deleteItem(page, folderName);

  await clickToTrash(page);
  await expectRowItem(page, folderName);

  // Click on the row to select the item and reveal the selection bar
  const row = await getRowItem(page, folderName);
  await row.click();
  await expect(page.getByText("1 item selected")).toBeVisible();

  // Click "Delete forever" from the selection bar
  await page
    .locator(".explorer__selection-bar")
    .getByRole("button", { name: "Delete forever" })
    .click();
  // Scope to the confirmation dialog, the selection bar button has the same name
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Delete forever" })
    .click();

  await expectRowItemIsNotVisible(page, folderName);
});

test("Checks that double-clicking a deleted folder in the trash shows a folder message", async ({
  page,
}) => {
  await clearDb();
  await login(page, "drive@example.com");
  await page.goto("/");
  await clickToMyFiles(page);

  const folderName = "Folder in trash";
  await createFolderInCurrentFolder(page, folderName);
  await deleteItem(page, folderName);

  await clickToTrash(page);
  const row = await getRowItem(page, folderName);
  await row
    .getByRole("button", { name: folderName })
    .first()
    .dblclick({ force: true });

  await expect(page.getByText("This folder is in the trash")).toBeVisible();
  await expect(
    page.getByText("To display this folder, you need to restore it first."),
  ).toBeVisible();

  // Dismiss the modal and verify we're still on the trash page
  await page.getByRole("button", { name: "Ok" }).click();
  expect(page.url()).toContain("/explorer/trash");
});

test("Checks that double-clicking a deleted file in the trash shows a file message", async ({
  page,
}) => {
  await clearDb();
  await login(page, "drive@example.com");
  await page.goto("/");
  await clickToMyFiles(page);

  const fileName = "File in trash";
  await createFileFromTemplate(page, fileName);
  await deleteItem(page, fileName);

  await clickToTrash(page);
  const row = await getRowItem(page, fileName);
  await row
    .getByRole("button", { name: fileName })
    .first()
    .dblclick({ force: true });

  await expect(page.getByText("This file is in the trash")).toBeVisible();
  await expect(
    page.getByText("To display this file, you need to restore it first."),
  ).toBeVisible();

  // Dismiss the modal and verify we're still on the trash page
  await page.getByRole("button", { name: "Ok" }).click();
  expect(page.url()).toContain("/explorer/trash");
});
