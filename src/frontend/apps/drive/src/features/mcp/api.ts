import { fetchAPI } from "@/features/api/fetchApi";

export type McpGrantMode = "read" | "read_write";

export type OAuthClient = {
  client_id: string;
  name: string;
  origin: "manual" | "dcr" | "cimd";
  // Domain that published the client's metadata document, null when nothing proves it.
  verified_domain: string | null;
};

export type ConsentRequest = {
  id: string;
  client: OAuthClient;
  // Domain the user goes back to, which receives the authorization.
  redirect_domain: string;
  status: "pending" | "approved" | "denied";
  expires_at: string;
  requires_resources: boolean;
};

export type SharedFolder = {
  item: string;
  mode: McpGrantMode;
};

export type ConnectedApplication = {
  id: string;
  client: OAuthClient;
  created_at: string;
  last_used_at: string | null;
  expires_at: string;
  resources: { id: string; title: string; mode: McpGrantMode }[];
};

export const getConsentRequest = async (
  requestId: string,
): Promise<ConsentRequest> => {
  const response = await fetchAPI(`oauth/consent-requests/${requestId}/`);
  return response.json();
};

/**
 * Records the user's decision and returns the URL to send the browser back to
 * the AI client, with an authorization code or an access_denied error.
 */
export const answerConsentRequest = async (
  requestId: string,
  decision: "allow" | "deny",
  resources: SharedFolder[] = [],
): Promise<string> => {
  const response = await fetchAPI(`oauth/consent-requests/${requestId}/`, {
    method: "POST",
    body: JSON.stringify({ decision, resources }),
  });
  const data = await response.json();
  return data.redirect_to;
};

export const getConnectedApplications = async (): Promise<
  ConnectedApplication[]
> => {
  const response = await fetchAPI("oauth/consents/");
  return response.json();
};

export const updateConnectedApplication = async (
  consentId: string,
  resources: SharedFolder[],
): Promise<ConnectedApplication> => {
  const response = await fetchAPI(`oauth/consents/${consentId}/`, {
    method: "PATCH",
    body: JSON.stringify({ resources }),
  });
  return response.json();
};

export const revokeConnectedApplication = async (
  consentId: string,
): Promise<void> => {
  await fetchAPI(`oauth/consents/${consentId}/`, { method: "DELETE" });
};
