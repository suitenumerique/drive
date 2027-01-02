"""Service for sharing items with registered users and inviting contacts."""

from django.db import models as db
from django.db import transaction

from core import models


@transaction.atomic
def batch_share_process_rows(item, issuer, rows):
    """
    Create the accesses and invitations for the given {email: role} mapping.

    Emails matching an existing user get an access unless they already hold an
    equal or higher role on the item or one of its ancestors, other emails get
    an invitation unless one already exists. Return the created shares and the
    skipped emails.
    """
    # Emails are normalized by the serializer, like the stored ones.
    # Active users come last, so they win over inactive ones sharing their email.
    users_by_email = {
        user.email: user
        for user in models.User.objects.filter(email__in=rows.keys()).order_by("is_active")
    }

    # Lock the item, and the descendants whose accesses of these users the share may
    # remove, all at once in the order of their keys, like the triggers counting the
    # accesses: a concurrent change of accesses on them (another batch share, a user
    # leaving) waits instead of deadlocking, and a concurrent batch share of the same
    # item sees the shares created by this one. Inserts referencing them are not
    # blocked.
    descendants_with_accesses = models.ItemAccess.objects.filter(
        item__path__in_subtree=item.path, user__in=users_by_email.values()
    ).values("item_id")
    list(
        models.Item.objects.filter(db.Q(pk=item.pk) | db.Q(pk__in=descendants_with_accesses))
        .order_by("pk")
        .select_for_update(no_key=True)
        .values_list("pk", flat=True)
    )

    # Compute the max role each matched user already holds on the item or one
    # of its ancestors, mirroring the single access creation checks. Users with
    # an explicit access on the item itself are always skipped as the access is
    # unique per user and item.
    ancestor_qs = (item.ancestors() | models.Item.objects.filter(pk=item.pk)).filter(
        ancestors_deleted_at__isnull=True
    )
    max_role_by_user_id = {}
    users_with_explicit_access = set()
    existing_accesses = models.ItemAccess.objects.filter(
        item__in=ancestor_qs, user__in=users_by_email.values()
    ).values_list("user_id", "item_id", "role")
    for user_id, item_id, role in existing_accesses:
        max_role_by_user_id[user_id] = models.RoleChoices.max(
            max_role_by_user_id.get(user_id), role
        )
        if item_id == item.pk:
            users_with_explicit_access.add(user_id)

    already_invited = set(
        item.invitations.filter(email__in=rows.keys()).values_list("email", flat=True)
    )

    skipped = []
    accesses = []
    created_accesses = []
    created_invitations = []
    for email, role in rows.items():
        if user := users_by_email.get(email):
            max_ancestors_role = max_role_by_user_id.get(user.id)
            if user.id in users_with_explicit_access or models.RoleChoices.get_priority(
                max_ancestors_role
            ) >= models.RoleChoices.get_priority(role):
                skipped.append({"email": email, "reason": "already_shared"})
                continue
            accesses.append(models.ItemAccess(item=item, user=user, role=role))
            created_accesses.append((email, role))
        elif email in already_invited:
            skipped.append({"email": email, "reason": "already_invited"})
        else:
            models.Invitation.objects.create(item=item, email=email, role=role, issuer=issuer)
            created_invitations.append((email, role))

    # Saving the accesses one by one would walk the whole subtree for each of
    # them: create them at once, then clean the descendants and the cache once.
    models.ItemAccess.objects.bulk_create(accesses)
    synchronize_descendants_accesses(item, *accesses)
    if accesses:
        item.invalidate_nb_accesses_cache()

    return created_accesses, created_invitations, skipped


def synchronize_descendants_accesses(item, *accesses):
    """Remove the descendants accesses made redundant by the given accesses of the item."""
    descendants = models.Item.objects.filter(
        path__in_subtree=item.path, ancestors_deleted_at__isnull=True
    ).exclude(id=item.id)

    for role in {access.role for access in accesses}:
        role_accesses = [access for access in accesses if access.role == role]
        role_priority = models.RoleChoices.get_priority(role)

        lower_roles = [
            lower_role
            for lower_role in models.RoleChoices.values
            if models.RoleChoices.get_priority(lower_role) <= role_priority
        ]

        models.ItemAccess.objects.filter(
            db.Q(user__in=[access.user_id for access in role_accesses if access.user_id])
            | db.Q(team__in=[access.team for access in role_accesses if access.team]),
            item__in=descendants,
            role__in=lower_roles,
        ).delete()
