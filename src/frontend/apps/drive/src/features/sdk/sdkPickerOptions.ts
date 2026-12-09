/**
 * Options given by the consumer app to `openPicker`. They travel in the URL
 * fragment of the popup, so they never reach the server logs, and are kept in
 * the session storage of the popup to survive the login redirection.
 */
export type SdkPickerOptions = {
  recipients: string[];
  skipShareModal: boolean;
};

const TOKEN_KEY = "sdk_token";
const OPTIONS_KEY = "sdk_picker_options";

// Keep in sync with BATCH_SHARE_MAX_ROWS of the batch share endpoint.
export const MAX_RECIPIENTS = 100;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const DEFAULT_SDK_PICKER_OPTIONS: SdkPickerOptions = {
  recipients: [],
  skipShareModal: false,
};

const parseRecipients = (value: string | null): string[] => {
  if (!value) {
    return [];
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(value);
  } catch {
    return [];
  }
  if (!Array.isArray(parsed)) {
    return [];
  }
  const emails = parsed
    .filter((email): email is string => typeof email === "string")
    .map((email) => email.trim().toLowerCase())
    .filter((email) => EMAIL_PATTERN.test(email));
  return [...new Set(emails)].slice(0, MAX_RECIPIENTS);
};

/**
 * Read the picker options from a URL fragment (URL encoded), either
 * `#recipients=["a@example.com"]` to offer to share with these people, or
 * `#skipShareModal=1` to hand the files over without changing their sharing.
 * Invalid values are dropped rather than failing the picker.
 *
 * Both options can't be combined: with skipShareModal nothing is shared, so
 * the recipients are dropped.
 *
 * Any website can open the picker: the recipients are only kept when the
 * opener is a trusted consumer app, otherwise a malicious page could get the
 * picked files shared with anyone. skipShareModal can only keep the sharing
 * of the files as it is, so it is safe from any opener.
 */
export const parseSdkPickerOptions = (
  hash: string,
  { trustRecipients }: { trustRecipients: boolean },
): SdkPickerOptions => {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const skipShareModal = params.get("skipShareModal") === "1";
  return {
    recipients:
      trustRecipients && !skipShareModal
        ? parseRecipients(params.get("recipients"))
        : [],
    skipShareModal,
  };
};

/**
 * The origin of the page that opened the picker, from the Referer of its
 * first load. The browser sets it: a page can hide it, never forge it.
 */
export const getOpenerOrigin = (referrer: string): string | null => {
  if (!referrer) {
    return null;
  }
  try {
    return new URL(referrer).origin;
  } catch {
    return null;
  }
};

/**
 * Store the token and the options of the picker session, read at the first
 * load of the picker for this token. Later loads, e.g. back from the login
 * redirection, come from another page and keep the stored options.
 */
export const storeSdkPickerSession = (
  token: string,
  hash: string,
  { referrer, allowedOrigins }: { referrer: string; allowedOrigins: string[] },
) => {
  if (sessionStorage.getItem(TOKEN_KEY) === token) {
    return;
  }
  sessionStorage.setItem(TOKEN_KEY, token);

  const openerOrigin = getOpenerOrigin(referrer);
  const trustRecipients =
    openerOrigin !== null && allowedOrigins.includes(openerOrigin);
  sessionStorage.setItem(
    OPTIONS_KEY,
    JSON.stringify(parseSdkPickerOptions(hash, { trustRecipients })),
  );
};

export const getSdkPickerToken = () => sessionStorage.getItem(TOKEN_KEY);

export const getSdkPickerOptions = (): SdkPickerOptions => {
  const value = sessionStorage.getItem(OPTIONS_KEY);
  if (!value) {
    return DEFAULT_SDK_PICKER_OPTIONS;
  }
  try {
    const options = JSON.parse(value);
    return {
      recipients: Array.isArray(options.recipients) ? options.recipients : [],
      skipShareModal: options.skipShareModal === true,
    };
  } catch {
    return DEFAULT_SDK_PICKER_OPTIONS;
  }
};
