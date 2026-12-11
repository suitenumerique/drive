import { useTranslation } from "react-i18next";
import { Button, Spinner } from "@gouvfr-lasuite/ui-components";

import { useConnectedApplications, useRevokeConnectedApplication } from "../hooks";

/**
 * The AI clients the user connected over MCP, the folders each one reaches,
 * and a way to cut their access.
 */
export const ConnectedApplications = () => {
  const { t, i18n } = useTranslation();
  const applications = useConnectedApplications();
  const revoke = useRevokeConnectedApplication();

  if (applications.isPending) {
    return <Spinner />;
  }

  const formatDate = (date: string | null) =>
    date ? new Date(date).toLocaleDateString(i18n.language) : t("mcp.applications.never");

  if (!applications.data?.length) {
    return <p className="mcp-applications__empty">{t("mcp.applications.empty")}</p>;
  }

  return (
    <ul className="mcp-applications">
      {applications.data.map((application) => (
        <li key={application.id} className="mcp-applications__item">
          <div className="mcp-applications__header">
            <div>
              <div className="mcp-applications__name">
                {application.client.name || application.client.client_id}
              </div>
              <div className="mcp-applications__meta">
                {t("mcp.applications.connected_on", {
                  date: formatDate(application.created_at),
                })}
                {" · "}
                {t("mcp.applications.last_used", {
                  date: formatDate(application.last_used_at),
                })}
              </div>
            </div>
            <Button
              variant="tertiary"
              disabled={revoke.isPending}
              onClick={() => revoke.mutate(application.id)}
            >
              {t("mcp.applications.revoke")}
            </Button>
          </div>
          <ul className="mcp-applications__folders">
            {application.resources.map((folder) => (
              <li key={folder.id}>
                {folder.title} · {t(`mcp.mode.${folder.mode}`)}
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );
};
