import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  answerConsentRequest,
  getConnectedApplications,
  getConsentRequest,
  revokeConnectedApplication,
  SharedFolder,
} from "./api";

export const KEY_CONSENT_REQUEST = "mcp-consent-request";
export const KEY_CONNECTED_APPLICATIONS = "mcp-connected-applications";

/**
 * The pending authorization request shown on the consent page. It opts out of
 * the global error toast: an expired or answered request has its own message.
 */
export const useConsentRequest = (requestId?: string) =>
  useQuery({
    queryKey: [KEY_CONSENT_REQUEST, requestId],
    queryFn: () => getConsentRequest(requestId!),
    enabled: typeof requestId === "string",
    meta: { noGlobalError: true },
    retry: false,
  });

export const useAnswerConsentRequest = (requestId: string) =>
  useMutation({
    mutationFn: ({
      decision,
      resources,
    }: {
      decision: "allow" | "deny";
      resources?: SharedFolder[];
    }) => answerConsentRequest(requestId, decision, resources),
    onSuccess: (redirectTo) => {
      // Back to the AI client, which exchanges the code for its tokens.
      window.location.assign(redirectTo);
    },
  });

export const useConnectedApplications = () =>
  useQuery({
    queryKey: [KEY_CONNECTED_APPLICATIONS],
    queryFn: getConnectedApplications,
  });

export const useRevokeConnectedApplication = () => {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: revokeConnectedApplication,
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: [KEY_CONNECTED_APPLICATIONS] }),
  });
};
