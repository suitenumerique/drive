import { definePreview, type Decorator } from "@storybook/nextjs-vite";
import addonMsw from "msw-storybook-addon";
import { setupWorker } from "msw/browser";
import { PropsWithChildren, useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  ContextMenuProvider,
  CunninghamProvider,
} from "@gouvfr-lasuite/ui-components";
import { useTranslation } from "react-i18next";

import "../src/styles/globals.scss";
import "../src/features/i18n/initI18n";
import { AuthContext } from "@/features/auth/Auth";
import { User } from "@/features/auth/types";
import { capitalizeRegion } from "@/features/i18n/utils";
import { ResponsiveDivs } from "@/features/ui/components/responsive/ResponsiveDivs";
import {
  DriveApiDataset,
  driveApiHandlers,
  setDriveApiDataset,
} from "./driveApi";

const USER = { id: "user-1", email: "camille@example.com" } as User;

// The providers the app sets up in _app.tsx and Auth.tsx, without their
// network calls: each story gets a fresh query cache, and its API calls are
// answered by the MSW handlers of the story.
const AppProviders = ({
  theme,
  locale,
  children,
}: PropsWithChildren<{ theme: string; locale: string }>) => {
  const { i18n } = useTranslation();
  const [queryClient] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: false } } }),
  );

  useEffect(() => {
    void i18n.changeLanguage(locale);
  }, [i18n, locale]);

  return (
    <QueryClientProvider client={queryClient}>
      <CunninghamProvider
        currentLocale={capitalizeRegion(i18n.language)}
        theme={theme}
      >
        <AuthContext.Provider value={{ user: USER }}>
          <ContextMenuProvider>{children}</ContextMenuProvider>
          <ResponsiveDivs />
        </AuthContext.Provider>
      </CunninghamProvider>
    </QueryClientProvider>
  );
};

const withAppProviders: Decorator = (Story, { globals }) => (
  <AppProviders theme={globals.theme} locale={globals.locale}>
    <Story />
  </AppProviders>
);

export default definePreview({
  addons: [
    addonMsw(async () => {
      const worker = setupWorker(...driveApiHandlers);
      await worker.start({ quiet: true, onUnhandledFrame: "bypass" });
      return worker;
    }),
  ],
  // Answer the API calls with the dataset of the story.
  beforeEach: ({ parameters }) => {
    setDriveApiDataset(parameters.driveApi as DriveApiDataset | undefined);
  },
  decorators: [withAppProviders],
  globalTypes: {
    theme: {
      description: "Theme",
      toolbar: {
        icon: "paintbrush",
        items: ["default", "dsfr-light"],
        dynamicTitle: true,
      },
    },
    locale: {
      description: "Language",
      toolbar: {
        icon: "globe",
        items: ["en-us", "fr-fr", "nl-nl"],
        dynamicTitle: true,
      },
    },
  },
  initialGlobals: {
    theme: "default",
    locale: "en-us",
  },
  parameters: {
    layout: "padded",
  },
});
