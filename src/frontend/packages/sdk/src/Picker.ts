import { DEFAULT_CONFIG } from "./Config";
import { ClientMessageType, Item, PickerConfig, SDKRelayEvent } from "./Types";
import { randomToken } from "./utils";

export interface PickerResult {
  type: "picked" | "cancelled";
  items?: Item[];
}

const DEBUG = import.meta.env.VITE_SDK_DEBUG === "True";

const log = (...args: any[]) => {
  if (DEBUG) {
    console.log(...args);
  }
};

/**
 * Build the URL of the picker popup. The picker options travel in the URL
 * fragment, which is never sent to the server, so the recipients' emails do
 * not end up in its logs.
 */
const getPickerUrl = (config: PickerConfig, token: string) => {
  const options = new URLSearchParams();
  if (config.skipShareModal) {
    // The items are handed over untouched: there is nothing to share with
    // recipients.
    options.set("skipShareModal", "1");
  } else {
    const emails = (config.recipients ?? []).map(
      (recipient) => recipient.email,
    );
    if (emails.length > 0) {
      options.set("recipients", JSON.stringify(emails));
    }
  }

  const fragment = options.toString();
  return `${config.url}?token=${token}${fragment ? `#${fragment}` : ""}`;
};

export const openPicker = async (
  customConfig?: Partial<PickerConfig>,
): Promise<PickerResult> => {
  const config: PickerConfig = { ...DEFAULT_CONFIG, ...customConfig };

  const token = randomToken();

  const popupWindow = window.open(
    getPickerUrl(config, token),
    "CreatePopupWindow",
    `popup=yes,status=no,location=no,toolbar=no,menubar=no,width=1000,height=600,left=100,top=100, resizable=yes,scrollbars=yes`,
  );

  if (popupWindow) {
    popupWindow.focus();
  } else {
    return {
      type: "cancelled",
    };
  }

  return new Promise((resolve) => {
    startPollingForEvent(config, token, (event) => {
      if (event?.type === ClientMessageType.ITEMS_SELECTED) {
        popupWindow?.close();
        resolve({
          type: "picked",
          items: event.data.items,
        });
      } else if (event?.type === ClientMessageType.CANCEL) {
        popupWindow?.close();
        resolve({
          type: "cancelled",
        });
      } else {
        console.error("Unexpected event", event);
        throw new Error("Unexpected event");
      }
    });

    // const { stop: stopWatchingForClosing } = watchForClosing(
    //   popupWindow,
    //   () => {
    //     log("Popup closed");
    //     stop();
    //     resolve({
    //       type: "cancelled",
    //     });
    //   }
    // );
  });
};

/*
 * This is not reliable in cases where the popup is redirected to a different domain.
 * In those cases, popupWindow.closed is true but the popup is still open.
 */
// const watchForClosing = (popupWindow: Window, onClosed: () => void) => {
//   let timeout: NodeJS.Timeout;
//   const check = () => {
//     if (popupWindow.closed) {
//       onClosed();
//       clearTimeout(timeout);
//     } else {
//       timeout = setTimeout(check, 100);
//     }
//   };

//   check();

//   return {
//     stop: () => {
//       log("Stop watching for closing");
//       clearTimeout(timeout);
//     },
//   };
// };

/**
 * Start polling for an event.
 * @param config - The config object.
 * @param token - The token to poll for.
 * @returns The event.
 */
const startPollingForEvent = (
  config: PickerConfig,
  token: string,
  onEvent: (event: SDKRelayEvent) => void,
) => {
  let interval: ReturnType<typeof setInterval>;

  const poll = async () => {
    const response = await fetch(`${config.apiUrl}/sdk-relay/events/${token}/`);
    const data = await response.json();
    log("Event", data);

    if (data?.type) {
      log("Event resolved", data);
      onEvent(data);
      return;
    }
    interval = setTimeout(poll, 500);
  };

  // Start polling
  poll();

  return {
    stop: () => {
      log("Stop polling");
      clearInterval(interval);
    },
  };
};
