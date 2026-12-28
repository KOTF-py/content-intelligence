from unittest.mock import MagicMock

from services.notifications import (
    NOTIFICATION_DEFAULT_TITLE,
    NOTIFICATION_TITLE_MAX_LENGTH,
    add_notification,
    add_notifications,
)


def test_add_notification_bounds_title_to_database_column():
    db = MagicMock()
    long_title = "A" * (NOTIFICATION_TITLE_MAX_LENGTH + 100)

    notification = add_notification(
        db,
        org_id="org-1",
        project_id="proj-1",
        user_id="user-1",
        actor_user_id="actor-1",
        notification_type="strategy_recommendation_comment",
        title=long_title,
        body="Review note added",
        resource_type="strategy_recommendation",
        resource_id="rec-1",
    )

    assert notification is not None
    assert len(notification.title) == NOTIFICATION_TITLE_MAX_LENGTH
    assert notification.title.endswith("...")
    db.add.assert_called_once_with(notification)


def test_add_notification_uses_default_title_when_blank():
    db = MagicMock()

    notification = add_notification(
        db,
        org_id="org-1",
        project_id="proj-1",
        user_id="user-1",
        actor_user_id="actor-1",
        notification_type="gap_mention",
        title="   ",
        body="Mentioned in a gap",
        resource_type="gap",
        resource_id="gap-1",
    )

    assert notification is not None
    assert notification.title == NOTIFICATION_DEFAULT_TITLE


def test_add_notifications_bounds_title_for_each_deduped_recipient():
    db = MagicMock()
    long_title = "B" * (NOTIFICATION_TITLE_MAX_LENGTH + 100)

    notifications = add_notifications(
        db,
        org_id="org-1",
        project_id="proj-1",
        user_ids=["actor-1", "user-1", "user-1", "user-2"],
        actor_user_id="actor-1",
        notification_type="gap_assigned",
        title=long_title,
        body="Assigned to a gap",
        resource_type="gap",
        resource_id="gap-1",
    )

    assert [notification.user_id for notification in notifications] == ["user-1", "user-2"]
    assert all(len(notification.title) == NOTIFICATION_TITLE_MAX_LENGTH for notification in notifications)
    assert all(notification.title.endswith("...") for notification in notifications)
    assert db.add.call_count == 2
