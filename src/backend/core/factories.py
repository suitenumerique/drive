"""
Core application factories
"""

import secrets
from io import BytesIO

from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core.files.storage import default_storage

import factory.fuzzy
from faker import Faker
from faker.providers import file
from lasuite.drf.models.choices import (
    LinkReachChoices,
    RoleChoices,
)

from core import models

fake = Faker()
fake.add_provider(file)


class UserFactory(factory.django.DjangoModelFactory):
    """A factory to random users for testing purposes."""

    class Meta:
        model = models.User
        skip_postgeneration_save = True

    sub = factory.Sequence(lambda n: f"user{n!s}")
    email = factory.Faker("email")
    full_name = factory.Faker("name")
    short_name = factory.Faker("first_name")
    language = factory.fuzzy.FuzzyChoice([lang[0] for lang in settings.LANGUAGES])
    password = make_password("password")


class ParentNodeFactory(factory.declarations.ParameteredAttribute):
    """Custom factory attribute for setting the parent node."""

    def generate(self, step, params):
        """
        Generate a parent node for the factory.

        This method is invoked during the factory's build process to determine the parent
        node of the current object being created. If `params` is provided, it uses the factory's
        metadata to recursively create or fetch the parent node. Otherwise, it returns `None`.
        """
        if not params:
            return None
        subfactory = step.builder.factory_meta.factory
        return step.recurse(subfactory, params)


class BlobFactory(factory.django.DjangoModelFactory):
    """A factory to create blobs"""

    class Meta:
        model = models.Blob

    # A sequence collides between the xdist workers.
    hash = factory.LazyFunction(lambda: secrets.token_hex(32))
    size = factory.fuzzy.FuzzyInteger(1, 10**9)


class ItemFactory(factory.django.DjangoModelFactory):
    """A factory to create items"""

    class Meta:
        model = models.Item
        django_get_or_create = ("title",)
        skip_postgeneration_save = True

    # parent = ParentNodeFactory()

    title = factory.Sequence(lambda n: f"item{n}")
    creator = factory.SubFactory(UserFactory)
    deleted_at = None
    link_reach = LinkReachChoices.RESTRICTED
    type = factory.fuzzy.FuzzyChoice([models.ItemTypeChoices.FOLDER, models.ItemTypeChoices.FILE])
    filename = factory.lazy_attribute(
        lambda o: fake.file_name() if o.type == models.ItemTypeChoices.FILE else None
    )
    upload_state = None
    size = None

    @classmethod
    def _create(cls, model_class, *args, **kwargs):
        return model_class.objects.create_child(**kwargs)

    @factory.lazy_attribute
    def ancestors_deleted_at(self):
        """Should always be set when "deleted_at" is set."""
        return self.deleted_at

    @factory.post_generation
    def update_upload_state(self, create, extracted, **kwargs):
        """Change the upload state of an item."""
        if create and extracted and self.type == models.ItemTypeChoices.FILE:
            self.upload_state = extracted
            self.save()

    @factory.post_generation
    def users(self, create, extracted, **kwargs):
        """Add users to item from a given list of users with or without roles."""
        if create and extracted:
            for item in extracted:
                if isinstance(item, models.User):
                    UserItemAccessFactory(item=self, user=item)
                else:
                    UserItemAccessFactory(item=self, user=item[0], role=item[1])

    @factory.post_generation
    def teams(self, create, extracted, **kwargs):
        """Add teams to item from a given list of teams with or without roles."""
        if create and extracted:
            for item in extracted:
                if isinstance(item, str):
                    TeamItemAccessFactory(item=self, team=item)
                else:
                    TeamItemAccessFactory(item=self, team=item[0], role=item[1])

    @factory.post_generation
    def link_traces(self, create, extracted, **kwargs):
        """Add link traces to item from a given list of users."""
        if create and extracted:
            for item in extracted:
                models.LinkTrace.objects.create(item=self, user=item)

    @factory.post_generation
    def favorited_by(self, create, extracted, **kwargs):
        """Mark item as favorited by a list of users."""
        if create and extracted:
            for item in extracted:
                models.ItemFavorite.objects.create(item=self, user=item)

    @factory.post_generation
    def upload_bytes(self, create, extracted, **kwargs):
        """Save content of the file into the storage"""
        if create and extracted:
            content = extracted if isinstance(extracted, bytes) else str(extracted).encode("utf-8")

            self.filename = kwargs.get("filename", "content.txt")
            self.size = len(content)
            self.save()

            default_storage.save(self.file_key, BytesIO(content))


class RestrictionFactory(ItemFactory):
    """A factory to create restrictions pointing to a restricted root folder."""

    type = models.ItemTypeChoices.RESTRICTION
    filename = None
    target = factory.SubFactory(
        ItemFactory,
        type=models.ItemTypeChoices.FOLDER,
    )


class ItemVersionFactory(factory.django.DjangoModelFactory):
    """A factory to create versions of a file attached to a blob"""

    class Meta:
        model = models.ItemVersion

    item = factory.SubFactory(
        ItemFactory,
        type=models.ItemTypeChoices.FILE,
        blob=factory.SubFactory(BlobFactory),
    )
    blob = factory.SubFactory(BlobFactory)
    filename = factory.SelfAttribute("item.filename")
    mimetype = "text/plain"
    author = factory.SubFactory(UserFactory)
    # The next rank of the item: the last version created is the current one.
    rank = factory.LazyAttribute(lambda version: models.ItemVersion.next_rank(version.item))


class UserItemAccessFactory(factory.django.DjangoModelFactory):
    """Create fake item user accesses for testing."""

    class Meta:
        model = models.ItemAccess

    item = factory.SubFactory(ItemFactory)
    user = factory.SubFactory(UserFactory)
    role = factory.fuzzy.FuzzyChoice([r[0] for r in RoleChoices.choices])


class TeamItemAccessFactory(factory.django.DjangoModelFactory):
    """Create fake item team accesses for testing."""

    class Meta:
        model = models.ItemAccess

    item = factory.SubFactory(ItemFactory)
    team = factory.Sequence(lambda n: f"team{n}")
    role = factory.fuzzy.FuzzyChoice([r[0] for r in RoleChoices.choices])


class InvitationFactory(factory.django.DjangoModelFactory):
    """A factory to create invitations for a user"""

    class Meta:
        model = models.Invitation

    email = factory.Faker("email")
    item = factory.SubFactory(ItemFactory)
    role = factory.fuzzy.FuzzyChoice([role[0] for role in RoleChoices.choices])
    issuer = factory.SubFactory(UserFactory)
