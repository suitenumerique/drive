import test, { expect } from "@playwright/test";
import { clearDb, login, runFixture } from "./utils-common";
import { clickToMyFiles, navigateToFolder } from "./utils-navigate";
import { createFolderInCurrentFolder } from "./utils-item";
import {
  expectRowItem,
  expectRowItemIsNotVisible,
} from "./utils-embedded-grid";
import {
  closeShareModal,
  openShareModal,
  selectLinkReach,
} from "./utils/share-utils";
import { setupPosthogEventCapture } from "./utils/posthog-utils";

test("Filter items by file type category", async ({ page }) => {
  await clearDb();

  await runFixture("e2e_fixture_filters");
  await login(page, "drive@example.com");

  await page.goto("/");
  await clickToMyFiles(page);
  await expectRowItem(page, "Quarterly report");

  const filtersBar = page.locator(".explorer__filters");

  await filtersBar.getByRole("button", { name: /^Type/ }).click();
  await page.getByRole("option", { name: "PDF" }).click();

  await expectRowItem(page, "Filters folder");
  await expectRowItem(page, "Quarterly report");
  await expectRowItem(page, "Shared report");
  await expectRowItemIsNotVisible(page, "Holiday photo");

  await filtersBar.getByRole("button", { name: /^Type/ }).click();
  await page.getByRole("option", { name: "Image" }).click();

  await expectRowItem(page, "Filters folder");
  await expectRowItem(page, "Holiday photo");
  await expectRowItemIsNotVisible(page, "Quarterly report");

  await filtersBar.getByRole("button", { name: /^Type/ }).click();
  await page.getByRole("button", { name: "Reset the type filter" }).click();

  await expectRowItem(page, "Quarterly report");
  await expectRowItem(page, "Holiday photo");
});

test("Filter items by shared contact", async ({ page }) => {
  await login(page, "drive@example.com");

  await page.goto("/");
  await clickToMyFiles(page);
  await expectRowItem(page, "Quarterly report");

  const filtersBar = page.locator(".explorer__filters");

  // Frequent contacts are suggested without typing anything.
  await filtersBar.getByRole("button", { name: /^Shared with/ }).click();
  await page.getByRole("option", { name: /Alice Doe/ }).click();

  await expectRowItem(page, "Shared report");
  await expectRowItemIsNotVisible(page, "Quarterly report");
  await expectRowItemIsNotVisible(page, "Filters folder");

  await filtersBar.getByRole("button", { name: /^Shared with/ }).click();
  await page
    .getByRole("button", { name: 'Reset the "Shared with" filter' })
    .click();

  await expectRowItem(page, "Quarterly report");
  await expectRowItem(page, "Filters folder");
});

test("Filter items by modification date", async ({ page }) => {
  await login(page, "drive@example.com");

  await page.goto("/");
  await clickToMyFiles(page);
  await expectRowItem(page, "Old report");

  const filtersBar = page.locator(".explorer__filters");

  await filtersBar.getByRole("button", { name: /^Modified/ }).click();
  await page.getByRole("option", { name: "Today" }).click();

  await expectRowItem(page, "Quarterly report");
  await expectRowItemIsNotVisible(page, "Old report");

  await filtersBar.getByRole("button", { name: /^Modified/ }).click();
  await page.getByRole("button", { name: "Reset the modified filter" }).click();

  await expectRowItem(page, "Old report");
});

test("Filter items by modification date custom", async ({ page }) => {
  await login(page, "drive@example.com");

  await page.goto("/");
  await clickToMyFiles(page);
  await expectRowItem(page, "Old report");

  const filtersBar = page.locator(".explorer__filters");

  await filtersBar.getByRole("button", { name: /^Modified/ }).click();

  // Before picking a range, the option shows its default "Custom" label.
  await expect(page.getByRole("option", { name: "Custom" })).toBeVisible();
  await page.getByRole("option", { name: "Custom" }).click();

  // Compute the day labels and the expected ISO bounds from the browser clock so
  // they match the calendar's locale (en-US) and timezone. The calendar opens on
  // the current month.
  const dates = await page.evaluate(() => {
    const format = (date: Date) =>
      new Intl.DateTimeFormat("en-US", {
        weekday: "long",
        year: "numeric",
        month: "long",
        day: "numeric",
      }).format(date);
    const pad = (value: number) => String(value).padStart(2, "0");
    const toISODate = (date: Date) =>
      `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
    const today = new Date();
    const firstOfMonth = new Date(today.getFullYear(), today.getMonth(), 1);
    return {
      firstOfMonthLabel: format(firstOfMonth),
      todayLabel: format(today),
      firstOfMonthISO: toISODate(firstOfMonth),
      todayISO: toISODate(today),
    };
  });

  // Select a range from the first of the current month up to today. This keeps
  // the items modified today and drops "Old report" (modified 60 days ago).
  const calendar = page.locator(".c__calendar");
  await calendar.getByRole("button", { name: dates.firstOfMonthLabel }).click();
  await calendar.getByRole("button", { name: dates.todayLabel }).click();
  await calendar.getByRole("button", { name: "OK" }).click();

  await expectRowItem(page, "Quarterly report");
  await expectRowItemIsNotVisible(page, "Old report");

  // After picking, the option label reflects the selected range bounds.
  const rangeLabel = `${dates.firstOfMonthISO} - ${dates.todayISO}`;
  await filtersBar.getByRole("button", { name: /^Modified/ }).click();
  await expect(page.getByRole("option", { name: rangeLabel })).toBeVisible();
  await expect(page.getByRole("option", { name: "Custom" })).not.toBeVisible();

  await page.getByRole("button", { name: "Reset the modified filter" }).click();

  await expectRowItem(page, "Old report");

  // The reset button keeps the panel open; the option falls back to its
  // default "Custom" label.
  await expect(page.getByRole("option", { name: "Custom" })).toBeVisible();
  await expect(
    page.getByRole("option", { name: rangeLabel }),
  ).not.toBeVisible();
});

test("Filter items by source app", async ({ page }) => {
  // 1. Open My files: the fixture holds uploaded files and items created by the
  // Migrator ("e2e-migrator" client, mapped to the migrator app in common.e2e).
  // PostHog is faked to check the filter_applied events.
  const { expectEventSentWithProps } = await setupPosthogEventCapture(page);
  await login(page, "drive@example.com");

  await page.goto("/");
  await clickToMyFiles(page);
  await expectRowItem(page, "Migrated budget");
  await expectRowItem(page, "Quarterly report");

  const filtersBar = page.locator(".explorer__filters");

  // 2. Only the apps of ITEM_SOURCE_APPS mapped to a client on this instance
  // are offered, with their label and icon: the built-in logo of the Migrator,
  // and the image of the URL given for Acme (common.e2e).
  await filtersBar.getByRole("button", { name: /^App/ }).click();
  const migratorOption = page.getByRole("option", { name: "Migrator" });
  const acmeOption = page.getByRole("option", { name: "Acme" });
  await expect(migratorOption).toBeVisible();
  await expect(migratorOption.locator("svg")).toBeVisible();
  await expect(acmeOption).toBeVisible();
  await expect(acmeOption.locator("img")).toHaveAttribute(
    "src",
    "/assets/favicon.png",
  );
  await expect(page.getByRole("option", { name: "Meet" })).toHaveCount(0);
  await expect(page.getByRole("option", { name: "Docs" })).toHaveCount(0);

  // 3. Selecting the Migrator keeps the files and folders it created, and hides
  // the uploaded files and the folder the user created.
  await page.getByRole("option", { name: "Migrator" }).click();

  await expectRowItem(page, "Migrated budget");
  await expectRowItem(page, "Migrated archive");
  await expectRowItemIsNotVisible(page, "Filters folder");
  await expectRowItemIsNotVisible(page, "Quarterly report");
  await expectRowItemIsNotVisible(page, "Holiday photo");
  await expectEventSentWithProps("filter_applied", {
    filter: "source_app",
    value: "migrator",
    context: "explorer",
  });

  // 4. Resetting the filter lists the other files and folders again.
  await filtersBar.getByRole("button", { name: /^App/ }).click();
  await page.getByRole("button", { name: "Reset the app filter" }).click();

  await expectRowItem(page, "Quarterly report");
  await expectRowItem(page, "Filters folder");
  await expectRowItem(page, "Migrated budget");

  // 5. Clearing the filter is tracked too, with an empty value.
  await expectEventSentWithProps("filter_applied", {
    filter: "source_app",
    value: null,
    context: "explorer",
  });
});

test("Filter search results by source app", async ({ page }) => {
  // 1. Open the search modal on the filters fixture, with PostHog faked to
  // check the filter_applied event.
  const { expectEventSentWithProps } = await setupPosthogEventCapture(page);
  await login(page, "drive@example.com");

  await page.goto("/");
  await page.getByRole("button", { name: "Search" }).click();

  // 2. Selecting the Migrator, without any keyword, lists everything it created:
  // the folder and both files, the nested one included.
  await page.getByRole("button", { name: "App" }).click();
  await page.getByRole("option", { name: "Migrator" }).click();

  // Results are named after the item then its location, hence the anchored names.
  const searchItems = page.getByTestId("search-item");
  await expect(searchItems).toHaveCount(3);
  await expectEventSentWithProps("filter_applied", {
    filter: "source_app",
    value: "migrator",
    context: "search",
  });
  await expect(
    page.getByRole("option", { name: /^Migrated archive/ }),
  ).toBeVisible();
  await expect(
    page.getByRole("option", { name: /^Migrated notes/ }),
  ).toBeVisible();
  await expect(
    page.getByRole("option", { name: /^Migrated budget/ }),
  ).toBeVisible();

  // 3. The filter combines with the keyword.
  await page
    .getByRole("combobox", { name: "Quick search input" })
    .fill("budget");
  await expect(searchItems).toHaveCount(1);
  await expect(
    page.getByRole("option", { name: /^Migrated budget/ }),
  ).toBeVisible();
});

test("Search ignores a response made stale by a filter reset", async ({
  page,
}) => {
  // 1. Load the filters fixture, whose Migrator items the search would return,
  // and open the search modal. Search requests are held until released, so the
  // filter can be reset while one is still running.
  await clearDb();
  await runFixture("e2e_fixture_filters");
  await login(page, "drive@example.com");
  await page.goto("/");

  let releaseSearch = () => {};
  const searchReleased = new Promise<void>((resolve) => {
    releaseSearch = resolve;
  });
  let heldSearches = 0;
  await page.route(/\/api\/v1\.0\/items\/search\//, async (route) => {
    heldSearches += 1;
    await searchReleased;
    await route.continue();
  });

  await page.getByRole("button", { name: "Search" }).click();
  const searchModal = page.locator(".explorer__search__modal");

  // 2. Selecting the Migrator, without any keyword, starts a search: it is held.
  await searchModal.getByRole("button", { name: /^App/ }).click();
  await page.getByRole("option", { name: "Migrator" }).click();
  await expect.poll(() => heldSearches).toBe(1);

  // 3. Resetting the filter leaves no keyword and no filter: the results are
  // cleared without any new request.
  await searchModal.getByRole("button", { name: /^App/ }).click();
  await page.getByRole("button", { name: "Reset the app filter" }).click();

  // 4. The Migrator response then arrives, with its items. It must not bring
  // them back with no filter selected. The short wait lets a wrong render
  // happen, since the count is already 0 before the response.
  const staleResponse = page.waitForResponse(/\/api\/v1\.0\/items\/search\//);
  releaseSearch();
  const staleResults = await (await staleResponse).json();
  expect(staleResults.results.length).toBeGreaterThan(0);
  await page.waitForTimeout(500);
  await expect(page.getByTestId("search-item")).toHaveCount(0);
  expect(heldSearches).toBe(1);
});

test("Public folder — anonymous visitor sees filters without the contact filter", async ({
  page,
  browser,
}) => {
  await clearDb();
  await login(page, "drive@example.com");

  await page.goto("/");
  await clickToMyFiles(page);

  await createFolderInCurrentFolder(page, "Public folder");
  await navigateToFolder(page, "Public folder", ["My files", "Public folder"]);
  await openShareModal(page);
  await selectLinkReach(page, "Public");
  await closeShareModal(page);
  const folderUrl = page.url();

  const anonContext = await browser.newContext();
  const anonPage = await anonContext.newPage();
  await anonPage.goto(folderUrl);

  const filtersBar = anonPage.locator(".explorer__filters");
  await expect(filtersBar.getByRole("button", { name: /^Type/ })).toBeVisible();
  await expect(
    filtersBar.getByRole("button", { name: /^Modified/ }),
  ).toBeVisible();
  // The contact filter requires authentication: its contacts request would
  // get a 401 and redirect the anonymous visitor to the 401 page.
  await expect(
    filtersBar.getByRole("button", { name: /^Shared with/ }),
  ).not.toBeVisible();
  expect(anonPage.url()).toBe(folderUrl);

  await anonContext.close();
});
