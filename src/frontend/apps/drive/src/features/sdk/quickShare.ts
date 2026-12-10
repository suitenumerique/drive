import { Item, LinkReach, LinkRole, Role } from "@/features/drivers/types";
import {
  getLinkExpirationReset,
  isLinkExpired,
  LINK_REACH_PRIORITY,
  LINK_ROLE_PRIORITY,
} from "@/features/explorer/utils/linkExpiration";

export enum QuickShareMode {
  RECIPIENTS = "recipients",
  LINK = "link",
}

// The roles offered by the share modal too, so both can't drift apart. The
// Role enum lists them from the lowest to the highest role, which the role
// ceiling below relies on.
export const RECIPIENT_ROLES = Object.values(Role);

// The picker hands files over to someone else: a private link makes no sense.
export const LINK_REACHES = [LinkReach.AUTHENTICATED, LinkReach.PUBLIC];

export const LINK_ROLES = [LinkRole.READER, LinkRole.EDITOR];

type ShareItem = Pick<
  Item,
  | "abilities"
  | "link_reach"
  | "link_role"
  | "link_expires_at"
  | "computed_link_reach"
  | "user_role"
>;

/**
 * Anyone can already open the file, through its own link or one inherited
 * from its parents: there is nobody to share it with.
 */
export const isPubliclyLinked = (item: ShareItem) =>
  (item.computed_link_reach ?? item.link_reach) === LinkReach.PUBLIC &&
  !isLinkExpired(item);

/**
 * The picked items handed over with their sharing unchanged, and worth a
 * warning: those the chosen option doesn't apply to, except the ones anyone can
 * already open.
 */
export const getUnchangedItems = <T extends ShareItem>(
  items: T[],
  sharedItems: T[],
) =>
  items.filter(
    (item) => !sharedItems.includes(item) && !isPubliclyLinked(item),
  );

export const needsShareChoice = (items: ShareItem[]) =>
  items.some((item) => !isPubliclyLinked(item));

/**
 * The picked items whose accesses the user manages: the recipients can only be
 * invited to them. The user may only read the others.
 */
export const getRecipientShareableItems = <T extends ShareItem>(items: T[]) =>
  items.filter((item) => item.abilities.accesses_manage);

/**
 * The picked items whose link the user can change.
 */
export const getLinkShareableItems = <T extends ShareItem>(items: T[]) =>
  items.filter((item) => item.abilities.link_configuration);

/**
 * The roles the user can grant on every item: a user cannot grant a role
 * higher than their own, and only owners can grant the owner role.
 */
export const getRecipientRoles = (items: ShareItem[]): Role[] => {
  if (items.length === 0) {
    return [];
  }
  const maxIndex = Math.min(
    ...items.map((item) =>
      item.user_role ? RECIPIENT_ROLES.indexOf(item.user_role) : -1,
    ),
  );
  return RECIPIENT_ROLES.filter((role, index) => {
    if (index > maxIndex) {
      return false;
    }
    return (
      role !== Role.OWNER || items.every((item) => item.abilities.invite_owner)
    );
  });
};

/**
 * The link roles selectable for a reach on every item. The options depend on
 * the link inherited from the parents, which can't be lowered.
 */
export const getLinkRoles = (
  items: ShareItem[],
  reach: LinkReach,
): LinkRole[] =>
  LINK_ROLES.filter(
    (role) =>
      items.length > 0 &&
      items.every((item) =>
        item.abilities.link_select_options?.[reach]?.includes(role),
      ),
  );

export const getLinkReaches = (items: ShareItem[]): LinkReach[] =>
  LINK_REACHES.filter((reach) => getLinkRoles(items, reach).length > 0);

/**
 * Prefer the lowest selectable value: the user widens it on purpose.
 */
export const getDefaultValue = <T>(
  choices: T[],
  preferred: T,
): T | undefined => (choices.includes(preferred) ? preferred : choices[0]);

/**
 * The link update needed for the item to open to the chosen reach and role,
 * or null when its link must stay as it is. The link of a selection can't all
 * be set to the same values: the picked files may already have a wider link,
 * that people use. So the update only ever widens the link:
 * - the current link already grants the choice: nothing to do;
 * - the choice is wider on both reach and role: it replaces the link;
 * - otherwise (e.g. a public read link when editors with an account are
 *   chosen), applying the choice would lower the link and merging both would
 *   grant more than chosen: the link is kept.
 */
export const getLinkUpdate = (
  item: ShareItem,
  reach: LinkReach,
  role: LinkRole,
): {
  link_reach: LinkReach;
  link_role: LinkRole;
  link_expires_at?: null;
} | null => {
  // The link the item really has today. An expired link is closed although
  // its reach is still set (e.g. "public" with a past date): it counts as
  // restricted.
  const currentReach = isLinkExpired(item)
    ? LinkReach.RESTRICTED
    : (item.link_reach ?? LinkReach.RESTRICTED);

  // No open link (restricted, expired or never set): nobody can lose access,
  // apply the choice as is. An expired link also needs its past date cleared,
  // otherwise the backend keeps it and the link stays closed.
  if (currentReach === LinkReach.RESTRICTED || !item.link_role) {
    return {
      link_reach: reach,
      link_role: role,
      ...getLinkExpirationReset(item),
    };
  }

  // Compare the current link with the choice, on each axis:
  // > 0 the current link is wider, 0 the same, < 0 the choice is wider.
  // Reach: restricted < authenticated < public. Role: reader < editor.
  const reachOrder =
    LINK_REACH_PRIORITY[currentReach] - LINK_REACH_PRIORITY[reach];
  const roleOrder =
    LINK_ROLE_PRIORITY[item.link_role] - LINK_ROLE_PRIORITY[role];

  // The current link already grants at least the choice on both axes
  // (e.g. public editor when public reader is chosen): keep it, so the people
  // using it don't lose access.
  if (reachOrder >= 0 && roleOrder >= 0) {
    return null;
  }

  // The choice is at least as wide on both axes, and wider on one of them
  // (e.g. authenticated reader when public editor is chosen): it only widens
  // the link, apply it.
  if (reachOrder <= 0 && roleOrder <= 0) {
    return {
      link_reach: reach,
      link_role: role,
      ...getLinkExpirationReset(item),
    };
  }

  // The axes disagree (e.g. public reader when authenticated editor is
  // chosen): applying the choice would close the link to anonymous people,
  // and merging both (public editor) would let anyone edit, which nobody
  // asked for. Keep the current link.
  return null;
};
