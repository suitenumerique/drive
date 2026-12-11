import Head from "next/head";
import { useRouter } from "next/router";
import { useTranslation } from "react-i18next";

import { Auth } from "@/features/auth/Auth";
import { GlobalExplorerProvider } from "@/features/explorer/components/GlobalExplorerContext";
import { McpEnabledGuard } from "@/features/mcp/McpEnabledGuard";
import { McpConsent } from "@/features/mcp/components/McpConsent";

/**
 * Where /oauth/authorize sends a signed-in user: they pick the folders an AI
 * client may reach, then go back to the client.
 */
export default function McpConsentPage() {
  const { t } = useTranslation();
  const {
    query: { requestId },
  } = useRouter();

  if (typeof requestId !== "string") {
    return null;
  }

  return (
    <>
      <Head>
        <meta name="robots" content="noindex" />
        <title>{`${t("mcp.consent.page_title")} - Drive`}</title>
      </Head>
      <McpConsent requestId={requestId} />
    </>
  );
}

McpConsentPage.getLayout = (page: React.ReactElement) => (
  <McpEnabledGuard>
    <Auth>
      <GlobalExplorerProvider displayMode="sdk" itemId="" onNavigate={() => {}}>
        {page}
      </GlobalExplorerProvider>
    </Auth>
  </McpEnabledGuard>
);
