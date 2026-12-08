import { Page, expect, test } from "@playwright/test";
import path from "path";
import { clearDb, login } from "./utils-common";
import { createFolderInCurrentFolder } from "./utils-item";
import { clickToMyFiles, navigateToFolder } from "./utils-navigate";
import {
  expectUserInMembersList,
  getShareModal,
  openShareModal,
} from "./utils/share-utils";

const CONTACTS_CSV = path.join(__dirname, "assets/share-contacts.csv");

const mockConfig = async (
  page: Page,
  allowShareImportFile: boolean,
  overrides: Record<string, unknown> = {},
) => {
  await page.route("**/api/v1.0/config/", async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    json.ALLOW_SHARE_IMPORT_FILE = allowShareImportFile;
    Object.assign(json, overrides);
    await route.fulfill({ response, json });
  });
};

const csvFile = (content: string) => ({
  name: "contacts.csv",
  mimeType: "text/csv",
  buffer: Buffer.from(content),
});

const getImportModal = (page: Page) => {
  return page
    .locator(".c__modal")
    .filter({ has: page.locator(".c__share__import__modal") });
};

const openImportModal = async (page: Page) => {
  const shareModal = await openShareModal(page);
  await shareModal
    .getByRole("button", { name: "More actions", exact: true })
    .click();
  await page.getByRole("menuitem", { name: "Import contacts" }).click();
  const importModal = getImportModal(page);
  await expect(importModal).toBeVisible();
  return importModal;
};

const goToNewFolder = async (page: Page, folderName: string) => {
  await page.goto("/");
  await clickToMyFiles(page);
  await createFolderInCurrentFolder(page, folderName);
  await navigateToFolder(page, folderName, ["My files", folderName]);
};

test.describe("Share modal contacts import", () => {
  test("the import entry is hidden when the feature is disabled", async ({
    page,
  }) => {
    await clearDb();
    await mockConfig(page, false);
    await login(page, "drive@example.com");
    await goToNewFolder(page, "Import disabled");

    const shareModal = await openShareModal(page);
    await expect(shareModal.getByTestId("members-list")).toBeVisible();
    const moreActions = shareModal.getByRole("button", {
      name: "More actions",
      exact: true,
    });
    if (await moreActions.isVisible()) {
      await moreActions.click();
      await expect(page.getByRole("menu")).toBeVisible();
    }
    await expect(
      page.getByRole("menuitem", { name: "Import contacts" }),
    ).toHaveCount(0);
  });

  test("importing a file shares with users and invites unknown emails", async ({
    page,
    request,
  }) => {
    await clearDb();
    // Make sure the webkit user exists so its row creates an access
    // while the unknown email creates an invitation.
    await request.post("http://localhost:8071/api/v1.0/e2e/user-auth/", {
      data: { email: "user@webkit.test" },
    });
    await mockConfig(page, true);
    await login(page, "drive@example.com");
    await goToNewFolder(page, "Import contacts folder");

    const importModal = await openImportModal(page);
    await importModal.locator('input[type="file"]').setInputFiles(CONTACTS_CSV);
    await expect(
      importModal.getByText("2 rows ready to be imported."),
    ).toBeVisible();
    await importModal
      .getByRole("button", { name: "Import", exact: true })
      .click();

    await expect(importModal).toBeHidden();
    await expectUserInMembersList(page, "user@webkit.test", "Editor");
    const shareModal = await getShareModal(page);
    await expect(shareModal.getByTestId("invitations-list")).toContainText(
      "imported@example.com",
    );
  });

  test("dragging a file over the import modal does not trigger the explorer upload toast", async ({
    page,
  }) => {
    await clearDb();
    await mockConfig(page, true);
    await login(page, "drive@example.com");
    await goToNewFolder(page, "Import drag folder");

    const importModal = await openImportModal(page);
    const dropzone = importModal.locator(".c__file-uploader__dropzone");
    const dataTransfer = await page.evaluateHandle(() => {
      const dt = new DataTransfer();
      dt.items.add(
        new File(["email,role"], "contacts.csv", { type: "text/csv" }),
      );
      return dt;
    });

    await dropzone.dispatchEvent("dragenter", { dataTransfer });
    await dropzone.dispatchEvent("dragover", { dataTransfer });

    // The import dropzone reacts to the drag, proving the events flowed...
    await expect(
      importModal.locator(".c__file-uploader__dropzone--dragging"),
    ).toBeVisible();
    // ...but the explorer upload toast behind the modal must stay hidden.
    await expect(
      page.getByText("Drop your files here to transfer them in", {
        exact: false,
      }),
    ).toBeHidden();
  });

  test("a failed import shows the backend error inside the import modal", async ({
    page,
  }) => {
    await clearDb();
    await mockConfig(page, true);
    await page.route("**/batch-share/", async (route) => {
      await route.fulfill({
        status: 400,
        json: {
          type: "validation_error",
          errors: [
            {
              attr: "rows",
              code: "invalid",
              detail: "This import is not valid.",
            },
          ],
        },
      });
    });
    await login(page, "drive@example.com");
    await goToNewFolder(page, "Import error folder");

    const importModal = await openImportModal(page);
    await importModal.locator('input[type="file"]').setInputFiles(CONTACTS_CSV);
    await importModal
      .getByRole("button", { name: "Import", exact: true })
      .click();

    await expect(
      importModal.getByText("This import is not valid."),
    ).toBeVisible();
    await expect(importModal).toBeVisible();

    // Removing the selected file clears the previous error
    await importModal.getByText("Delete", { exact: true }).first().click();
    await expect(
      importModal.getByText("This import is not valid."),
    ).toBeHidden();
  });

  test("a file over the configured max rows is rejected before any request", async ({
    page,
  }) => {
    // 1. Lower the max rows to 1 through the config: the 2-row contacts file
    // is then over the limit. Any batch share request is recorded, to prove
    // the limit is enforced by the frontend, before the backend is reached.
    await clearDb();
    await mockConfig(page, true, { SHARE_IMPORT_FILE_MAX_ROWS: 1 });
    const batchShareRequests: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/batch-share/")) {
        batchShareRequests.push(request.url());
      }
    });
    await login(page, "drive@example.com");
    await goToNewFolder(page, "Import max rows folder");

    // 2. Select the file: the modal shows the configured limit, not the
    // ui-kit default of 100 rows, and the import cannot be started.
    const importModal = await openImportModal(page);
    await importModal.locator('input[type="file"]').setInputFiles(CONTACTS_CSV);
    await expect(
      importModal.getByText("The file exceeds the maximum of 1 rows."),
    ).toBeVisible();
    await expect(
      importModal.getByRole("button", { name: "Import", exact: true }),
    ).toBeDisabled();
    expect(batchShareRequests).toHaveLength(0);
  });

  test("translated role names are imported with their role value", async ({
    page,
    request,
  }) => {
    // 1. Make sure the webkit user exists so its row creates an access while
    // the unknown email creates an invitation.
    await clearDb();
    await request.post("http://localhost:8071/api/v1.0/e2e/user-auth/", {
      data: { email: "user@webkit.test" },
    });
    await mockConfig(page, true);
    await login(page, "drive@example.com");
    await goToNewFolder(page, "Import translated roles folder");

    // 2. Import a file using the French role names users see in the UI, with
    // a different case and surrounding spaces. The backend only accepts role
    // values, so the request is listened to check that they were converted.
    const importModal = await openImportModal(page);
    await importModal
      .locator('input[type="file"]')
      .setInputFiles(
        csvFile("user@webkit.test; Éditeur \nimported@example.com;LECTEUR\n"),
      );
    await expect(
      importModal.getByText("2 rows ready to be imported."),
    ).toBeVisible();
    const batchShareRequest = page.waitForRequest("**/batch-share/");
    await importModal
      .getByRole("button", { name: "Import", exact: true })
      .click();
    expect((await batchShareRequest).postDataJSON()).toEqual({
      rows: [
        { email: "user@webkit.test", role: "editor" },
        { email: "imported@example.com", role: "reader" },
      ],
    });

    // 3. The import succeeds with the converted roles.
    await expect(importModal).toBeHidden();
    await expectUserInMembersList(page, "user@webkit.test", "Editor");
    const shareModal = await getShareModal(page);
    await expect(shareModal.getByTestId("invitations-list")).toContainText(
      "imported@example.com",
    );
  });
});
