import type { Config } from "jest";

const config: Config = {
  preset: "ts-jest",
  testEnvironment: "node",
  roots: ["<rootDir>/src"],
  testMatch: ["**/__tests__/**/*.test.ts", "**/__tests__/**/*.test.tsx"],
  moduleNameMapper: {
    // Handle static assets FIRST (before path aliases)
    "\\.(css|less|scss|sass|svg|png|jpg|jpeg|gif)$":
      "<rootDir>/__mocks__/fileMock.js",
    "^saxen$": "<rootDir>/__mocks__/saxen.js",
    // Then the "@/*" path alias of tsconfig.json. It is written out because
    // importing tsconfig.json needs an import attribute under Node's native
    // TypeScript loader, which the ts-node fallback of older Node 22 rejects.
    "^@/(.*)$": "<rootDir>/src/$1",
  },
  transform: {
    "^.+\\.(ts|tsx)$": [
      "ts-jest",
      {
        tsconfig: {
          jsx: "react-jsx",
          // "bundler" (matching the app tsconfig) honors package.json "exports"
          // subpaths such as "@gouvfr-lasuite/ui-components/icons"; classic
          // "node" does not.
          moduleResolution: "bundler",
          // TypeScript 6 no longer infers them: rootDir is required as ts-jest
          // emits, and @types packages are not loaded unless listed.
          rootDir: ".",
          types: ["jest", "node"],
        },
      },
    ],
  },
  transformIgnorePatterns: ["node_modules/(?!(.*\\.mjs$))"],
  moduleFileExtensions: ["ts", "tsx", "js", "jsx", "json", "svg"],
  collectCoverageFrom: [
    "src/**/*.{ts,tsx}",
    "!src/**/*.d.ts",
    "!src/**/__tests__/**",
  ],
};

export default config;
