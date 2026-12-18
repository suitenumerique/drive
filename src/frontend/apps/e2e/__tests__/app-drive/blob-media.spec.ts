import test, { expect } from "@playwright/test";

import { clearDb, login, runFixture } from "./utils-common";
import { clickToMyFiles } from "./utils-navigate";

const API_BASE = "http://localhost:8071/api/v1.0";

test("File attached to a blob is served by the media proxy", async ({
  page,
}) => {
  await clearDb();
  await runFixture("e2e_fixture_blob");
  await login(page, "drive@example.com");

  await page.goto("/");
  await clickToMyFiles(page);

  await page.getByRole("cell", { name: "Blob image", exact: true }).dblclick();
  const image = page.locator(".image-viewer img.image-viewer__image");
  await expect(image).toBeVisible({ timeout: 10000 });
  await expect
    .poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth))
    .toBeGreaterThan(0);

  const itemsResponse = await page.request.get(`${API_BASE}/items/?type=file`);
  const items = (await itemsResponse.json()).results;
  const item = items.find(
    (result: { title: string }) => result.title === "Blob image",
  );
  expect(item.url_preview).toContain(`/media/preview/item/${item.id}/blob/`);
  expect(item.url).toContain(`/media/item/${item.id}/blob/`);

  // The object has no image type in the storage: the type comes from the item.
  const preview = await page.request.get(item.url_preview);
  expect(preview.status()).toBe(200);
  expect(preview.headers()["content-type"]).toBe("image/png");

  const download = await page.request.get(item.url);
  expect(download.status()).toBe(200);
  expect(download.headers()["content-type"]).toBe("image/png");
  expect(download.headers()["content-disposition"]).toBe("attachment");
});
