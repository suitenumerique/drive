import { getAppIconSource } from "../appIconSource";

describe("getAppIconSource", () => {
  it.each(["docs", "meet", "migrator"] as const)(
    "reads %s as a built-in icon",
    (name) => {
      expect(getAppIconSource(name)).toEqual({ type: "builtin", name });
    },
  );

  it.each([
    "https://acme.example/logo.svg",
    "http://acme.example/logo.png",
    "/assets/favicon.png",
    "//cdn.acme.example/logo.svg",
  ])("reads %s as an image URL", (url) => {
    expect(getAppIconSource(url)).toEqual({ type: "url", url });
  });

  it.each([
    [undefined],
    [null],
    [""],
    // Not a built-in name, and not a URL either: relative to the page, it
    // would break on nested routes.
    ["assets/favicon.png"],
    // Any other scheme is not an image URL.
    ["javascript:alert(1)"],
    ["data:image/svg+xml,<svg/>"],
    // Unknown names, including Object properties.
    ["visio"],
    ["Docs"],
    ["constructor"],
    ["toString"],
  ])("falls back to the generic icon for %p", (icon) => {
    expect(getAppIconSource(icon)).toEqual({ type: "generic" });
  });
});
