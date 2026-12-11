import Head from "next/head";
import { useTranslation } from "react-i18next";

import { getSimpleLayout } from "@/features/layouts/components/simple/SimpleLayout";
import { McpEnabledGuard } from "@/features/mcp/McpEnabledGuard";
import { ConnectedApplications } from "@/features/mcp/components/ConnectedApplications";

/**
 * The AI clients the user connected over MCP, reachable from the user menu
 * whatever the storage gauge shows.
 */
export default function ConnectedApplicationsPage() {
  const { t } = useTranslation();

  return (
    <>
      <Head>
        <meta name="robots" content="noindex" />
        <title>{`${t("mcp.applications.title")} - Drive`}</title>
      </Head>
      <div className="mcp-consent">
        <h1 className="mcp-consent__title">{t("mcp.applications.title")}</h1>
        <p className="mcp-consent__domain">{t("mcp.applications.description")}</p>
        <ConnectedApplications />
      </div>
    </>
  );
}

ConnectedApplicationsPage.getLayout = (page: React.ReactElement) => (
  <McpEnabledGuard>{getSimpleLayout(page)}</McpEnabledGuard>
);
