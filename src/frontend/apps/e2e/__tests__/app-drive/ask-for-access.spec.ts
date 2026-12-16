import { expect } from "@playwright/test";
// Importing `MultiUserTest as test` as otherwise SonarCloud.io will complain about this file having no tests.
import {
  clearDb,
  login,
  MultiUserTest as test,
  UserFixture,
} from "./utils-common";
import { clickToMyFiles, navigateToFolder } from "./utils-navigate";
import { createFolderInCurrentFolder } from "./utils-item";
import { closeShareModal, openShareModal } from "./utils/share-utils";

const setup = async (userA: UserFixture, userB: UserFixture): Promise<string> => {
  await clearDb();
  await login(userA.page, "drive@example.com");
  await login(userB.page, "user@webkit.test");
  return createFolder(userA);
};

const openAccessRequestsModal = async (
  userA: UserFixture,
  userB: UserFixture,
  folderUrl: string,
) => {
  await requestAccessToFolder(userB, folderUrl);
  await userA.page.reload();
  const shareModal = await openShareModal(userA.page);
  await expect(shareModal.getByText("Access requests")).toBeVisible();
  return shareModal;
};

const createFolder = async (userA: UserFixture): Promise<string> => {
  // User A (owner) creates a folder.
  await userA.page.goto("/");
  await clickToMyFiles(userA.page);
  await createFolderInCurrentFolder(userA.page, "Some folder");
  await navigateToFolder(userA.page, "Some folder", [
    "My files",
    "Some folder",
  ]);
  return userA.page.url();
};

const requestAccessToFolder = async (userB: UserFixture, folderUrl: string) => {
  // User B visits the folder URL directly — gets redirected to /403.
  await userB.page.goto(folderUrl);
  await expect(userB.page).toHaveURL(/\/403/);

  const requestButton = userB.page.getByRole("button", {
    name: "Request access",
  });
  await expect(requestButton).toBeVisible();

  // Wait for the POST to complete before returning so the owner's subsequent
  // reload cannot race the submission.
  const responsePromise = userB.page.waitForResponse(
    (r) => r.url().includes("/ask-for-access/") && r.request().method() === "POST",
  );
  await requestButton.click();
  expect((await responsePromise).status()).toBe(201);
};

/**
 * Scenario 1: authenticated user visits a restricted folder URL → sees request
 * access button on the 403 page, clicks it, button becomes disabled. The owner
 * then opens the share modal and sees the pending request.
 */
test("authenticated user can request access from the 403 page and owner sees the pending request", async ({
  userA,
  userB,
}) => {
  const folderUrl = await setup(userA, userB);

  const shareModal = await openAccessRequestsModal(userA, userB, folderUrl);
  await expect(shareModal.getByText("user@webkit.test").first()).toBeVisible();

  await closeShareModal(userA.page);
});

/**
 * Scenario 2a: owner accepts a pending request → user B can now access the folder.
 */
test("owner can accept a pending access request and user can access the folder", async ({
  userA,
  userB,
}) => {
  const folderUrl = await setup(userA, userB);

  const shareModal = await openAccessRequestsModal(userA, userB, folderUrl);
  await shareModal.getByRole("button", { name: "Accept" }).click();

  // The "Access requests" section disappears once there are no more pending requests.
  await expect(shareModal.getByText("Access requests")).not.toBeVisible();
  await closeShareModal(userA.page);

  // User B can now navigate to the folder directly — no 403 anymore.
  await userB.page.goto(folderUrl);
  await expect(userB.page).toHaveURL(folderUrl);

  // User B opens the share modal and can see the members list with user A in it.
  const userBShareModal = await openShareModal(userB.page);
  const membersList = userBShareModal.getByTestId("members-list");
  await expect(membersList).toBeVisible();
  await expect(membersList.getByText("drive@example.com")).toBeVisible();
  await closeShareModal(userB.page);
});

/**
 * Scenario 2b: owner denies a pending request → user B still gets a 403.
 */
test("owner can deny a pending access request and user still gets a 403", async ({
  userA,
  userB,
}) => {
  const folderUrl = await setup(userA, userB);

  const shareModal = await openAccessRequestsModal(userA, userB, folderUrl);
  await shareModal.getByRole("button", { name: "Deny" }).click();

  // The "Access requests" section disappears once there are no more pending requests.
  await expect(shareModal.getByText("Access requests")).not.toBeVisible();
  await closeShareModal(userA.page);

  // User B visits the folder again — still gets a 403.
  await userB.page.goto(folderUrl);
  await expect(userB.page).toHaveURL(/\/403/);
});
