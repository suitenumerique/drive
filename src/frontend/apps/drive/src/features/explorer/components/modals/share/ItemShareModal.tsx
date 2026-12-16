import {
  Access,
  Invitation,
  Item,
  ItemType,
  LinkReach,
  LinkRole,
  Role,
  User,
} from "@/features/drivers/types";
import {
  useMutationAcceptAskForAccess,
  useMutationBatchShare,
  useMutationCreateAccess,
  useMutationCreateAskForAccess,
  useMutationCreateInvitation,
  useMutationDeleteAccess,
  useMutationDeleteAskForAccess,
  useMutationDeleteInvitation,
  useMutationUpdateAccess,
  useMutationUpdateInvitation,
} from "@/features/explorer/hooks/useMutationsAccesses";
import { useConfig } from "@/features/config/ConfigProvider";
import {
  useMutationUpdateLinkConfiguration,
  useMutationUpdateRestriction,
} from "@/features/explorer/hooks/useMutations";
import {
  useInfiniteItemInvitations,
  useItem,
  useItemAccesses,
  useItemAskForAccesses,
  useMyItemAskForAccess,
} from "@/features/explorer/hooks/useQueries";
import { useUsers } from "@/features/users/hooks/useUserQueries";
import { useClipboard } from "@/hooks/useCopyToClipboard";
import {
  Button,
  CustomTranslations,
  HorizontalSeparator,
  Icon,
  removeFileExtension,
  ShareModal,
  ShareModalCopyLinkFooter,
  UserRow,
} from "@gouvfr-lasuite/ui-components";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/router";
import { useEffect, useMemo, useRef, useState } from "react";
import { errorToString } from "@/features/api/APIError";
import { useTranslation } from "react-i18next";
import { useAuth } from "@/features/auth/Auth";
import { DragEventBarrier } from "@/features/ui/components/drag-event-barrier/DragEventBarrier";
import {
  canLinkExpire,
  getLinkExpirationReset,
} from "@/features/explorer/utils/linkExpiration";
import posthog from "posthog-js";

type WorkspaceShareModalProps = {
  isOpen: boolean;
  onClose: () => void;
  item: Item;
  onRestrictionUpdated?: (item: Item) => void | Promise<void>;
};

export const ItemShareModal = ({
  isOpen,
  onClose,
  item: initialItem,
  onRestrictionUpdated,
}: WorkspaceShareModalProps) => {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { config } = useConfig();
  const { user } = useAuth();
  const copyToClipboard = useClipboard();
  const isRestriction = initialItem.type === ItemType.RESTRICTION;
  const itemId =
    isRestriction && initialItem.target
      ? initialItem.target.id
      : (initialItem.originalId ?? initialItem.id);
  const { data: item, refetch: refetchItem } = useItem(itemId, {
    enabled: isOpen,
    initialData: isRestriction ? undefined : initialItem,
  });

  useEffect(() => {
    if (isOpen) {
      refetchItem();
    }
  }, [isOpen]);

  const timeoutRef = useRef<NodeJS.Timeout | null>(null);
  const [queryValue, setQueryValue] = useState("");
  const previousSearchResult = useRef<User[]>([]);
  // A restriction's target can be readable through a link without granting
  // access to its member list. Wait for the target's own permissions.
  const canViewAccesses = isOpen && !!item?.abilities.accesses_view;
  const { data } = useItemAccesses(itemId, canViewAccesses);

  const {
    data: invitations,
    hasNextPage: hasNextInvitations,
    fetchNextPage: fetchNextInvitations,
    isFetching: isFetchingInvitations,
    isError: isErrorInvitations,
  } = useInfiniteItemInvitations(itemId, canViewAccesses);
  const { mutateAsync: createAccess } = useMutationCreateAccess();
  const { mutateAsync: createInvitation } = useMutationCreateInvitation();
  const { mutateAsync: updateAccess } = useMutationUpdateAccess();
  const { mutateAsync: deleteAccess } = useMutationDeleteAccess();
  const { mutateAsync: deleteInvitation } = useMutationDeleteInvitation();
  const { mutateAsync: updateInvitation } = useMutationUpdateInvitation();
  const { mutateAsync: batchShare } = useMutationBatchShare();
  const [importErrorMessage, setImportErrorMessage] = useState<string>();

  const rolesOptions = useMemo(
    () =>
      Object.values(Role).map((role) => ({
        label: t(`roles.${role}`),
        value: role,
      })),
    [t],
  );

  // The ui-kit copy speaks of items, only folders can be restricted here.
  const restrictionTranslations = useMemo<CustomTranslations>(
    () => ({
      "components.share.restrict.description": t(
        "explorer.actions.share.restriction.restrict.description",
      ),
      "components.share.restrict.confirmation": t(
        "explorer.actions.share.restriction.restrict.confirmation",
      ),
      "components.share.restrict.details": t(
        "explorer.actions.share.restriction.restrict.details",
      ),
      "components.share.unrestrict.description": t(
        "explorer.actions.share.restriction.unrestrict.description",
      ),
      "components.share.unrestrict.confirmation": t(
        "explorer.actions.share.restriction.unrestrict.confirmation",
      ),
      "components.share.unrestrict.details": t(
        "explorer.actions.share.restriction.unrestrict.details",
      ),
    }),
    [t],
  );

  /**
   * Keep previous search result when changing the query value to avoid flickering
   * Because when it's the first time we have this value, the queryKey changes and by default react-query returns undefined
   */
  const { data: users, isLoading: isLoadingUsers } = useUsers(
    { q: queryValue },
    {
      enabled: queryValue !== undefined && queryValue !== "",
      placeholderData: (previousData) => previousData,
    },
  );

  // Used for the initial data
  useEffect(() => {
    if (users) {
      previousSearchResult.current = users;
    } else {
      previousSearchResult.current = [];
    }
  }, [users]);

  const onInviteUser = async (users: User[], role: Role) => {
    const inviteByEmail = users.filter((user) => user.email === user.id);
    const inviteByUsername = users.filter((user) => user.email !== user.id);

    const promises = inviteByUsername.map((user) =>
      createAccess({
        itemId: itemId,
        userId: user.id,
        role: role as Role,
      }),
    );

    const promisesInvitation = inviteByEmail.map((user) =>
      createInvitation({
        itemId: itemId,
        email: user.email,
        role: role as Role,
      }),
    );

    await Promise.all([...promises, ...promisesInvitation]);

    queryClient.invalidateQueries({
      queryKey: ["itemAccesses", itemId],
    });

    queryClient.invalidateQueries({
      queryKey: ["itemInvitations", itemId],
    });
  };

  const accessesData: Access[] = useMemo(() => {
    if (!data) {
      return [];
    }

    const accessesByUserId = new Map<string, Access>();

    data.forEach((access) => {
      const existing = accessesByUserId.get(access.user.id);

      if (!existing) {
        accessesByUserId.set(access.user.id, access);
        return;
      }

      if (!existing.is_explicit && access.is_explicit) {
        accessesByUserId.set(access.user.id, access);
      }
    });

    const result = Array.from(accessesByUserId.values());

    // return result;
    // Find parent_id_max_role for each access
    return result.map((access) => {
      const result = {
        ...access,
        can_delete: access.abilities.destroy,
      };
      if (!access.max_ancestors_role) {
        return result;
      }

      // Only search for parent if max_ancestors_role is different from max_role
      if (access.max_ancestors_role === access.max_role) {
        return result;
      }

      return {
        ...result,
        parent_id_max_role: access.max_ancestors_role_item_id,
      };
    });
  }, [data]);

  const invitationsData: Invitation[] = useMemo(() => {
    if (!invitations) {
      return [];
    }

    return invitations.pages.flatMap((page) => page.results);
  }, [invitations]);

  const ownerCount = useMemo(() => {
    return accessesData.filter((access) => access.max_role === Role.OWNER)
      .length;
  }, [accessesData]);

  const onSearch = (search: string) => {
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
    }

    if (search === "") {
      setQueryValue("");
      return;
    }

    timeoutRef.current = setTimeout(() => {
      setQueryValue(search);
    }, 500);
  };

  const linkReachChoices = useMemo(() => {
    const options = item?.abilities.link_select_options;
    const availableReaches = options ? Object.keys(options) : [];

    return Object.values(LinkReach).map((reach) => {
      const isAvailable = availableReaches.includes(reach);
      return {
        value: reach,
        label: t(`share_modal.options.link_reach.${reach}`),
        isDisabled: !isAvailable,
      };
    });
  }, [item, t]);

  const linkRoleChoices = useMemo(() => {
    const options = item?.abilities.link_select_options;

    if (!options) {
      return Object.values(LinkRole).map((role) => ({
        value: role,
        label: t(`roles.${role}`),
        subText: t(`share_modal.options.subtext.${role}`),
        isDisabled: true,
      }));
    }

    const currentLinkReach = item?.computed_link_reach;
    if (!currentLinkReach) {
      return Object.values(LinkRole).map((role) => ({
        value: role,
        label: t(`roles.${role}`),
        subText: t(`share_modal.options.subtext.${role}`),
        isDisabled: true,
      }));
    }

    const linkRoleOptions = options[currentLinkReach];
    const availableRoles = linkRoleOptions || [];

    if (availableRoles.length === 0) {
      return [];
    }

    return Object.values(LinkRole).map((role) => ({
      value: role,
      label: t(`roles.${role}`),
      subText: t(`share_modal.options.subtext.${role}`),
      isDisabled: !availableRoles.includes(role),
    }));
  }, [item, t]);

  const parentItemId = useMemo(() => {
    const pathParts = item?.path.split(".");
    if (!pathParts) {
      return undefined;
    }
    return pathParts[pathParts.length - 2];
  }, [item]);

  const linkReachTopMessage = useMemo(() => {
    const hasDisabled = linkReachChoices.some((reach) => reach.isDisabled);
    if (hasDisabled && parentItemId) {
      return (
        <RedirectionToParentItem
          itemId={parentItemId}
          afterRedirect={onClose}
        />
      );
    }
    return undefined;
  }, [linkReachChoices, parentItemId]);

  const linkRoleTopMessage = useMemo(() => {
    const hasDisabled = linkRoleChoices.some((role) => role.isDisabled);
    if (hasDisabled && parentItemId) {
      return (
        <RedirectionToParentItem
          itemId={parentItemId}
          afterRedirect={onClose}
        />
      );
    }
    return undefined;
  }, [linkRoleChoices, parentItemId]);

  useEffect(() => {
    return () => {
      if (timeoutRef.current) {
        clearTimeout(timeoutRef.current);
      }
    };
  }, []);

  // When the parents open the same link, a date would close nothing: the
  // expiration is neither offered nor shown.
  const isLinkExpirable = !!item && canLinkExpire(item);

  const updateLinkConfiguration = useMutationUpdateLinkConfiguration();
  const updateRestriction = useMutationUpdateRestriction(
    onRestrictionUpdated,
  );

  const linkExpirationReset = item ? getLinkExpirationReset(item) : {};

  return (
    <DragEventBarrier>
      <ShareModal
        isOpen={isOpen}
        loading={!item || isLoadingUsers || updateRestriction.isPending}
        onClose={onClose}
        aria-label="Share modal"
        modalTitle={`${t("explorer.actions.share.modal.title")} ${removeFileExtension(item?.title ?? "")}`}
        canUpdate={item?.abilities.accesses_manage ?? false}
        canView={item?.abilities.accesses_view ?? false}
        canRestrict={
          item?.type === ItemType.FOLDER &&
          !!item.abilities.restrict &&
          !updateRestriction.isPending
        }
        isRestricted={item?.is_restricted ?? false}
        customTranslations={restrictionTranslations}
        onRestrict={() =>
          updateRestriction.mutate({ id: itemId, is_restricted: true })
        }
        onUnrestrict={() =>
          updateRestriction.mutate({ id: itemId, is_restricted: false })
        }
        accesses={accessesData}
        invitations={invitationsData}
        invitationRoles={rolesOptions}
        onDeleteAccess={(access) =>
          deleteAccess({
            itemId: itemId,
            accessId: access.id,
          })
        }
        onDeleteInvitation={(invitation) =>
          deleteInvitation({
            itemId: itemId,
            invitationId: invitation.id,
          })
        }
        onUpdateInvitation={(invitation, role) =>
          updateInvitation({
            itemId: itemId,
            invitationId: invitation.id,
            role: role as Role,
          })
        }
        onUpdateAccess={(access, role) => {
          // TODO: This should be added in the ui kit directly?
          if (role === access.role) {
            return;
          }

          if (!access.is_explicit) {
            onInviteUser([access.user], role as Role);
          } else {
            updateAccess({
              itemId: itemId,
              accessId: access.id,
              role: role as Role,
              user_id: access.user.id,
            });
          }
        }}
        onSearchUsers={onSearch}
        hasNextMembers={false}
        hasNextInvitations={hasNextInvitations}
        onLoadNextInvitations={isFetchingInvitations || isErrorInvitations ? undefined : fetchNextInvitations}
        searchUsersResult={queryValue === "" ? undefined : users}
        onInviteUser={(users, role) => onInviteUser(users, role as Role)}
        accessRoleTopMessage={(access) => {
          const availableRoles = access.abilities.set_role_to;
          const maxNbRoles = Object.values(Role).length;
          const isLastOwner =
            ownerCount === 1 &&
            availableRoles.length === 0 &&
            access.role === Role.OWNER;
          if (isLastOwner) {
            // If the current user is not the last owner, we don't show the message
            if (user?.id !== access.user.id) {
              return undefined;
            }

            return t("share_modal.options.top_message.only_owner");
          }

          if (access.is_explicit) {
            return undefined;
          }

          const canDelete = access.abilities.destroy && access.is_explicit;
          const showRedirection =
            !canDelete || availableRoles.length < maxNbRoles;

          if (showRedirection) {
            return (
              <RedirectionToParentItem
                itemId={access.max_ancestors_role_item_id}
                afterRedirect={onClose}
              />
            );
          }

          if (
            ownerCount === 1 &&
            availableRoles.length === 0 &&
            access.role === Role.OWNER
          ) {
            return t("share_modal.options.top_message.only_owner");
          }
          if (availableRoles.length === 0 && access.role !== Role.OWNER) {
            return t("share_modal.options.top_message.to_lower_role");
          }
          return undefined;
        }}
        getAccessRoles={(access) => {
          const availableRoles = access.abilities.set_role_to;

          const isDisabled = (role: Role) => {
            return !availableRoles.includes(role) && access.role !== role;
          };

          return [
            {
              value: Role.READER,
              subText: t("share_modal.options.subtext.reader"),
              isDisabled: isDisabled(Role.READER),
              label: t("roles.reader"),
            },
            {
              value: Role.EDITOR,
              subText: t("share_modal.options.subtext.editor"),
              isDisabled: isDisabled(Role.EDITOR),
              label: t("roles.editor"),
            },
            {
              value: Role.ADMIN,
              subText: t("share_modal.options.subtext.admin"),
              isDisabled: isDisabled(Role.ADMIN),
              label: t("roles.administrator"),
            },
            {
              value: Role.OWNER,
              subText: t("share_modal.options.subtext.owner"),
              isDisabled: isDisabled(Role.OWNER),
              label: t("roles.owner"),
            },
          ];
        }}
        outsideSearchContent={
          <>
            <ShareModalCopyLinkFooter
              onCopyLink={() => {
                if (item?.type === ItemType.FILE) {
                  copyToClipboard(
                    `${window.location.origin}/explorer/items/files/${itemId}`,
                  );
                } else {
                  copyToClipboard(
                    `${window.location.origin}/explorer/items/${itemId}`,
                  );
                }
                posthog.capture("click_copy_link", {
                  item_id: itemId,
                  item_title: item?.title,
                  item_size: item?.size,
                  item_mimetype: item?.mimetype,
                  item_type: item?.type,
                  item_link_reach:
                    item?.computed_link_reach ?? item?.link_reach,
                  item_link_role: item?.computed_link_role ?? item?.link_role,
                });
              }}
              onOk={() => {
                onClose();
              }}
            />
          </>
        }
        linkSettings={true}
        accessRoleKey="max_role"
        linkReachChoices={linkReachChoices}
        linkRoleChoices={linkRoleChoices}
        showLinkRole={true}
        linkReach={item?.computed_link_reach ?? item?.link_reach}
        linkRole={item?.computed_link_role ?? item?.link_role}
        linkExpiresAt={
          isLinkExpirable && item?.link_expires_at
            ? new Date(item.link_expires_at)
            : null
        }
        onUpdateLinkExpiresAt={
          isLinkExpirable
            ? (value) => {
                updateLinkConfiguration.mutate({
                  itemId: itemId,
                  // The backend requires the reach and role on every link
                  // update, even partial ones, so the item's own ones are
                  // sent back as is.
                  link_reach: item?.link_reach ?? LinkReach.RESTRICTED,
                  link_role: item?.link_role,
                  link_expires_at: value?.toISOString() ?? null,
                });
              }
            : undefined
        }
        topLinkReachMessage={linkReachTopMessage}
        topLinkRoleMessage={linkRoleTopMessage}
        onUpdateLinkRole={(value) => {
          updateLinkConfiguration.mutate({
            itemId: itemId,
            link_reach:
              item?.computed_link_reach ??
              item?.link_reach ??
              LinkReach.RESTRICTED,
            link_role: value as LinkRole,
            ...linkExpirationReset,
          });
        }}
        onUpdateLinkReach={(value) => {
          const linkRole =
            value === LinkReach.RESTRICTED
              ? undefined
              : (item?.computed_link_role ??
                item?.link_role ??
                LinkRole.READER);
          updateLinkConfiguration.mutate({
            itemId: itemId,
            link_reach: value as LinkReach,
            link_role: linkRole,
            ...linkExpirationReset,
          });
        }}
        allowFileImport={config.ALLOW_SHARE_IMPORT_FILE ?? false}
        onImportContacts={async (rows) => {
          try {
            await batchShare({
              itemId,
              rows: rows.map((row) => ({
                email: row.email,
                role: row.role as Role,
              })),
            });
            posthog.capture("import_share_contacts", {
              item_id: itemId,
              row_count: rows.length,
            });
            return true;
          } catch (error) {
            setImportErrorMessage(errorToString(error));
            return false;
          }
        }}
        importErrorMessage={importErrorMessage}
        onImportFileChange={() => setImportErrorMessage(undefined)}
        cannotViewChildren={
          !item?.abilities.accesses_view ? (
            <ItemShareAskForAccessButton itemId={itemId} />
          ) : undefined
        }
      >
        {item?.abilities.accesses_manage ? (
          <ItemShareAskForAccessRequests itemId={itemId} />
        ) : (
          <HorizontalSeparator />
        )}
      </ShareModal>
    </DragEventBarrier>
  );
};

const ItemShareAskForAccessRequests = ({ itemId }: { itemId: string }) => {
  const { t } = useTranslation();
  const { data: requests } = useItemAskForAccesses(itemId);
  const { mutate: acceptRequest } = useMutationAcceptAskForAccess();
  const { mutate: denyRequest } = useMutationDeleteAskForAccess();

  if (!requests?.length) {
    return null;
  }

  return (
    <>
      <div className="workspace-share-modal__access-requests">
        <div className="workspace-share-modal__access-requests-title">
          <span>{t("share_modal.ask_for_access.title")}</span>
        </div>
        {requests.map((request) => (
          <div
            key={request.id}
            className="workspace-share-modal__access-request-row"
          >
            <UserRow
              fullName={request.user.full_name}
              email={request.user.email}
              showEmail={true}
            />
            <div className="workspace-share-modal__access-request-actions">
              <span className="workspace-share-modal__access-request-role">
                {t(`roles.${request.role}`)}
              </span>
              <Button
                size="small"
                variant="secondary"
                onClick={() =>
                  acceptRequest({ itemId, askForAccessId: request.id })
                }
              >
                {t("share_modal.ask_for_access.accept")}
              </Button>
              <Button
                size="small"
                variant="tertiary"
                icon={<Icon name="close" />}
                aria-label={t("share_modal.ask_for_access.deny")}
                onClick={() =>
                  denyRequest({ itemId, askForAccessId: request.id })
                }
              />
            </div>
          </div>
        ))}
      </div>
      <HorizontalSeparator />
    </>
  );
};

const ItemShareAskForAccessButton = ({ itemId }: { itemId: string }) => {
  const { t } = useTranslation();
  const { data: requests } = useMyItemAskForAccess(itemId);
  const { mutate: createRequest, isPending } = useMutationCreateAskForAccess();

  const hasRequested = !!requests?.length;

  return (
    <div className="workspace-share-modal__ask-for-access">
      <Button
        disabled={hasRequested || isPending}
        onClick={() => createRequest({ itemId })}
      >
        {hasRequested
          ? t("share_modal.ask_for_access.request_sent")
          : t("share_modal.ask_for_access.request_access")}
      </Button>
    </div>
  );
};

type RedirectionToParentItemProps = {
  itemId: string;
  afterRedirect?: () => void;
};

const RedirectionToParentItem = ({
  itemId,
  afterRedirect,
}: RedirectionToParentItemProps) => {
  const { t } = useTranslation();
  const router = useRouter();

  const handleRedirectToParentItem = () => {
    posthog.capture("click_redirect_to_parent_item", {
      item_id: itemId,
    });
    router.push(`/explorer/items/${itemId}`).then(() => {
      afterRedirect?.();
    });
  };

  return (
    <div>
      {t("share_modal.options.top_message.inherited_edit")}{" "}
      <button
        type="button"
        className="workspace-share-modal__parent-folder-link"
        onClick={handleRedirectToParentItem}
      >
        {t("share_modal.options.top_message.parent_folder")}
      </button>
    </div>
  );
};
