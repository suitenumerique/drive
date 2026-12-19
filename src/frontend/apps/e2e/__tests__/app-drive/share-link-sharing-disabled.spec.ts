import { Page, expect, test } from "@playwright/test";
import { clearDb, login } from "./utils-common";
import { createFolderInCurrentFolder } from "./utils-item";
import { clickToMyFiles, navigateToFolder } from "./utils-navigate";
import {
  closeShareModal,
  openShareModal,
  selectLinkReach,
} from "./utils/share-utils";

// The flag is read on every config request, so a test can flip it.
const mockConfig = async (page: Page, flags: { allowLinkSharing: boolean }) => {
  await page.route("**/api/v1.0/config/", async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    json.ALLOW_LINK_SHARING = flags.allowLinkSharing;
    await route.fulfill({ response, json });
  });
};

const reachButton = (page: Page) =>
  page.getByTestId("share-link-reach-dropdown-button");

const goToNewFolder = async (page: Page, folderName: string) => {
  await page.goto("/");
  await clickToMyFiles(page);
  await createFolderInCurrentFolder(page, folderName);
  await navigateToFolder(page, folderName, ["My files", folderName]);
};

test.describe("Share modal with link sharing disabled", () => {
  test("the link settings are hidden", async ({ page }) => {
    await clearDb();
    await mockConfig(page, { allowLinkSharing: false });
    await login(page, "drive@example.com");
    await goToNewFolder(page, "No link");

    const shareModal = await openShareModal(page);
    await expect(shareModal.getByTestId("members-list")).toBeVisible();
    await expect(reachButton(page)).toHaveCount(0);
  });

  test("a link opened beforehand can still be closed", async ({ page }) => {
    const flags = { allowLinkSharing: true };
    await clearDb();
    await mockConfig(page, flags);
    await login(page, "drive@example.com");
    await goToNewFolder(page, "Open link");

    await openShareModal(page);
    await selectLinkReach(page, "Connected");
    await closeShareModal(page);

    flags.allowLinkSharing = false;
    await page.reload();

    // 1. The settings of the open link are still shown.
    let shareModal = await openShareModal(page);
    await expect(shareModal.getByTestId("members-list")).toBeVisible();
    await expect(reachButton(page)).toBeVisible();

    // 2. Closing the link sends the restricted reach and hides the settings.
    const closeRequest = page.waitForRequest(
      (request) =>
        request.url().includes("/link-configuration/") &&
        request.method() === "PUT",
    );
    await selectLinkReach(page, "Private");
    expect((await closeRequest).postDataJSON()).toMatchObject({
      link_reach: "restricted",
    });
    await expect(reachButton(page)).toHaveCount(0);

    // 3. The link stays closed, and so do its settings.
    await page.reload();
    shareModal = await openShareModal(page);
    await expect(shareModal.getByTestId("members-list")).toBeVisible();
    await expect(reachButton(page)).toHaveCount(0);
  });
});
