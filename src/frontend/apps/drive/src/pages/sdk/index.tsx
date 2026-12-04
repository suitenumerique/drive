import { Spinner } from "@gouvfr-lasuite/ui-components";
import { useEffect } from "react";
import { login, useAuth } from "@/features/auth/Auth";
import { GlobalLayout } from "@/features/layouts/components/global/GlobalLayout";
import { useSearchParams } from "next/navigation";
import { SdkEnabledGuard } from "@/features/sdk/SdkEnabledGuard";
import { storeSdkPickerSession } from "@/features/sdk/sdkPickerOptions";
import { useConfig } from "@/features/config/ConfigProvider";

export default function SDKPage() {
  const { user } = useAuth();
  const { config } = useConfig();
  const searchParams = useSearchParams();
  const mode = searchParams.get("mode");
  const token = searchParams.get("token");

  const redirect = async () => {
    let url = `/sdk/explorer`;
    if (mode) {
      url += `?mode=${mode}`;
    }
    window.location.href = url;
  };

  useEffect(() => {
    if (!token) {
      throw new Error("Token is required");
    }

    // The picker options are in the URL fragment, read them before the login
    // redirection may drop it, with the opener of the picker.
    storeSdkPickerSession(token, window.location.hash, {
      referrer: document.referrer,
      allowedOrigins: config.SDK_CORS_ALLOWED_ORIGINS ?? [],
    });

    if (user) {
      redirect();
    } else {
      const returnTo = window.location.href;
      login(returnTo);
    }
  }, [user]);

  return (
    <div className="sdk__page">
      <Spinner size="xl" />
    </div>
  );
}

SDKPage.getLayout = function getLayout(page: React.ReactElement) {
  return (
    <SdkEnabledGuard>
      <GlobalLayout>{page}</GlobalLayout>
    </SdkEnabledGuard>
  );
};
