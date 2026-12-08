import { fetchAPI } from "../api/fetchApi";

export enum ClientMessageType {
  // Picker.
  ITEMS_SELECTED = "ITEMS_SELECTED",
  CANCEL = "CANCEL",
  // Saver
  SAVER_READY = "SAVER_READY",
  SAVER_PAYLOAD = "SAVER_PAYLOAD",
  ITEM_SAVED = "ITEM_SAVED",
}

export interface SDKRelayEvent {
  type: string;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  data: any;
}

export class SDKRelayManager {
  /**
   * Send an event to the consumer app through the relay. With keepalive, the
   * request survives the page closing, e.g. to tell the consumer app that the
   * user closed the picker window.
   */
  static async registerEvent(
    token: string,
    event: SDKRelayEvent,
    { keepalive = false }: { keepalive?: boolean } = {},
  ) {
    return await fetchAPI(`sdk-relay/events/`, {
      method: "POST",
      keepalive,
      body: JSON.stringify({
        token,
        event,
      }),
    });
  }
}
