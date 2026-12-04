import { GenericDisclaimer } from "@/features/ui/components/generic-disclaimer/GenericDisclaimer";
import { SpinnerPage } from "@/features/ui/components/spinner/SpinnerPage";
import {
  CustomFilesPreview,
  CustomFilesPreviewMode,
} from "@/features/ui/preview/CustomFilesPreview";
import { Icon, Button } from "@gouvfr-lasuite/ui-components";
import { useRouter } from "next/router";
import { useTranslation } from "react-i18next";
import { useItem } from "@/features/explorer/hooks/useQueries";
import { getItemTitle } from "@/features/explorer/utils/utils";
import { DocumentTitle } from "@/features/layouts/components/DocumentTitle";
import { GlobalLayout } from "@/features/layouts/components/global/GlobalLayout";

export default function FilePage() {
  const { t } = useTranslation();
  const router = useRouter();
  const itemId = router.query.id as string;

  const { data: item, isLoading, error } = useItem(itemId);

  // On 403, 401, the user is automatically redirected to the 401/403 page.

  // If the error is a 401 or 403, we want to show the spinner page because an auto redirect is happening.
  if (isLoading || (error && [401, 403].includes(error.code))) {
    return <SpinnerPage />;
  }

  // Can happen if the file is deleted.
  if (!item) {
    return (
      <GenericDisclaimer
        message={t("explorer.files.not_found.description")}
        imageSrc="/assets/403-background.png"
      >
        <Button href="/" icon={<Icon name="home" />}>
          {t("403.button")}
        </Button>
      </GenericDisclaimer>
    );
  }

  const handleClose = () => {
    if (
      typeof window !== "undefined" &&
      window.history.length > 1 &&
      (!document.referrer ||
        document.referrer.startsWith(window.location.origin))
    ) {
      router.back();
      return;
    }

    const parent = item.parents?.[item.parents.length - 1];
    if (parent) {
      router.push(`/explorer/items/${parent.id}`);
      return;
    }

    router.push("/");
  };

  return (
    <div>
      <DocumentTitle pageName={getItemTitle(item)} />
      <CustomFilesPreview
        currentItem={item}
        items={[item]}
        onClose={handleClose}
        mode={CustomFilesPreviewMode.CONTEXTUAL}
      />
    </div>
  );
}

FilePage.getLayout = function getLayout(page: React.ReactElement) {
  return <GlobalLayout>{page}</GlobalLayout>;
};
