# Support groups of the admin

Every `migrate` creates two groups in the Django admin and resets their
permissions, so a manual change to them does not last:

- `Support read-only`: views the users, items, item accesses and invitations,
  and the history of the items, also of purged items.
- `Support operations`: the same, and changes the users: storage limit, merge
  of accounts, transfer of all the contents of an account to another.

A support agent gets an account of its own, created by a superuser: add a user
with a password, then on its page set the admin email it logs in with,
`is_staff` and one of the groups. Leave its identity email empty: the login to
the app can match users by that email, so the account stays out of the app.

Only superusers change a staff user, the login and the permissions of an
account, and act on staff users through the user actions.

In development, `make support-demo` creates the `support1` and `support2`
accounts (password: pass), one per group, and a few users, items and
history entries to try them on.

## What the support finds

- **User**: storage used and limit, last login, number of files created, root
  items, a link to all its direct accesses with their role, and a link to all
  the history entries of the user.
- **Item**: link reach and role, set and combined with the ancestors, whether
  the folder is restricted, direct accesses, pending invitations, and the tree
  of its ancestors with their accesses.
- **History of an item**: the "History" button of the item lists who moved it
  to the trash, restored it, deleted it from the trash, moved it (with its
  previous and new parent folders), restricted it or lifted its restriction.
  Only the item the user acted on is recorded, not its descendants.
- **History of purged items**: an item that the purge deleted has no "History"
  button. The "Log entries" page of the "Administration" section lists the
  history of all the items, also of purged items. Search an item there by its
  id, its title or the email of the user who acted on it.

## Actions on users

- **Merge into another user**: moves the accesses, created items, favorites and
  issued invitations of the selected users, then deactivates them. Use it when
  a person changed email or has several accounts.
- **Transfer all contents to another user**: moves the items created by the
  selected users and their accesses, keeping the highest role where both users
  have one. The selected users stay active, and keep their accesses if asked.
  Use it when a person leaves and their contents go to a colleague.
