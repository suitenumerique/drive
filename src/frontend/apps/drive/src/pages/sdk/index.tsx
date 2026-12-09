import { useEffect } from "react";
import { login, useAuth } from "@/features/auth/Auth";
import { GlobalLayout } from "@/features/layouts/components/global/GlobalLayout";
import { useSearchParams } from "next/navigation";
import { useRouter } from "next/router";
import { SdkEnabledGuard } from "@/features/sdk/SdkEnabledGuard";
import { storeSdkPickerSession } from "@/features/sdk/sdkPickerOptions";
import { useConfig } from "@/features/config/ConfigProvider";
import { SpinnerPage } from "@/features/ui/components/spinner/SpinnerPage";

export default function SDKPage() {
  const { user } = useAuth();
  const { config } = useConfig();
  const router = useRouter();
  const searchParams = useSearchParams();
  const mode = searchParams.get("mode");
  const token = searchParams.get("token");

  const redirect = async () => {
    let url = `/sdk/explorer`;
    if (mode) {
      url += `?mode=${mode}`;
    }
    // Navigate within the app: a full page load would show a blank page
    // between the loaders.
    void router.replace(url);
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

  // The same loader as the authentication and the picker layout, so the
  // picker shows a single loader until its files.
  return <SpinnerPage />;
}

SDKPage.getLayout = function getLayout(page: React.ReactElement) {
  return (
    <SdkEnabledGuard>
      <GlobalLayout>{page}</GlobalLayout>
    </SdkEnabledGuard>
  );
};
