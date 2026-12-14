import { useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";
import { Button, Radio } from "@gouvfr-lasuite/ui-components";

import { Item, ItemType } from "@/features/drivers/types";
import {
  EmbeddedExplorer,
  useEmbeddedExplorer,
} from "@/features/explorer/components/embedded-explorer/EmbeddedExplorer";
import { SpinnerPage } from "@/features/ui/components/spinner/SpinnerPage";

import { McpGrantMode } from "../api";
import { useAnswerConsentRequest, useConsentRequest } from "../hooks";

/** Only folders the user can open can be shared with an AI client. */
const canShareFolder = (item: Item) =>
  item.type === ItemType.FOLDER && Boolean(item.abilities?.retrieve);

/** Write mode is only offered where the user can write: no privilege escalation. */
const canShareInWriteMode = (item: Item) =>
  Boolean(item.abilities?.children_create);

export const McpConsent = ({ requestId }: { requestId: string }) => {
  const { t } = useTranslation();
  const request = useConsentRequest(requestId);
  const answer = useAnswerConsentRequest(requestId);
  const [modes, setModes] = useState<Record<string, McpGrantMode>>({});

  const explorer = useEmbeddedExplorer({
    isCompact: true,
    gridProps: {
      enableMetaKeySelection: true,
      disableItemDragAndDrop: true,
      gridActionsCell: () => <div />,
      displayMode: "sdk",
      canSelect: canShareFolder,
    },
  });
  const selectedFolders = useSyncExternalStore(
    explorer.selectionStore.subscribe,
    explorer.selectionStore.getSelectedItems,
    explorer.selectionStore.getSelectedItems,
  );

  if (request.isPending) {
    return <SpinnerPage />;
  }
  if (request.isError) {
    return (
      <div className="mcp-consent mcp-consent--error">
        <p>{t("mcp.consent.unavailable")}</p>
      </div>
    );
  }

  const { client, redirect_domain: redirectDomain } = request.data;
  const modeOf = (item: Item): McpGrantMode =>
    canShareInWriteMode(item) ? (modes[item.id] ?? "read") : "read";

  const allow = () =>
    answer.mutate({
      decision: "allow",
      resources: selectedFolders.map((item) => ({
        item: item.id,
        mode: modeOf(item),
      })),
    });
  const deny = () => answer.mutate({ decision: "deny" });

  return (
    <div className="mcp-consent">
      <h1 className="mcp-consent__title">
        {t("mcp.consent.title", { name: client.name || client.client_id })}
      </h1>
      <p
        className={
          client.verified_domain
            ? "mcp-consent__domain"
            : "mcp-consent__domain mcp-consent__domain--unverified"
        }
      >
        {client.verified_domain
          ? t("mcp.consent.verified_domain", { domain: client.verified_domain })
          : t("mcp.consent.unverified_domain", { domain: redirectDomain })}
      </p>
      <ul className="mcp-consent__rules">
        <li>{t("mcp.consent.rule_folders")}</li>
        <li>{t("mcp.consent.rule_rights")}</li>
        <li>{t("mcp.consent.rule_revoke")}</li>
      </ul>

      <h2 className="mcp-consent__subtitle">{t("mcp.consent.pick_folders")}</h2>
      <div className="mcp-consent__explorer">
        <EmbeddedExplorer {...explorer} />
      </div>

      <h2 className="mcp-consent__subtitle">
        {t("mcp.consent.selected", { count: selectedFolders.length })}
      </h2>
      <ul className="mcp-consent__selection">
        {selectedFolders.map((item) => (
          <li key={item.id} className="mcp-consent__folder">
            <span className="mcp-consent__folder-title">{item.title}</span>
            <div className="mcp-consent__modes">
              <Radio
                name={`mode-${item.id}`}
                label={t("mcp.mode.read")}
                checked={modeOf(item) === "read"}
                onChange={() => setModes({ ...modes, [item.id]: "read" })}
              />
              <Radio
                name={`mode-${item.id}`}
                label={t("mcp.mode.read_write")}
                checked={modeOf(item) === "read_write"}
                disabled={!canShareInWriteMode(item)}
                onChange={() =>
                  setModes({ ...modes, [item.id]: "read_write" })
                }
              />
            </div>
          </li>
        ))}
      </ul>

      <div className="mcp-consent__actions">
        <Button variant="tertiary" onClick={deny} disabled={answer.isPending}>
          {t("mcp.consent.deny")}
        </Button>
        <Button
          onClick={allow}
          disabled={selectedFolders.length === 0 || answer.isPending}
        >
          {t("mcp.consent.allow")}
        </Button>
      </div>
    </div>
  );
};
