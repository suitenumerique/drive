import { DEFAULT_CONFIG } from "@/Config";

export type ConfigType = typeof DEFAULT_CONFIG;

export interface Recipient {
  email: string;
}

interface ShareModalOptions {
  /**
   * People the consumer app is about to send the picked items to. When given,
   * the picker offers to share the items with them before handing them over.
   */
  recipients?: Recipient[];
  skipShareModal?: false;
}

interface SkipShareModalOptions {
  /**
   * Hand the picked items over without asking the user how to share them and
   * without changing their permissions. Meant for services that download the
   * items on behalf of the user with their access token. Nothing is shared,
   * so it can't be combined with recipients.
   */
  skipShareModal?: true;
  recipients?: never;
}

export type PickerConfig = ConfigType &
  (ShareModalOptions | SkipShareModalOptions);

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
  data: any;
}

export interface Item {
  id: string;
  size: number;
  title: string;
  type: "file";
  url_permalink: string;
  url_preview: string;
  url: string;
}
