import {
  getOpenerOrigin,
  getSdkPickerOptions,
  getSdkPickerToken,
  MAX_RECIPIENTS,
  parseSdkPickerOptions,
  storeSdkPickerSession,
} from "../sdkPickerOptions";

const hashOf = (params: Record<string, string>) =>
  `#${new URLSearchParams(params).toString()}`;

// Jest runs in node, without the browser storage.
class MemoryStorage {
  private values = new Map<string, string>();
  getItem(key: string) {
    return this.values.get(key) ?? null;
  }
  setItem(key: string, value: string) {
    this.values.set(key, value);
  }
  clear() {
    this.values.clear();
  }
}
Object.defineProperty(globalThis, "sessionStorage", {
  value: new MemoryStorage(),
});

const TRUSTED = { trustRecipients: true };

describe("parseSdkPickerOptions", () => {
  it("returns the defaults without a fragment", () => {
    expect(parseSdkPickerOptions("", TRUSTED)).toEqual({
      recipients: [],
      skipShareModal: false,
    });
  });

  it("reads the recipients", () => {
    const hash = hashOf({
      recipients: JSON.stringify(["a@example.com", "b@example.com"]),
    });

    expect(parseSdkPickerOptions(hash, TRUSTED)).toEqual({
      recipients: ["a@example.com", "b@example.com"],
      skipShareModal: false,
    });
  });

  it("drops the recipients when skipShareModal is set", () => {
    // Nothing is shared without the share modal: there is nobody to share with.
    const hash = hashOf({
      recipients: JSON.stringify(["a@example.com"]),
      skipShareModal: "1",
    });

    expect(parseSdkPickerOptions(hash, TRUSTED)).toEqual({
      recipients: [],
      skipShareModal: true,
    });
  });

  it("normalizes, deduplicates and drops invalid emails", () => {
    const hash = hashOf({
      recipients: JSON.stringify([
        " A@Example.com ",
        "a@example.com",
        "not-an-email",
        42,
        null,
      ]),
    });

    expect(parseSdkPickerOptions(hash, TRUSTED).recipients).toEqual([
      "a@example.com",
    ]);
  });

  it("ignores recipients that are not a JSON list", () => {
    expect(
      parseSdkPickerOptions(hashOf({ recipients: "a@example.com" }), TRUSTED)
        .recipients,
    ).toEqual([]);
    expect(
      parseSdkPickerOptions(
        hashOf({ recipients: '{"email":"a@b.fr"}' }),
        TRUSTED,
      ).recipients,
    ).toEqual([]);
  });

  it("caps the recipients to the batch share limit", () => {
    const emails = Array.from(
      { length: MAX_RECIPIENTS + 5 },
      (_, index) => `user${index}@example.com`,
    );

    expect(
      parseSdkPickerOptions(
        hashOf({ recipients: JSON.stringify(emails) }),
        TRUSTED,
      ).recipients,
    ).toHaveLength(MAX_RECIPIENTS);
  });

  it("drops the recipients of an untrusted opener", () => {
    const hash = hashOf({
      recipients: JSON.stringify(["attacker@example.com"]),
    });

    expect(parseSdkPickerOptions(hash, { trustRecipients: false })).toEqual({
      recipients: [],
      skipShareModal: false,
    });
  });

  it("keeps skipShareModal whatever the opener", () => {
    // It can only keep the sharing of the files as it is.
    expect(
      parseSdkPickerOptions(hashOf({ skipShareModal: "1" }), {
        trustRecipients: false,
      }).skipShareModal,
    ).toBe(true);
  });

  it("only enables skipShareModal with 1", () => {
    expect(
      parseSdkPickerOptions(hashOf({ skipShareModal: "true" }), TRUSTED)
        .skipShareModal,
    ).toBe(false);
  });
});

describe("getOpenerOrigin", () => {
  it("reads the origin of the referrer", () => {
    expect(getOpenerOrigin("https://consumer.example.com/mail?id=1")).toBe(
      "https://consumer.example.com",
    );
  });

  it("is null without a valid referrer", () => {
    expect(getOpenerOrigin("")).toBeNull();
    expect(getOpenerOrigin("not a url")).toBeNull();
  });
});

describe("storeSdkPickerSession", () => {
  const hash = hashOf({ recipients: JSON.stringify(["a@example.com"]) });
  const trustedOpener = {
    referrer: "https://consumer.example.com/",
    allowedOrigins: ["https://consumer.example.com"],
  };

  beforeEach(() => {
    sessionStorage.clear();
  });

  it("stores the token and the options of a trusted opener", () => {
    storeSdkPickerSession("token1", hash, trustedOpener);

    expect(getSdkPickerToken()).toBe("token1");
    expect(getSdkPickerOptions()).toEqual({
      recipients: ["a@example.com"],
      skipShareModal: false,
    });
  });

  it("ignores the recipients of an opener missing from the allowed origins", () => {
    storeSdkPickerSession("token1", hash, {
      referrer: "https://attacker.example.com/",
      allowedOrigins: ["https://consumer.example.com"],
    });

    expect(getSdkPickerOptions()).toEqual({
      recipients: [],
      skipShareModal: false,
    });
  });

  it("ignores the recipients when the opener hides its origin", () => {
    storeSdkPickerSession("token1", hash, {
      referrer: "",
      allowedOrigins: ["https://consumer.example.com"],
    });

    expect(getSdkPickerOptions().recipients).toEqual([]);
  });

  it("keeps the options of the first load of a token", () => {
    storeSdkPickerSession("token1", hash, trustedOpener);
    // e.g. back from the login redirection, referred by the login page
    storeSdkPickerSession("token1", hash, {
      referrer: "https://login.example.com/",
      allowedOrigins: ["https://consumer.example.com"],
    });

    expect(getSdkPickerOptions()).toEqual({
      recipients: ["a@example.com"],
      skipShareModal: false,
    });
  });

  it("resets the options of a new session", () => {
    storeSdkPickerSession("token1", hash, trustedOpener);
    storeSdkPickerSession("token2", "", trustedOpener);

    expect(getSdkPickerToken()).toBe("token2");
    expect(getSdkPickerOptions()).toEqual({
      recipients: [],
      skipShareModal: false,
    });
  });

  it("falls back to the defaults on a corrupted storage", () => {
    sessionStorage.setItem("sdk_picker_options", "{not json");

    expect(getSdkPickerOptions()).toEqual({
      recipients: [],
      skipShareModal: false,
    });
  });
});
