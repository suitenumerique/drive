import { fileURLToPath } from "node:url";
import type { StorybookConfig } from "@storybook/nextjs-vite";
import { mergeConfig } from "vite";

// Call the API on the Storybook origin rather than the backend of
// .env.development, which Next.js does not load over a variable already set:
// a call no story mocks then fails instead of reaching a real instance.
process.env.NEXT_PUBLIC_API_ORIGIN = "";

const config: StorybookConfig = {
  stories: ["../src/**/*.stories.tsx"],
  framework: {
    name: "@storybook/nextjs-vite",
    options: {},
  },
  // The MSW worker lives here so that it never ships with the app.
  staticDirs: ["../public", "./public"],
  // The stylesheets use the "@/" alias of tsconfig.json too, which Vite only
  // resolves for scripts.
  viteFinal: (viteConfig) =>
    mergeConfig(viteConfig, {
      resolve: {
        alias: [
          {
            find: /^@\//,
            replacement: fileURLToPath(new URL("../src/", import.meta.url)),
          },
        ],
      },
    }),
};

export default config;
