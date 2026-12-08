import { useTranslation } from "react-i18next";
import { useEffect, useRef, useState } from "react";
import { Item } from "../drivers/types";
import { Button, Spinner } from "@gouvfr-lasuite/ui-components";
import { ClientMessageType, SDKRelayManager } from "./SdkRelayManager";
import { SdkQuickShareModal } from "./SdkQuickShareModal";
import { needsShareChoice } from "./quickShare";

export const PickerFooter = ({
  token,
  selectedItems,
  recipients,
  skipShareModal,
}: {
  token: string;
  selectedItems: Item[];
  recipients: string[];
  skipShareModal: boolean;
}) => {
  const { t } = useTranslation();

  const [waitForClosing, setWaitForClosing] = useState(false);
  const [isShareModalOpen, setIsShareModalOpen] = useState(false);
  const hasSentItemsSelected = useRef(false);

  const onChoose = async () => {
    // Never change the sharing of the items behind the user's back: ask how to
    // share them, unless anyone can already open them or the consumer app
    // downloads them on behalf of the user.
    if (!skipShareModal && needsShareChoice(selectedItems)) {
      setIsShareModalOpen(true);
      return;
    }
    await sendItems();
  };

  const sendItems = async () => {
    await SDKRelayManager.registerEvent(token, {
      type: ClientMessageType.ITEMS_SELECTED,
      data: {
        items: selectedItems,
      },
    });
    hasSentItemsSelected.current = true;
    setWaitForClosing(true);
    window.close();
  };

  const onCancel = async () => {
    await SDKRelayManager.registerEvent(token, {
      type: ClientMessageType.CANCEL,
      data: {},
    });
    setWaitForClosing(true);
    window.close();
  };

  useEffect(() => {
    window.addEventListener("beforeunload", function () {
      // We don't want to send a cancel event if the user has already selected items.
      if (hasSentItemsSelected.current) {
        return;
      }
      // The window is closing: a regular request would be dropped with the
      // page, and the consumer app would wait for the picker forever.
      SDKRelayManager.registerEvent(
        token,
        { type: ClientMessageType.CANCEL, data: {} },
        { keepalive: true },
      );
    });
  }, []);

  return (
    <div className="sdk__explorer__footer">
      <div className="sdk__explorer__footer__caption">
        {t("sdk.explorer.picker_label", {
          count: selectedItems.length,
        })}
      </div>
      <div className="sdk__explorer__footer__actions">
        <Button
          variant="tertiary"
          onClick={onCancel}
          disabled={waitForClosing}
          icon={waitForClosing ? <Spinner size="sm" /> : undefined}
        >
          {t("sdk.explorer.cancel")}
        </Button>
        <Button
          onClick={onChoose}
          disabled={waitForClosing || selectedItems.length === 0}
          icon={waitForClosing ? <Spinner size="sm" /> : undefined}
        >
          {t("sdk.explorer.choose")}
        </Button>
      </div>
      {isShareModalOpen && (
        <SdkQuickShareModal
          isOpen
          onClose={() => setIsShareModalOpen(false)}
          items={selectedItems}
          recipients={recipients}
          onAdd={sendItems}
        />
      )}
    </div>
  );
};
