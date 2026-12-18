import { fetchAPI } from "@/features/api/fetchApi";
import { ItemExport, ItemExportState } from "@/features/drivers/types";
import {
  addToast,
  ToasterItem,
} from "@/features/ui/components/toaster/Toaster";
import { useTranslation } from "react-i18next";

const POLL_INTERVAL_MS = 2000;
const POLL_TIMEOUT_MS = 10 * 60 * 1000;

const sleep = (ms: number) =>
  new Promise((resolve) => setTimeout(resolve, ms));

export const useExportItem = () => {
  const { t } = useTranslation();

  const showErrorToast = () => {
    addToast(
      <ToasterItem type="error">
        <span className="material-icons">error</span>
        <span>{t("explorer.item.actions.export_error")}</span>
      </ToasterItem>,
    );
  };

  const exportItem = async (itemId: string) => {
    try {
      const response = await fetchAPI(`items/${itemId}/export/`, {
        method: "POST",
      });
      let current = (await response.json()) as ItemExport;

      const deadline = Date.now() + POLL_TIMEOUT_MS;
      while (
        current.state !== ItemExportState.READY &&
        current.state !== ItemExportState.FAILED
      ) {
        if (Date.now() > deadline) {
          throw new Error("Export timed out");
        }
        await sleep(POLL_INTERVAL_MS);
        const statusResponse = await fetchAPI(
          `items/${itemId}/export/${current.id}/`,
        );
        current = (await statusResponse.json()) as ItemExport;
      }

      if (current.state !== ItemExportState.READY || !current.download_url) {
        showErrorToast();
        return;
      }
      window.location.href = current.download_url;
    } catch {
      showErrorToast();
    }
  };

  return { exportItem };
};
