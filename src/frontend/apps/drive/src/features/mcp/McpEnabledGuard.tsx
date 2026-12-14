import ErrorPage from "next/error";
import { useConfig } from "@/features/config/ConfigProvider";

/**
 * Renders a 404 page instead of its children on instances that do not enable
 * the MCP server, so that nothing below mounts.
 */
export const McpEnabledGuard = ({
  children,
}: {
  children: React.ReactNode;
}) => {
  const { config } = useConfig();

  if (!config.MCP_ENABLED) {
    return <ErrorPage statusCode={404} />;
  }

  return <>{children}</>;
};
