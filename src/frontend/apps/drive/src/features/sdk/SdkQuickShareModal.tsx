import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  Alert,
  Button,
  IconSize,
  Modal,
  ModalSize,
  Radio,
  RadioGroup,
  Tooltip,
  VariantType,
} from "@gouvfr-lasuite/ui-components";
import { Globe, GlobeLock, Info } from "@gouvfr-lasuite/ui-components/icons";
import { Item, LinkReach, LinkRole, Role } from "@/features/drivers/types";
import { useAuth } from "@/features/auth/Auth";
import { ItemIcon } from "@/features/explorer/components/icons/ItemIcon";
import { useBreadcrumbQuery } from "@/features/explorer/hooks/useBreadcrumb";
import { useMutationUpdateLinkConfiguration } from "@/features/explorer/hooks/useMutations";
import { useMutationBatchShare } from "@/features/explorer/hooks/useMutationsAccesses";
import {
  getDefaultValue,
  getLinkReaches,
  getLinkRoles,
  getLinkShareableItems,
  getLinkUpdate,
  getRecipientRoles,
  getRecipientShareableItems,
  getUnchangedItems,
  LINK_REACHES,
  LINK_ROLES,
  QuickShareMode,
  RECIPIENT_ROLES,
} from "./quickShare";

// The share modal subtexts use "admin" for the administrator role.
const ROLE_SUBTEXT_KEY: Record<Role, string> = {
  [Role.READER]: "reader",
  [Role.EDITOR]: "editor",
  [Role.ADMIN]: "admin",
  [Role.OWNER]: "owner",
};

const LINK_REACH_ICON: Partial<Record<LinkReach, React.ReactNode>> = {
  [LinkReach.AUTHENTICATED]: <GlobeLock size={IconSize.SMALL} />,
  [LinkReach.PUBLIC]: <Globe size={IconSize.SMALL} />,
};

enum SubmitError {
  SHARE = "share",
  ADD = "add",
  ADD_SHARED = "add_shared",
}

/**
 * Wait for every request, even when one fails early: the controls come back
 * only then, so the user can't hand the files over while some are still being
 * shared. Fails when any request failed.
 */
const waitForAll = async (requests: (Promise<unknown> | undefined)[]) => {
  const results = await Promise.allSettled(requests);
  if (results.some((result) => result.status === "rejected")) {
    throw new Error("Some files could not be shared.");
  }
};

type SdkQuickShareModalProps = {
  isOpen: boolean;
  onClose: () => void;
  items: Item[];
  recipients: string[];
  // Hands the items over to the consumer app.
  onAdd: () => Promise<void>;
};

/**
 * Ask the user how to share the picked items before handing them over to the
 * consumer app, rather than opening their link behind their back.
 */
export const SdkQuickShareModal = ({
  isOpen,
  onClose,
  items,
  recipients,
  onAdd,
}: SdkQuickShareModalProps) => {
  const { t } = useTranslation();

  // Each option only applies to the items whose sharing the user can change:
  // they may only read some of the picked items.
  const recipientItems = useMemo(
    () => getRecipientShareableItems(items),
    [items],
  );
  const linkItems = useMemo(() => getLinkShareableItems(items), [items]);

  const hasRecipients = recipients.length > 0;
  const recipientsAvailable = hasRecipients && recipientItems.length > 0;

  const recipientRoles = useMemo(
    () => getRecipientRoles(recipientItems),
    [recipientItems],
  );
  const linkReaches = useMemo(() => getLinkReaches(linkItems), [linkItems]);
  const linkAvailable = linkReaches.length > 0;

  const [mode, setMode] = useState<QuickShareMode | undefined>(() => {
    if (recipientsAvailable) {
      return QuickShareMode.RECIPIENTS;
    }
    return linkAvailable ? QuickShareMode.LINK : undefined;
  });
  const [recipientRole, setRecipientRole] = useState(() =>
    getDefaultValue(recipientRoles, Role.READER),
  );
  const [linkReach, setLinkReach] = useState(() =>
    getDefaultValue(linkReaches, LinkReach.PUBLIC),
  );
  const linkRoles = useMemo(
    () => (linkReach ? getLinkRoles(linkItems, linkReach) : []),
    [linkItems, linkReach],
  );
  const [linkRole, setLinkRole] = useState(() =>
    linkReach
      ? getDefaultValue(getLinkRoles(linkItems, linkReach), LinkRole.READER)
      : undefined,
  );

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<SubmitError | null>(null);

  const batchShare = useMutationBatchShare();
  const updateLinkConfiguration = useMutationUpdateLinkConfiguration();

  const onSelectLinkReach = (reach: LinkReach) => {
    setLinkReach(reach);
    // The roles available depend on the reach.
    const roles = getLinkRoles(linkItems, reach);
    if (!linkRole || !roles.includes(linkRole)) {
      setLinkRole(getDefaultValue(roles, LinkRole.READER));
    }
  };

  // The items handed over as they are, whatever the user chooses.
  const sharedItems =
    mode === QuickShareMode.RECIPIENTS
      ? recipientItems
      : mode === QuickShareMode.LINK
        ? linkItems
        : [];
  // The items whose sharing stays as it is: the user can't change it.
  const unchangedItems = getUnchangedItems(items, sharedItems);

  const canShare =
    (mode === QuickShareMode.RECIPIENTS && !!recipientRole) ||
    (mode === QuickShareMode.LINK && !!linkReach && !!linkRole);

  const share = async () => {
    if (mode === QuickShareMode.RECIPIENTS && recipientRole) {
      const rows = recipients.map((email) => ({ email, role: recipientRole }));
      await waitForAll(
        recipientItems.map((item) =>
          batchShare.mutateAsync({ itemId: item.id, rows }),
        ),
      );
    } else if (mode === QuickShareMode.LINK && linkReach && linkRole) {
      await waitForAll(
        linkItems.map((item) => {
          const update = getLinkUpdate(item, linkReach, linkRole);
          return update
            ? updateLinkConfiguration.mutateAsync({
                itemId: item.id,
                ...update,
              })
            : undefined;
        }),
      );
    }
  };

  const submit = async (withShare: boolean) => {
    setIsSubmitting(true);
    setError(null);
    if (withShare) {
      try {
        await share();
      } catch {
        // Sharing twice is harmless: existing accesses and links are kept,
        // so the user can try again.
        setError(SubmitError.SHARE);
        setIsSubmitting(false);
        return;
      }
    }
    try {
      await onAdd();
    } catch {
      // Tell apart the files already shared: the user can hand them over
      // again without worrying about their sharing.
      setError(withShare ? SubmitError.ADD_SHARED : SubmitError.ADD);
      setIsSubmitting(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      size={ModalSize.SMALL}
      preventClose={isSubmitting}
      title={t("sdk.share_modal.title", { count: items.length })}
      subtitle={
        unchangedItems.length > 0
          ? t("sdk.share_modal.read_only.subtitle")
          : undefined
      }
      rightActions={
        <>
          <Button
            variant="bordered"
            onClick={() => submit(false)}
            disabled={isSubmitting}
          >
            {t("sdk.share_modal.add")}
          </Button>
          <Button
            onClick={() => submit(true)}
            disabled={isSubmitting || !canShare}
          >
            {t("sdk.share_modal.share_and_add")}
          </Button>
        </>
      }
    >
      <div className="sdk__quick-share">
        <ul
          className="sdk__quick-share__items"
          aria-label={t("sdk.share_modal.items_label")}
        >
          {items.map((item) => (
            <QuickShareItem
              key={item.id}
              item={item}
              isReadOnly={unchangedItems.includes(item)}
            />
          ))}
        </ul>

        <RadioGroup
          aria-label={t("sdk.share_modal.mode_label")}
          className="sdk__quick-share__modes"
        >
          {hasRecipients && (
            <div className="sdk__quick-share__mode">
              <Radio
                name="sdk-quick-share-mode"
                fullWidth
                value={QuickShareMode.RECIPIENTS}
                checked={mode === QuickShareMode.RECIPIENTS}
                onChange={() => setMode(QuickShareMode.RECIPIENTS)}
                disabled={!recipientsAvailable || isSubmitting}
                label={t("sdk.share_modal.recipients.label")}
                text={
                  recipientsAvailable
                    ? t("sdk.share_modal.recipients.text")
                    : t("sdk.share_modal.recipients.unavailable")
                }
              />
              {mode === QuickShareMode.RECIPIENTS && recipientRole && (
                <div className="sdk__quick-share__mode__options">
                  <ChoiceButtons
                    label={t("sdk.share_modal.recipients.role_label")}
                    choices={RECIPIENT_ROLES}
                    available={recipientRoles}
                    value={recipientRole}
                    onChange={setRecipientRole}
                    getLabel={(role) => t(`roles.${role}`)}
                    disabled={isSubmitting}
                  />
                  <p className="sdk__quick-share__mode__help">
                    {t(
                      `share_modal.options.subtext.${ROLE_SUBTEXT_KEY[recipientRole]}`,
                    )}
                  </p>
                </div>
              )}
            </div>
          )}

          <div className="sdk__quick-share__mode">
            <Radio
              name="sdk-quick-share-mode"
              fullWidth
              value={QuickShareMode.LINK}
              checked={mode === QuickShareMode.LINK}
              onChange={() => setMode(QuickShareMode.LINK)}
              disabled={!linkAvailable || isSubmitting}
              label={t("sdk.share_modal.link.label")}
              text={
                linkAvailable
                  ? t("sdk.share_modal.link.text")
                  : t("sdk.share_modal.link.unavailable")
              }
            />
            {mode === QuickShareMode.LINK && linkReach && linkRole && (
              <div className="sdk__quick-share__mode__options">
                <ChoiceButtons
                  label={t("sdk.share_modal.link.reach_label")}
                  choices={LINK_REACHES}
                  available={linkReaches}
                  value={linkReach}
                  onChange={onSelectLinkReach}
                  getLabel={(reach) =>
                    t(`share_modal.options.link_reach.${reach}`)
                  }
                  getIcon={(reach) => LINK_REACH_ICON[reach]}
                  disabled={isSubmitting}
                />
                <ChoiceButtons
                  label={t("sdk.share_modal.link.role_label")}
                  choices={LINK_ROLES}
                  available={linkRoles}
                  value={linkRole}
                  onChange={setLinkRole}
                  getLabel={(role) => t(`roles.${role}`)}
                  disabled={isSubmitting}
                />
                <p className="sdk__quick-share__mode__help">
                  {t(`sdk.share_modal.link.help.${linkReach}_${linkRole}`)}
                </p>
              </div>
            )}
          </div>
        </RadioGroup>

        {error && (
          <Alert type={VariantType.ERROR}>
            {t(`sdk.share_modal.errors.${error}`)}
          </Alert>
        )}
      </div>
    </Modal>
  );
};

const QuickShareItem = ({
  item,
  isReadOnly,
}: {
  item: Item;
  isReadOnly: boolean;
}) => {
  const { t } = useTranslation();
  const { user } = useAuth();
  const { data: breadcrumb, isError } = useBreadcrumbQuery(item.id);

  // A root item is listed in "My files" when the user created it, in "Shared
  // with me" otherwise, like in the explorer.
  const rootLocation =
    item.creator?.id === user?.id
      ? t("explorer.tree.my_files")
      : t("explorer.tree.shared_with_me");

  const getLocation = () => {
    if (!breadcrumb) {
      return isError ? rootLocation : undefined;
    }
    // The breadcrumb ends with the item itself.
    const ancestors = breadcrumb.slice(0, -1);
    if (ancestors.length === 0) {
      return rootLocation;
    }
    return ancestors.map((ancestor) => ancestor.title).join(" / ");
  };

  return (
    <li className="sdk__quick-share__item">
      <ItemIcon item={item} size={IconSize.MEDIUM} />
      <div className="sdk__quick-share__item__text">
        <span className="sdk__quick-share__item__title">{item.title}</span>
        {/* Keep the line while the location loads, so the row doesn't move. */}
        <span className="sdk__quick-share__item__location">
          {getLocation() ?? "\u00a0"}
        </span>
      </div>
      {isReadOnly && (
        <Tooltip
          placement="top"
          className="sdk__quick-share__tooltip"
          content={t("sdk.share_modal.read_only.item")}
        >
          <Button
            className="sdk__quick-share__item__info"
            size="nano"
            variant="tertiary"
            color="neutral"
            icon={<Info size={IconSize.SMALL} />}
            aria-label={t("sdk.share_modal.read_only.item")}
          />
        </Tooltip>
      )}
    </li>
  );
};

/**
 * A segmented control: a row of buttons behaving like radio buttons.
 * TODO: replace it by the ui-kit one once available.
 */
const ChoiceButtons = <T extends string>({
  label,
  choices,
  available,
  value,
  onChange,
  getLabel,
  getIcon,
  disabled,
}: {
  label: string;
  choices: T[];
  available: T[];
  value: T;
  onChange: (value: T) => void;
  getLabel: (value: T) => string;
  getIcon?: (value: T) => React.ReactNode;
  disabled?: boolean;
}) => {
  const ref = useRef<HTMLDivElement>(null);
  const labels = choices.map(getLabel).join("|");
  const [columns, setColumns] = useState(choices.length);

  // Start again from one column per choice when the labels change, e.g. on
  // a language change.
  useLayoutEffect(() => {
    setColumns(choices.length);
  }, [choices.length, labels]);

  // The cells stay equal, so their columns line up: when a label doesn't fit
  // its cell, the buttons wrap on more rows of fewer, wider cells.
  useLayoutEffect(() => {
    const element = ref.current;
    if (!element || columns <= 1) {
      return;
    }
    const isCut = [
      ...element.querySelectorAll<HTMLElement>(
        ".sdk__quick-share__choices__label",
      ),
    ].some(
      (labelElement) => labelElement.scrollWidth > labelElement.clientWidth,
    );
    if (isCut) {
      setColumns(Math.ceil(columns / 2));
    }
  }, [columns, labels]);

  return (
    <div
      ref={ref}
      role="radiogroup"
      aria-label={label}
      className="sdk__quick-share__choices"
      style={{ "--choices-count": columns } as React.CSSProperties}
    >
      {choices.map((choice) => (
        <Button
          key={choice}
          role="radio"
          aria-checked={choice === value}
          size="nano"
          color="brand"
          variant={choice === value ? "secondary" : "bordered"}
          icon={getIcon?.(choice)}
          disabled={disabled || !available.includes(choice)}
          onClick={() => onChange(choice)}
          title={getLabel(choice)}
        >
          <span className="sdk__quick-share__choices__label">
            {getLabel(choice)}
          </span>
        </Button>
      ))}
    </div>
  );
};
