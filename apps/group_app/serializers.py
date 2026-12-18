from rest_framework import serializers
from django.core.exceptions import ValidationError

from apps.group_app.models import Group, GroupInvite
from apps.user_app.models import User
from apps.common.quotas import enforce_quota, GROUPS


class GroupSerializer(serializers.ModelSerializer):
    
    users = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        many=True,
        required=False,
        allow_empty=True
    )
    
    admins = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.all(),
        many=True,
        required=False,
        allow_empty=True
    )

    
    
    class Meta:
        model = Group
        fields = '__all__'
        read_only_fields = ['id','owner']
        
        
    def create(self, validated_data):
        
        
        # Get context instances
        user = self.context.get('user')
    
        # Validate context instances               
        if not user:
            raise serializers.ValidationError("User is required to create a Group.")
        
        # Enforce Premium Privileges (app groups this user owns)
        enforce_quota(user, GROUPS, Group.objects.filter(owner=user).count(), field="groups")

        # Members and admins are managed through invites / updates, not on creation.
        validated_data.pop('users', None)
        validated_data.pop('admins', None)

        # Create the Group instance
        group = Group.objects.create(owner= user,**validated_data)
        
        # Add the user to the group's users ManyToManyField
        group.users.add(user)
        
        return group

    def update(self, instance, validated_data):

        # The user making the change (don't reuse this name in the loops below).
        actor = self.context.get('user')

        users_data = validated_data.pop('users', None)
        admins_data = validated_data.pop('admins', None)

        instance = super().update(instance, validated_data)

        is_owner = actor is not None and actor.id == instance.owner_id
        is_admin = actor is not None and instance.admins.filter(id=actor.id).exists()

        # Owner and admins manage members: removed users leave, new users get an invite.
        if (is_owner or is_admin) and users_data is not None:
            current_users = set(instance.users.all())
            new_users = set(users_data)

            for member in current_users - new_users:
                if member.id != instance.owner_id:  # the owner can't be removed
                    instance.users.remove(member)
                    instance.admins.remove(member)

            for member in new_users - current_users:
                try:
                    GroupInvite.create_invite(instance.id, member.id, "Group Invite", "You've been invited to join a group.")
                except ValidationError:
                    pass

        # Only the owner manages admins, and admins must be members.
        if is_owner and admins_data is not None:
            members = set(instance.users.all())
            instance.admins.set([admin for admin in admins_data if admin in members])

        return instance


class GroupInviteSerializer(serializers.ModelSerializer):
    """
    Invite a user to a group. The group (``inviter``) comes from the request body;
    only its owner or one of its admins may invite.
    """

    class Meta:
        model = GroupInvite
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate(self, data):
        user = self.context.get('user')
        group = data.get('inviter')
        invited = data.get('invited')

        if group is not None and user is not None:
            if group.owner_id != user.id and not group.admins.filter(id=user.id).exists():
                raise serializers.ValidationError({"inviter": ["Only the group's owner or admins can invite users."]})
        if group is not None and invited is not None and group.users.filter(id=invited.id).exists():
            raise serializers.ValidationError({"invited": ["User is already a member of this group."]})
        return data

    def create(self, validated_data):
        try:
            return GroupInvite.create_invite(
                validated_data['inviter'].id,
                validated_data['invited'].id,
                validated_data.get('title', "Group Invite"),
                validated_data.get('description', "You've been invited to join a group."),
            )
        except ValidationError as e:
            raise serializers.ValidationError({"invited": list(e.messages)})
