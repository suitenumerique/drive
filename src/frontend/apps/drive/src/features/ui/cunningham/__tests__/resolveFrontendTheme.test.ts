import { describe, expect, it } from "@jest/globals";

import {
  isGovernmentTheme,
  resolveFrontendTheme,
} from "../resolveFrontendTheme";

describe("resolveFrontendTheme", () => {
  it("uses the neutral gray theme when none is configured", () => {
    expect(resolveFrontendTheme(undefined)).toBe("default");
    expect(resolveFrontendTheme(null)).toBe("default");
    expect(resolveFrontendTheme("")).toBe("default");
  });

  it("keeps a theme chosen in the configuration", () => {
    expect(resolveFrontendTheme("dsfr-light")).toBe("dsfr-light");
    expect(resolveFrontendTheme("anct-light")).toBe("anct-light");
  });
});

describe("isGovernmentTheme", () => {
  it("recognizes the French State themes", () => {
    expect(isGovernmentTheme("dsfr-light")).toBe(true);
    expect(isGovernmentTheme("dsfr-dark")).toBe(true);
    expect(isGovernmentTheme("anct-light")).toBe(true);
    expect(isGovernmentTheme("anct-dark")).toBe(true);
  });

  it("leaves the neutral themes out", () => {
    expect(isGovernmentTheme("default")).toBe(false);
    expect(isGovernmentTheme("dark")).toBe(false);
    expect(isGovernmentTheme("custom-light")).toBe(false);
  });
});
