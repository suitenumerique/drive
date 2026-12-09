import { Auth } from "@/features/auth/Auth";
import { GlobalExplorerProvider } from "@/features/explorer/components/GlobalExplorerContext";
import { SdkEnabledGuard } from "@/features/sdk/SdkEnabledGuard";
import {
  DEFAULT_SDK_PICKER_OPTIONS,
  getSdkPickerOptions,
  getSdkPickerToken,
  SdkPickerOptions,
} from "@/features/sdk/sdkPickerOptions";
import { HorizontalSeparator } from "@gouvfr-lasuite/ui-components";
import { SpinnerPage } from "@/features/ui/components/spinner/SpinnerPage";
import { createContext, useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

export const getSdkLayout = (page: React.ReactElement) => {
  return (
    <SdkEnabledGuard>
      <SdkLayout>{page}</SdkLayout>
    </SdkEnabledGuard>
  );
};

export const SdkContext = createContext<
  {
    token: string;
  } & SdkPickerOptions
>({
  token: "",
  ...DEFAULT_SDK_PICKER_OPTIONS,
});

export const useSdkContext = () => {
  const context = useContext(SdkContext);
  if (!context) {
    throw new Error("useSdkContext must be used within a SdkContext");
  }
  return context;
};

/**
 * SDK.
 */

export const SdkLayout = ({ children }: { children: React.ReactNode }) => {
  const { t } = useTranslation();

  return (
    <Auth>
      <GlobalExplorerProvider displayMode="sdk" itemId="" onNavigate={() => {}}>
        <div className="sdk__layout">
          <div className="sdk__explorer__header">
            {t("sdk.explorer.picker_caption")}
          </div>
          <HorizontalSeparator withPadding={false} />
          {children}
        </div>
      </GlobalExplorerProvider>
    </Auth>
  );
};

/**
 * Picker.
 */

export const getSdkPickerLayout = (page: React.ReactElement) => {
  return (
    <SdkEnabledGuard>
      <SdkPickerLayout>{page}</SdkPickerLayout>
    </SdkEnabledGuard>
  );
};

export const SdkPickerLayout = ({
  children,
}: {
  children: React.ReactNode;
}) => {
  const [token, setToken] = useState<string | null>(null);
  const [options, setOptions] = useState<SdkPickerOptions>(
    DEFAULT_SDK_PICKER_OPTIONS,
  );

  useEffect(() => {
    setOptions(getSdkPickerOptions());
    setToken(getSdkPickerToken());
  }, [token]);

  if (!token) {
    // The same loader as the authentication, which follows.
    return <SpinnerPage />;
  }

  return (
    <SdkContext.Provider value={{ token, ...options }}>
      <SdkLayout>{children}</SdkLayout>
    </SdkContext.Provider>
  );
};
