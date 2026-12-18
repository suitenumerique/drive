import { Button, Modal, ModalSize } from "@gouvfr-lasuite/ui-components";
import { useTranslation } from "react-i18next";
import type { UploadChoice } from "../../utils/uploadConflict";

type Props = {
  name: string;
  decide: (choice: UploadChoice) => void;
};

export const UploadConflictModal = ({ name, decide }: Props) => {
  const { t } = useTranslation();
  const cancel = () => decide("cancel");

  return (
    <Modal
      isOpen
      size={ModalSize.MEDIUM}
      title={t("explorer.actions.upload.conflict.title")}
      onClose={cancel}
      rightActions={
        <Button variant="tertiary" onClick={cancel}>
          {t("explorer.actions.upload.conflict.cancel")}
        </Button>
      }
    >
      <div className="c__modal__content__text">
        <strong className="upload-conflict-modal__filename">
          <bdi>{name}</bdi>
        </strong>
        <p>{t("explorer.actions.upload.conflict.description")}</p>
        <div className="upload-conflict-modal__actions">
          <Button fullWidth onClick={() => decide("version")}>
            {t("explorer.actions.upload.conflict.version")}
          </Button>
          <Button fullWidth variant="bordered" onClick={() => decide("copy")}>
            {t("explorer.actions.upload.conflict.copy")}
          </Button>
        </div>
      </div>
    </Modal>
  );
};
