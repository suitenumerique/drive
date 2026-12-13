"""
Storage compute backend for calculating storage usage metrics by creator.
"""

from django.db.models import BigIntegerField, Case, F, OuterRef, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce

from core.models import Blob, Item, ItemVersion
from core.storage.storage_compute_backend import StorageComputeBackend


class CreatorStorageComputeBackend(StorageComputeBackend):
    """Storage compute backend for calculating storage usage metrics by creator."""

    @staticmethod
    def _counted_items():
        """Return the items counted in the storage used."""
        # Sum blob rows, so equal sizes count separately and repeated versions count once.
        versions = ItemVersion.objects.filter(item_id=OuterRef(OuterRef("pk"))).order_by()
        history = (
            Blob.objects.filter(pk__in=versions.values("blob_id"))
            .exclude(pk=OuterRef("blob_id"))
            .order_by()
            .values(group=Value(1))
            .annotate(total=Sum("size"))
            .values("total")
        )
        return Item.objects.filter(hard_deleted_at__isnull=True, quota_excluded=False).annotate(
            counted_size=Case(
                When(blob_id__isnull=True, then="size"),
                default=F("blob__size")
                + Coalesce(Subquery(history), 0, output_field=BigIntegerField()),
                output_field=BigIntegerField(),
            )
        )

    def compute_storage_used(self, users):
        """
        Compute the total storage used by a set of users.
        """
        return (
            self._counted_items()
            .filter(creator__in=users)
            .aggregate(total_size=Sum("counted_size", default=0))["total_size"]
        )

    def storage_used_expression(self):
        """Return the storage used by each user, to annotate a User queryset."""
        total = (
            self._counted_items()
            .filter(creator=OuterRef("pk"))
            .order_by()
            .values("creator")
            .annotate(total=Sum("counted_size"))
            .values("total")
        )
        return Coalesce(Subquery(total), 0, output_field=BigIntegerField())
