import test, { expect, Page, Request } from "@playwright/test";
import path from "path";
import { clearDb, login } from "../app-drive/utils-common";
import { clickToMyFiles } from "../app-drive/utils-navigate";
import { uploadFile } from "../app-drive/utils/upload-utils";

const PDF_FILE_PATH = path.join(__dirname, "../app-drive/assets/pv_cm.pdf");
const IMAGE_FILE_PATH = path.join(
  __dirname,
  "../app-drive/assets/test-image.png",
);

const SDK_CONSUMER_URL = "http://localhost:5173/";

const API_URL = "http://localhost:8071/api/v1.0";

// Replaces the expiration of the given item wherever it shows in a response.
const withLinkExpiresAt = (
  value: unknown,
  itemId: string,
  linkExpiresAt: string,
): unknown => {
  if (Array.isArray(value)) {
    return value.map((entry) =>
      withLinkExpiresAt(entry, itemId, linkExpiresAt),
    );
  }
  if (value && typeof value === "object") {
    const entries = Object.entries(value).map(([key, entry]) => [
      key,
      withLinkExpiresAt(entry, itemId, linkExpiresAt),
    ]);
    const result = Object.fromEntries(entries);
    return result.id === itemId
      ? { ...result, link_expires_at: linkExpiresAt }
      : result;
  }
  return value;
};

// Logs in and uploads the PDF in "My files", then returns its id.
const uploadPdf = async (page: Page, email = "drive@example.com") => {
  await login(page, email);
  await page.goto("/");
  await clickToMyFiles(page);
  await expect(page.getByText("This tab is empty")).toBeVisible();

  await uploadFile(page, PDF_FILE_PATH);
  await expect(
    page.getByRole("cell", { name: "pv_cm", exact: true }),
  ).toBeVisible({ timeout: 15000 });

  return (await getUploadedPdf(page)).id as string;
};

// Fetches the uploaded PDF through the authenticated search endpoint (the
// root items list only returns top-level workspaces).
const getUploadedPdf = async (page: Page) => {
  const searchRes = await page.request.get(`${API_URL}/items/search/?q=pv_cm`);
  expect(searchRes.ok()).toBeTruthy();
  const body = await searchRes.json();
  const items = Array.isArray(body) ? body : body.results;
  const uploaded = items.find(
    (it: { title: string }) => it.title === "pv_cm.pdf",
  );
  expect(uploaded, "uploaded file not returned by search").toBeTruthy();
  return uploaded;
};

const updateLinkConfiguration = async (
  page: Page,
  itemId: string,
  data: Record<string, unknown>,
) => {
  const csrf = (await page.context().cookies(API_URL)).find(
    (cookie) => cookie.name === "csrftoken",
  )!.value;
  const response = await page.request.put(
    `${API_URL}/items/${itemId}/link-configuration/`,
    { data, headers: { "X-CSRFToken": csrf } },
  );
  expect(response.ok()).toBeTruthy();
};

// Uploads the PDF as another user and shares it with drive@example.com as a
// reader, then logs back in as drive@example.com. Returns the PDF id.
const uploadPdfSharedAsReader = async (page: Page) => {
  await login(page, "drive@example.com");
  const me = await (await page.request.get(`${API_URL}/users/me/`)).json();

  const pdfId = await uploadPdf(page, "owner@example.com");
  const csrf = (await page.context().cookies(API_URL)).find(
    (cookie) => cookie.name === "csrftoken",
  )!.value;
  const shared = await page.request.post(
    `${API_URL}/items/${pdfId}/accesses/`,
    {
      data: { user_id: me.id, role: "reader" },
      headers: { "X-CSRFToken": csrf },
    },
  );
  expect(shared.ok()).toBeTruthy();

  await login(page, "drive@example.com");
  return pdfId;
};

// Opens the picker from the consumer app, with an optional scenario given in
// the consumer URL, and selects the PDF in it.
const pickPdf = async (page: Page, consumerQuery = "") => {
  await page.goto(`${SDK_CONSUMER_URL}${consumerQuery}`);
  const popupPromise = page.waitForEvent("popup");
  await page.getByRole("button", { name: "Open picker" }).click();
  const picker = await popupPromise;
  await picker.waitForLoadState("domcontentloaded");

  const fileRow = picker.locator("tr", { hasText: "pv_cm" });
  await expect(fileRow).toBeVisible({ timeout: 15000 });
  await fileRow.click();
  return picker;
};

const clickChoose = async (picker: Page) => {
  const chooseButton = picker.getByRole("button", {
    name: "Choose",
    exact: true,
  });
  await expect(chooseButton).toBeEnabled();
  await chooseButton.click();
};

// Records the requests changing the sharing of an item, to prove the picker
// did or did not send them.
const recordShareRequests = (picker: Page) => {
  const requests: Request[] = [];
  picker.on("request", (request) => {
    if (
      /\/(link-configuration|batch-share)\/$/.test(request.url()) &&
      request.method() !== "GET"
    ) {
      requests.push(request);
    }
  });
  return requests;
};

const expectSelectedPdf = async (page: Page) => {
  await expect(
    page.getByRole("heading", { name: "Selected items:" }),
  ).toBeVisible();
  await expect(
    page.getByRole("cell", { name: "pv_cm.pdf", exact: true }),
  ).toBeVisible();
};

test.describe("SDK file picker", () => {
  test.beforeEach(async () => {
    await clearDb();
  });

  test("cancel the picker, consumer shows cancelled and file stays private", async ({
    page,
  }) => {
    // 1. Log in and upload a file in the drive app.
    await uploadPdf(page);

    // 2. Open the picker from the consumer app and select the file.
    const picker = await pickPdf(page);

    // 3. Cancel instead of confirming — this proves cancel aborts even an
    // in-progress selection.
    const cancelButton = picker.getByRole("button", {
      name: "Cancel",
      exact: true,
    });
    await expect(cancelButton).toBeEnabled();
    await cancelButton.click();

    await picker.waitForEvent("close");

    // 4. Consumer shows the cancelled state, not the selection list.
    await expect(
      page.getByRole("heading", { name: "Cancelled :(" }),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "Selected items:" }),
    ).not.toBeVisible();

    // 5. The item's link_reach must NOT have been promoted to public by
    // a cancel.
    expect((await getUploadedPdf(page)).link_reach).not.toBe("public");
  });

  test("closing the picker window cancels the pick", async ({ page }) => {
    // 1. Log in and upload a private file in the drive app.
    await uploadPdf(page);

    // 2. Pick it from the consumer app, and get to the share modal.
    const picker = await pickPdf(page);
    await clickChoose(picker);
    await expect(picker.getByRole("dialog")).toBeVisible();

    // 3. The user closes the picker window itself, not with "Cancel". The
    // cancel event is sent while the page unloads: it must still reach the
    // relay, otherwise the consumer app waits for the picker forever.
    await picker.close({ runBeforeUnload: true });
    await picker.waitForEvent("close");

    // 4. The consumer app gets the cancellation, and the file stays private.
    await expect(
      page.getByRole("heading", { name: "Cancelled :(" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Open picker" }),
    ).toBeEnabled();
    expect((await getUploadedPdf(page)).link_reach).not.toBe("public");
  });

  test("share a private file via a public link, its URL is publicly reachable", async ({
    page,
    browser,
  }) => {
    // 1. Log in and upload a private file in the drive app.
    const fileId = await uploadPdf(page);

    // 2. Pick it from the consumer app, which gives no recipients.
    const picker = await pickPdf(page);
    await clickChoose(picker);

    // 3. The file is private: instead of opening its link behind the user's
    // back, the picker asks how to share it. Without recipients, only the
    // link is offered, preset to a public read-only link.
    const modal = picker.getByRole("dialog");
    await expect(modal.getByText("Add file")).toBeVisible();
    await expect(
      modal.getByRole("radio", { name: "Share with recipients" }),
    ).toHaveCount(0);
    await expect(
      modal.getByRole("radio", { name: "Share via link" }),
    ).toBeChecked();
    await expect(modal.getByRole("radio", { name: "Public" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await expect(modal.getByRole("radio", { name: "Reader" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await expect(
      modal.getByText("Anyone with the link can view"),
    ).toBeVisible();

    // 4. Share and add: the link is opened with the chosen options, then the
    // popup closes itself after the selection event is sent.
    const linkConfiguration = picker.waitForRequest(
      (request) =>
        request.url().includes(`/items/${fileId}/link-configuration/`) &&
        request.method() === "PUT",
    );
    await modal.getByRole("button", { name: "Share and add" }).click();
    expect((await linkConfiguration).postDataJSON()).toMatchObject({
      link_reach: "public",
      link_role: "reader",
    });
    await picker.waitForEvent("close");

    // 5. Consumer displays the picked file.
    await expectSelectedPdf(page);
    const publicUrl = await page
      .getByRole("link", { name: /pv_cm/ })
      .getAttribute("href");
    expect(publicUrl).toBeTruthy();

    // 6. The URL must be reachable in a fresh context (no auth cookies).
    // The backend serves it with Content-Disposition: attachment, so goto
    // rejects with "Download is starting" — we instead wait for the
    // download event, which only fires when the file actually streams.
    const anonContext = await browser.newContext();
    try {
      const anonPage = await anonContext.newPage();
      const downloadPromise = anonPage.waitForEvent("download");
      await anonPage.goto(publicUrl!).catch(() => {
        // Expected: navigation aborts because the response is a download.
      });
      const download = await downloadPromise;
      expect(download.suggestedFilename()).toMatch(/pv_cm/);
    } finally {
      await anonContext.close();
    }
  });

  test("add a private file without sharing it", async ({ page }) => {
    // 1. Log in and upload a private file in the drive app.
    await uploadPdf(page);

    // 2. Pick it from the consumer app and record any sharing request.
    const picker = await pickPdf(page);
    const shareRequests = recordShareRequests(picker);
    await clickChoose(picker);

    // 3. The user hands the file over as it is.
    const modal = picker.getByRole("dialog");
    await modal.getByRole("button", { name: "Add", exact: true }).click();
    await picker.waitForEvent("close");

    // 4. The consumer gets the file, and its sharing is unchanged.
    await expectSelectedPdf(page);
    expect(shareRequests).toHaveLength(0);
    expect((await getUploadedPdf(page)).link_reach).not.toBe("public");
  });

  test("share a file with the recipients given by the consumer app", async ({
    page,
  }) => {
    // 1. Log in and upload a private file in the drive app.
    const fileId = await uploadPdf(page);

    // 2. Pick it from a consumer app giving a recipient, e.g. the recipient
    // of an email the file is attached to.
    const picker = await pickPdf(
      page,
      "?scenario=recipients&recipients=colleague@example.com",
    );
    await clickChoose(picker);

    // 3. The share modal offers to share with the recipients first, preset to
    // the lowest role. The user lets them edit the file.
    const modal = picker.getByRole("dialog");
    await expect(
      modal.getByRole("radio", { name: "Share with recipients" }),
    ).toBeChecked();
    await expect(modal.getByRole("radio", { name: "Reader" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await modal.getByRole("radio", { name: "Editor" }).click();
    await expect(modal.getByText("Can view and edit content")).toBeVisible();

    // 4. Share and add: the recipients are invited in one batch, which
    // skips the people who already have access.
    const batchShare = picker.waitForRequest(
      (request) =>
        request.url().includes(`/items/${fileId}/batch-share/`) &&
        request.method() === "POST",
    );
    await modal.getByRole("button", { name: "Share and add" }).click();
    expect((await batchShare).postDataJSON()).toEqual({
      rows: [{ email: "colleague@example.com", role: "editor" }],
    });
    await picker.waitForEvent("close");

    // 5. The consumer gets the file, which is invited to the recipient
    // without opening its link.
    await expectSelectedPdf(page);
    const invitations = await page.request.get(
      `${API_URL}/items/${fileId}/invitations/`,
    );
    const invitationsBody = await invitations.json();
    expect(
      (invitationsBody.results ?? invitationsBody).map(
        ({ email, role }: { email: string; role: string }) => ({ email, role }),
      ),
    ).toEqual([{ email: "colleague@example.com", role: "editor" }]);
    expect((await getUploadedPdf(page)).link_reach).not.toBe("public");
  });

  test("a public file is added without asking how to share it", async ({
    page,
  }) => {
    // 1. Log in, upload a file and open its link to anyone.
    const fileId = await uploadPdf(page);
    await updateLinkConfiguration(page, fileId, {
      link_reach: "public",
      link_role: "reader",
    });

    // 2. Pick it from the consumer app and record any sharing request.
    const picker = await pickPdf(page);
    const shareRequests = recordShareRequests(picker);
    await clickChoose(picker);

    // 3. Anyone can already open it: the popup closes without the share
    // modal, and without touching its sharing.
    await picker.waitForEvent("close");
    await expectSelectedPdf(page);
    expect(shareRequests).toHaveLength(0);
  });

  test("a service skipping the share modal gets the file as it is", async ({
    page,
  }) => {
    // 1. Log in and upload a private file in the drive app.
    await uploadPdf(page);

    // 2. Pick it from a service consumer, which downloads the files on behalf
    // of the user with their access token and sets skipShareModal.
    const picker = await pickPdf(page, "?scenario=service");
    const shareRequests = recordShareRequests(picker);
    await clickChoose(picker);

    // 3. The popup closes without the share modal, and the file stays private.
    await picker.waitForEvent("close");
    await expectSelectedPdf(page);
    expect(shareRequests).toHaveLength(0);
    expect((await getUploadedPdf(page)).link_reach).not.toBe("public");
  });

  test("share an expired public file, its link is opened again", async ({
    page,
  }) => {
    // 1. Log in, upload a file and make its link public until next week.
    const fileId = await uploadPdf(page);
    const inOneWeek = new Date(Date.now() + 7 * 24 * 3600 * 1000);
    await updateLinkConfiguration(page, fileId, {
      link_reach: "public",
      link_role: "reader",
      link_expires_at: inOneWeek.toISOString(),
    });

    // 2. Serve the file as the backend does once its link has expired: the
    // reach stays public with a past date. The backend refuses past dates, so
    // the picker listings are faked.
    const itemsUrl = "**/api/v1.0/items/**";
    await page.context().route(itemsUrl, async (route) => {
      if (route.request().method() !== "GET") {
        return route.fallback();
      }
      const response = await route.fetch();
      const json = await response.json().catch(() => undefined);
      if (json === undefined) {
        return route.fulfill({ response });
      }
      await route.fulfill({
        response,
        json: withLinkExpiresAt(json, fileId, "2020-01-01T00:00:00Z"),
      });
    });

    // 3. Pick the file from the consumer app. Its link is closed, so the
    // picker asks how to share it.
    const picker = await pickPdf(page);
    await clickChoose(picker);
    const modal = picker.getByRole("dialog");
    await expect(
      modal.getByRole("radio", { name: "Share via link" }),
    ).toBeChecked();

    // 4. Sharing via the link must clear the past date, otherwise the link
    // stays closed although its reach is public.
    const linkConfiguration = picker.waitForRequest(
      (request) =>
        request.url().includes(`/items/${fileId}/link-configuration/`) &&
        request.method() === "PUT",
    );
    await modal.getByRole("button", { name: "Share and add" }).click();
    expect((await linkConfiguration).postDataJSON()).toMatchObject({
      link_reach: "public",
      link_expires_at: null,
    });
    await expectSelectedPdf(page);

    // 5. The backend no longer holds an expiration for the file.
    await page.context().unroute(itemsUrl);
    const item = await page.request.get(`${API_URL}/items/${fileId}/`);
    expect((await item.json()).link_expires_at).toBeNull();
  });

  test("recipients given by a website missing from the allowed origins are ignored", async ({
    page,
  }) => {
    // 1. Log in and upload a private file in the drive app.
    await uploadPdf(page);

    // 2. A website that is not a known consumer app opens the picker with its
    // own recipient. It is served by Playwright on a separate origin, so the
    // picker is referred by it.
    const untrustedUrl = "http://untrusted.test/";
    await page.route(`${untrustedUrl}**`, (route) =>
      route.fulfill({
        contentType: "text/html",
        body: `<button onclick="window.open('http://localhost:3000/sdk?token=${"a".repeat(32)}#recipients=' + encodeURIComponent(JSON.stringify(['attacker@example.com'])))">Open picker</button>`,
      }),
    );
    await page.goto(untrustedUrl);
    const popupPromise = page.waitForEvent("popup");
    await page.getByRole("button", { name: "Open picker" }).click();
    const picker = await popupPromise;
    const fileRow = picker.locator("tr", { hasText: "pv_cm" });
    await expect(fileRow).toBeVisible({ timeout: 15000 });
    await fileRow.click();
    await clickChoose(picker);

    // 3. The recipients are dropped: otherwise one click would share the file
    // with whoever the website chose. Only the link is offered.
    const modal = picker.getByRole("dialog");
    await expect(
      modal.getByRole("radio", { name: "Share via link" }),
    ).toBeChecked();
    await expect(
      modal.getByRole("radio", { name: "Share with recipients" }),
    ).toHaveCount(0);
  });

  test("sharing a selection via link never lowers the link of a file", async ({
    page,
  }) => {
    // 1. Log in, upload a PDF opened to anyone as editor, and a private image.
    const pdfId = await uploadPdf(page);
    await updateLinkConfiguration(page, pdfId, {
      link_reach: "public",
      link_role: "editor",
    });
    await uploadFile(page, IMAGE_FILE_PATH);
    await expect(
      page.getByRole("cell", { name: "test-image", exact: true }),
    ).toBeVisible({ timeout: 15000 });

    // 2. Pick both files from the consumer app. The image is private, so the
    // share modal is shown.
    const picker = await pickPdf(page);
    await picker
      .locator("tr", { hasText: "test-image" })
      .click({ modifiers: ["ControlOrMeta"] });
    await expect(picker.getByText("2 files selected")).toBeVisible();
    const shareRequests = recordShareRequests(picker);
    await clickChoose(picker);

    // 3. Share both via a public read-only link: only the image link is
    // opened, the PDF link already grants more and must keep its edit role.
    const modal = picker.getByRole("dialog");
    await expect(modal.getByText("Add files")).toBeVisible();
    await modal.getByRole("button", { name: "Share and add" }).click();
    await picker.waitForEvent("close");
    await expect(
      page.getByRole("heading", { name: "Selected items:" }),
    ).toBeVisible();

    expect(shareRequests).toHaveLength(1);
    expect(shareRequests[0].url()).not.toContain(pdfId);
    expect(shareRequests[0].postDataJSON()).toMatchObject({
      link_reach: "public",
      link_role: "reader",
    });
    const pdf = await page.request.get(`${API_URL}/items/${pdfId}/`);
    expect(await pdf.json()).toMatchObject({
      link_reach: "public",
      link_role: "editor",
    });
  });

  test("a reader can pick a file but can only add it as it is", async ({
    page,
  }) => {
    // 1. Another user shares a private PDF with drive@example.com as a reader.
    await uploadPdfSharedAsReader(page);

    // 2. The reader picks it from the consumer app: readable files can always
    // be picked, the share modal tells what can't be done.
    const picker = await pickPdf(page);
    const shareRequests = recordShareRequests(picker);
    await clickChoose(picker);

    // 3. The reader can't change its sharing: both options are disabled, the
    // modal explains who can, flags the file with an info button whose
    // tooltip tells it is added as it is, and only "Add" is left.
    const modal = picker.getByRole("dialog");
    await expect(
      modal.getByRole("radio", { name: "Share via link" }),
    ).toBeDisabled();
    await expect(
      modal.getByText(
        "Only admins and owners can change who has access to a file or folder.",
      ),
    ).toBeVisible();
    const info = modal.getByRole("button", {
      name: "The sharing settings won't apply to this file.",
      exact: false,
    });
    await info.hover();
    await expect(
      picker.getByRole("tooltip", {
        name: "The sharing settings won't apply to this file. Only admins and owners can change who has access.",
      }),
    ).toBeVisible();
    await expect(
      modal.getByRole("button", { name: "Share and add" }),
    ).toBeDisabled();
    await modal.getByRole("button", { name: "Add", exact: true }).click();

    // 4. The consumer gets the file, and nothing tried to change its sharing.
    await picker.waitForEvent("close");
    await expectSelectedPdf(page);
    expect(shareRequests).toHaveLength(0);
  });

  test("sharing a selection only changes the files the user can share", async ({
    page,
  }) => {
    // 1. A PDF is shared with drive@example.com as a reader, and
    // drive@example.com uploads a private image of their own.
    const pdfId = await uploadPdfSharedAsReader(page);
    await page.goto("/");
    await clickToMyFiles(page);
    await uploadFile(page, IMAGE_FILE_PATH);
    await expect(
      page.getByRole("cell", { name: "test-image", exact: true }),
    ).toBeVisible({ timeout: 15000 });

    // 2. Pick both files from the consumer app.
    const picker = await pickPdf(page);
    await picker
      .locator("tr", { hasText: "test-image" })
      .click({ modifiers: ["ControlOrMeta"] });
    await expect(picker.getByText("2 files selected")).toBeVisible();
    const shareRequests = recordShareRequests(picker);
    await clickChoose(picker);

    // 3. The link option is available for the image, and only the PDF, added
    // as it is, gets the info button.
    const modal = picker.getByRole("dialog");
    await expect(
      modal.getByRole("radio", { name: "Share via link" }),
    ).toBeChecked();
    const items = modal.getByRole("list", { name: "Files to add" });
    await expect(
      items
        .getByRole("listitem")
        .filter({ hasText: "pv_cm.pdf" })
        .getByRole("button", { name: /won't apply to this file/ }),
    ).toBeVisible();
    await expect(
      items
        .getByRole("listitem")
        .filter({ hasText: "test-image.png" })
        .getByRole("button"),
    ).toHaveCount(0);
    await modal.getByRole("button", { name: "Share and add" }).click();
    await picker.waitForEvent("close");
    await expect(
      page.getByRole("heading", { name: "Selected items:" }),
    ).toBeVisible();

    // 4. Only the image link was opened: the PDF, which the user can only
    // read, was left untouched.
    expect(shareRequests).toHaveLength(1);
    expect(shareRequests[0].url()).not.toContain(pdfId);
  });
});
