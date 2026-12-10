import { Item, LinkReach, LinkRole, Role } from "@/features/drivers/types";
import {
  getLinkReaches,
  getLinkRoles,
  getLinkShareableItems,
  getLinkUpdate,
  getRecipientRoles,
  getRecipientShareableItems,
  getUnchangedItems,
  needsShareChoice,
} from "../quickShare";

const ALL_LINK_OPTIONS = {
  [LinkReach.RESTRICTED]: [LinkRole.READER, LinkRole.EDITOR],
  [LinkReach.AUTHENTICATED]: [LinkRole.READER, LinkRole.EDITOR],
  [LinkReach.PUBLIC]: [LinkRole.READER, LinkRole.EDITOR],
};

const makeItem = ({
  role = Role.OWNER,
  linkReach = LinkReach.RESTRICTED,
  linkRole = LinkRole.READER,
  linkExpiresAt = null,
  linkSelectOptions = ALL_LINK_OPTIONS,
}: {
  role?: Role;
  linkReach?: LinkReach;
  linkRole?: LinkRole;
  linkExpiresAt?: string | null;
  linkSelectOptions?: Partial<Record<LinkReach, LinkRole[] | null>>;
} = {}) =>
  ({
    user_role: role,
    link_reach: linkReach,
    link_role: linkRole,
    link_expires_at: linkExpiresAt,
    abilities: {
      accesses_manage: role === Role.OWNER || role === Role.ADMIN,
      link_configuration: role === Role.OWNER || role === Role.ADMIN,
      invite_owner: role === Role.OWNER,
      link_select_options: linkSelectOptions,
    },
  }) as unknown as Item;

describe("needsShareChoice", () => {
  it("is false when every item has an open public link", () => {
    expect(
      needsShareChoice([
        makeItem({ linkReach: LinkReach.PUBLIC }),
        makeItem({ linkReach: LinkReach.PUBLIC }),
      ]),
    ).toBe(false);
  });

  it("is true when one item is not public", () => {
    expect(
      needsShareChoice([
        makeItem({ linkReach: LinkReach.PUBLIC }),
        makeItem({ linkReach: LinkReach.AUTHENTICATED }),
      ]),
    ).toBe(true);
  });

  it("is false when the file is public through its parent folder", () => {
    const item = {
      ...makeItem({ linkReach: LinkReach.RESTRICTED }),
      computed_link_reach: LinkReach.PUBLIC,
    } as Item;

    expect(needsShareChoice([item])).toBe(false);
  });

  it("is true when a public link expired", () => {
    expect(
      needsShareChoice([
        makeItem({
          linkReach: LinkReach.PUBLIC,
          linkExpiresAt: "2020-01-01T00:00:00Z",
        }),
      ]),
    ).toBe(true);
  });
});

describe("getUnchangedItems", () => {
  const owned = makeItem();
  const read = makeItem({ role: Role.READER });
  const readPublic = makeItem({
    role: Role.READER,
    linkReach: LinkReach.PUBLIC,
  });

  it("keeps the items the chosen option doesn't apply to", () => {
    expect(getUnchangedItems([owned, read], [owned])).toEqual([read]);
  });

  it("leaves out the items anyone can already open", () => {
    // The user only reads the public file: its sharing stays as it is, but
    // nobody needs a warning about it.
    expect(getUnchangedItems([owned, readPublic], [owned])).toEqual([]);
  });

  it("keeps every private item when no option applies", () => {
    expect(getUnchangedItems([read, readPublic], [])).toEqual([read]);
  });
});

describe("shareable items", () => {
  it("keeps the items whose accesses the user manages", () => {
    const owned = makeItem();
    const administrated = makeItem({ role: Role.ADMIN });
    const edited = makeItem({ role: Role.EDITOR });
    const read = makeItem({ role: Role.READER });

    expect(
      getRecipientShareableItems([owned, administrated, edited, read]),
    ).toEqual([owned, administrated]);
  });

  it("keeps the items whose link the user can change", () => {
    const administrated = makeItem({ role: Role.ADMIN });
    const read = makeItem({ role: Role.READER });

    expect(getLinkShareableItems([read, administrated])).toEqual([
      administrated,
    ]);
    expect(getLinkShareableItems([read])).toEqual([]);
  });

  it("offers no role nor link option without any shareable item", () => {
    expect(getRecipientRoles([])).toEqual([]);
    expect(getLinkReaches([])).toEqual([]);
  });
});

describe("getRecipientRoles", () => {
  it("offers every role to an owner", () => {
    expect(getRecipientRoles([makeItem()])).toEqual([
      Role.READER,
      Role.EDITOR,
      Role.ADMIN,
      Role.OWNER,
    ]);
  });

  it("caps the roles to the lowest role of the user on the items", () => {
    expect(
      getRecipientRoles([makeItem(), makeItem({ role: Role.ADMIN })]),
    ).toEqual([Role.READER, Role.EDITOR, Role.ADMIN]);
  });
});

describe("link choices", () => {
  it("never offers the restricted reach", () => {
    expect(getLinkReaches([makeItem()])).toEqual([
      LinkReach.AUTHENTICATED,
      LinkReach.PUBLIC,
    ]);
  });

  it("keeps the options available on every item", () => {
    const items = [
      makeItem(),
      // e.g. a parent already opened to authenticated editors
      makeItem({
        linkSelectOptions: {
          [LinkReach.AUTHENTICATED]: [LinkRole.EDITOR],
          [LinkReach.PUBLIC]: [LinkRole.READER, LinkRole.EDITOR],
        },
      }),
    ];

    expect(getLinkRoles(items, LinkReach.AUTHENTICATED)).toEqual([
      LinkRole.EDITOR,
    ]);
    expect(getLinkRoles(items, LinkReach.PUBLIC)).toEqual([
      LinkRole.READER,
      LinkRole.EDITOR,
    ]);
  });

  it("drops a reach without any role", () => {
    const items = [
      makeItem({
        linkSelectOptions: { [LinkReach.PUBLIC]: [LinkRole.READER] },
      }),
    ];

    expect(getLinkReaches(items)).toEqual([LinkReach.PUBLIC]);
  });
});

describe("getLinkUpdate", () => {
  const { AUTHENTICATED, PUBLIC, RESTRICTED } = LinkReach;
  const { READER, EDITOR } = LinkRole;

  it("opens a private link to the choice", () => {
    expect(
      getLinkUpdate(makeItem({ linkReach: RESTRICTED }), PUBLIC, READER),
    ).toEqual({ link_reach: PUBLIC, link_role: READER });
  });

  it("opens an expired link again and clears its date", () => {
    const item = makeItem({
      linkReach: PUBLIC,
      linkRole: EDITOR,
      linkExpiresAt: "2020-01-01T00:00:00Z",
    });

    expect(getLinkUpdate(item, PUBLIC, READER)).toEqual({
      link_reach: PUBLIC,
      link_role: READER,
      link_expires_at: null,
    });
  });

  it("widens a link narrower on both reach and role", () => {
    const item = makeItem({ linkReach: AUTHENTICATED, linkRole: READER });

    expect(getLinkUpdate(item, PUBLIC, EDITOR)).toEqual({
      link_reach: PUBLIC,
      link_role: EDITOR,
    });
    expect(getLinkUpdate(item, AUTHENTICATED, EDITOR)).toEqual({
      link_reach: AUTHENTICATED,
      link_role: EDITOR,
    });
  });

  it("keeps a link that already grants the choice", () => {
    const item = makeItem({ linkReach: PUBLIC, linkRole: EDITOR });

    expect(getLinkUpdate(item, PUBLIC, EDITOR)).toBeNull();
    expect(getLinkUpdate(item, PUBLIC, READER)).toBeNull();
    expect(getLinkUpdate(item, AUTHENTICATED, READER)).toBeNull();
  });

  it("keeps a link that the choice would partly lower", () => {
    // Applying the choice would close the link to anonymous people, merging
    // both would let anyone edit: neither was asked.
    expect(
      getLinkUpdate(
        makeItem({ linkReach: PUBLIC, linkRole: READER }),
        AUTHENTICATED,
        EDITOR,
      ),
    ).toBeNull();
    expect(
      getLinkUpdate(
        makeItem({ linkReach: AUTHENTICATED, linkRole: EDITOR }),
        PUBLIC,
        READER,
      ),
    ).toBeNull();
  });
});
