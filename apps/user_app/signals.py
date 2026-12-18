from django.db.models import F
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.user_app.models import Follow, User


@receiver(post_save, sender=Follow)
def follow_created(sender, instance, created, **kwargs):
    """Keep the denormalized follows_c / followers_c counters in step with Follow rows."""
    if created:
        User.objects.filter(pk=instance.follower_id).update(follows_c=F('follows_c') + 1)
        User.objects.filter(pk=instance.followed_id).update(followers_c=F('followers_c') + 1)


@receiver(post_delete, sender=Follow)
def follow_deleted(sender, instance, **kwargs):
    User.objects.filter(pk=instance.follower_id, follows_c__gt=0).update(follows_c=F('follows_c') - 1)
    User.objects.filter(pk=instance.followed_id, followers_c__gt=0).update(followers_c=F('followers_c') - 1)
