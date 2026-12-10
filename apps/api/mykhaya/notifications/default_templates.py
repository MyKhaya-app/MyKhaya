"""Trusted built-in copy for notification templates, versioned with the app rather than
the database. This is the "code default" the override-only Platform Admin template
system (mykhaya/notifications/templates.py) falls back to and validates against — see
docs/architecture/notification-engine.md.

Templates are plain text with `{{variable}}` placeholders — no HTML, no Jinja, no
`str.format`/`eval`. Each template declares its own closed set of allowed variables;
`templates.py` rejects (and falls back to the default for) any override that references
a variable outside that set.

Bump DEFAULT_TEMPLATE_VERSION whenever any template's subject/body copy changes, so a
Platform Admin with a saved override can eventually be shown "the built-in wording has
changed since you customised this" (NotificationTemplate.based_on_default_version).
"""

from __future__ import annotations

from dataclasses import dataclass

from mykhaya.models import NotificationChannel

DEFAULT_TEMPLATE_VERSION = 7


@dataclass(frozen=True)
class TemplateDefault:
    subject: str
    body: str
    allowed_variables: frozenset[str]
    description: str
    # Placeholders that MUST remain present (in the subject and/or the body —
    # combined, not per-field, since no current template needs a variable
    # pinned to one specific field) for an override to be considered valid.
    # Always a subset of allowed_variables (enforced below, at import time).
    # Empty for every template where dropping a variable makes the wording
    # merely different, not broken/misleading/unusable — see
    # docs/architecture/notification-engine.md.
    required_variables: frozenset[str] = frozenset()
    # --- Registry metadata (PCC Notifications module) -----------------------
    # None of the fields below are ever persisted to NotificationTemplate —
    # they describe the *definition* (module grouping, which channel an
    # override applies to, whether disabling is even safe), which is exactly
    # the kind of thing that must stay code-defined so a newly deployed
    # notification type shows up in PCC automatically, with no DB seed step.
    # See docs/architecture/notification-engine.md.
    module: str = "other"
    # The channel a PCC override for this template_type applies to.
    # NotificationTemplate already has a (template_type, channel) unique
    # constraint — every entry here has always implicitly meant "email" (the
    # only channel any template touched before this module), so that stays
    # the default and every pre-existing entry is unaffected.
    channel: NotificationChannel = NotificationChannel.email
    # False for account-security/mandatory-communication templates that must
    # never be silently turned off from PCC — enforced server-side in
    # routers.platform.update_notification_template, not just hidden in the
    # UI. Mirrors mykhaya.notifications.engine.MANDATORY_EMAIL_TYPES for the
    # existing email templates; extended to the new non-email ones below.
    disableable: bool = True
    security_critical: bool = False
    # False for wording that is shown inside the app and never sent (the
    # seasonal theme welcome): PCC may edit and preview it, but test-send is
    # refused, and it is never passed to notify(). Every notification
    # template keeps the default.
    deliverable: bool = True


TEMPLATES: dict[str, TemplateDefault] = {
    "driveway_vehicle_report": TemplateDefault(
        subject="Your MyKhaya Vehicle Report for {{registration}}",
        body=(
            "Hi {{user_first_name}},\n\n"
            "Your {{report_type}} Vehicle Report for {{vehicle_name}} "
            "({{registration}}) was generated on {{generated_date}}.\n\n"
            "The branded PDF is attached to this email. Vehicle and tax "
            "information is sourced from official data where available; VED "
            "figures are estimates.\n\n"
            "Open MyKhaya: {{link}}\n\nMyKhaya"
        ),
        allowed_variables=frozenset(
            {
                "user_first_name",
                "vehicle_name",
                "registration",
                "report_type",
                "generated_date",
                "link",
            }
        ),
        required_variables=frozenset({"registration", "report_type"}),
        description=(
            "A user-requested Vehicle Report sent only to the signed-in user's "
            "verified account email."
        ),
        module="driveway",
        disableable=True,
    ),
    "legal_acceptance_confirmation": TemplateDefault(
        subject="Your MyKhaya {{document_name}} acceptance confirmation",
        body=(
            "Hi {{user_first_name}},\n\n"
            "This email confirms that you accepted or acknowledged the following "
            "MyKhaya legal document:\n\n"
            "{{document_name}}\nVersion: {{document_version}}\n\n"
            "Acceptance details\n\n"
            "Date and time: {{accepted_at}} {{accepted_timezone}}\n\n"
            "IP address: {{ip_address}}\n\n"
            "Reference: {{acceptance_reference}}\n\n"
            "A PDF copy of the exact legal document version recorded at the time, "
            "together with your acceptance details, is attached for your records.\n\n"
            "If you believe this activity was not authorised, please contact "
            "{{support_email}}.\n\nMyKhaya"
        ),
        allowed_variables=frozenset(
            {
                "user_first_name",
                "document_name",
                "document_version",
                "accepted_at",
                "accepted_timezone",
                "ip_address",
                "acceptance_reference",
                "support_email",
            }
        ),
        required_variables=frozenset({"document_name", "document_version", "acceptance_reference"}),
        description=(
            "Mandatory confirmation of a user's recorded legal acceptance or acknowledgement."
        ),
        module="legal_compliance",
        disableable=False,
        security_critical=True,
    ),
    "mfa_email_code": TemplateDefault(
        subject="Your MyKhaya verification code",
        body=(
            "Your verification code\n\n"
            "{{code}}\n\n"
            "Use this code to finish signing in to MyKhaya.\n\n"
            "This code expires in 15 minutes.\n\n"
            "If you didn't try to sign in, you can safely ignore this email."
        ),
        allowed_variables=frozenset({"code"}),
        required_variables=frozenset({"code"}),
        description="Sent when a browser sign-in needs email MFA verification.",
        module="account_security",
        disableable=False,
        security_critical=True,
    ),
    "email_verification": TemplateDefault(
        subject="Verify your MyKhaya email",
        body=(
            "Please verify your email address to finish setting up your MyKhaya account.\n\n"
            "Open this secure link:\n\n{{link}}\n\n"
            "If you didn't create a MyKhaya account, you can safely ignore this email."
        ),
        allowed_variables=frozenset({"link"}),
        required_variables=frozenset({"link"}),
        description="Sent when someone registers or an administrator resends verification.",
        module="account_security",
        disableable=False,
        security_critical=True,
    ),
    # Sent once, after a Founding Beta enrolment commits (routers.founding_beta
    # .join). Deliberately its own template: the future standard
    # `welcome_to_mykhaya` email must not inherit Beta wording.
    "founding_beta_welcome": TemplateDefault(
        subject="Welcome to the MyKhaya Founding Beta",
        body=(
            "Hi {{first_name}},\n\n"
            "You\u2019re in.\n\n"
            "{{home_name}} is now part of the MyKhaya Founding Beta, with complimentary access "
            "to MyKhaya Ultimate for the lifetime of your Home.\n\n"
            "The Beta is about building MyKhaya with real households. As you use it, we\u2019ll "
            "be improving existing features, introducing new ones and learning what actually "
            "helps make home life easier to organise.\n\n"
            "You may occasionally see new features to try or be asked for feedback. "
            "There\u2019s no pressure to test everything. Simply using MyKhaya normally and "
            "letting us know when something is useful, confusing or not quite right is "
            "incredibly valuable.\n\n"
            "As a Founding Beta Home, you have:\n\n"
            "\u2022 Complimentary MyKhaya Ultimate\n"
            "\u2022 Access to current and future Beta features\n"
            "\u2022 No subscription or payment details required\n\n"
            "Thank you for helping shape MyKhaya from the beginning.\n\n"
            "Welcome Home.\n\n"
            "Anthony\nMyKhaya"
        ),
        allowed_variables=frozenset({"first_name", "home_name", "link"}),
        required_variables=frozenset({"home_name"}),
        description="Sent once when a Home completes Founding Beta enrolment.",
        module="founding_beta",
        disableable=False,
    ),
    "founding_beta_waitlist_confirmation": TemplateDefault(
        subject="You’re on the MyKhaya Founding Beta waitlist",
        body=(
            "Hi {{first_name}},\n\n"
            "Thanks for your interest in the MyKhaya Founding Beta. We’ve recorded your place "
            "on the waitlist. Joining the waitlist does not reserve a place; we’ll contact you "
            "if a place becomes available.\n\n"
            "You can revisit the Founding Beta here:\n\n{{link}}\n\n"
            "Thanks,\nMyKhaya"
        ),
        allowed_variables=frozenset({"first_name", "link"}),
        required_variables=frozenset({"link"}),
        description="Sent once when someone successfully joins the Founding Beta waitlist.",
        module="founding_beta",
        disableable=False,
    ),
    "founding_beta_invitation": TemplateDefault(
        subject="Your MyKhaya Founding Beta invitation",
        body=(
            "Hi {{first_name}},\n\n"
            "A place has opened for you in the MyKhaya Founding Beta.\n\n"
            "Use this secure link to continue your registration:\n\n{{link}}\n\n"
            "This invitation expires on {{expires_at}} and can be used once.\n\n"
            "If you were not expecting this invitation, you can ignore this email.\n\n"
            "Thanks,\nMyKhaya"
        ),
        allowed_variables=frozenset({"first_name", "link", "expires_at"}),
        required_variables=frozenset({"link"}),
        description=(
            "Sent when a PCC administrator reserves a Founding Beta place "
            "for a waitlisted applicant."
        ),
        module="founding_beta",
        disableable=False,
        security_critical=True,
    ),
    "password_reset": TemplateDefault(
        subject="Reset your MyKhaya password",
        body=(
            "Somebody requested a password reset for your MyKhaya account.\n\n"
            "Open this secure link:\n\n{{link}}\n\n"
            "If you didn't request a password reset, you can safely ignore this email — "
            "your password has not been changed."
        ),
        allowed_variables=frozenset({"link"}),
        required_variables=frozenset({"link"}),
        description="Sent when someone requests a password reset.",
        module="account_security",
        disableable=False,
        security_critical=True,
    ),
    "password_setup": TemplateDefault(
        subject="Set up your MyKhaya password",
        body=(
            "You or a MyKhaya support administrator requested a password setup link for your "
            "account.\n\n"
            "Use this secure link to create a password so you can sign in with your email address "
            "as well as your existing connected sign-in methods:\n\n{{link}}\n\n"
            "This link expires soon and can be used once. If you did not request this, you can "
            "ignore this email. Your existing sign-in methods remain unchanged."
        ),
        allowed_variables=frozenset({"link"}),
        required_variables=frozenset({"link"}),
        description="Sent when an authorised PCC administrator initiates first-password setup.",
        module="account_security",
        disableable=False,
        security_critical=True,
    ),
    # Sent after a PCC Owner/Administrator disconnects an Apple/Google
    # identity (routers.platform.disconnect_user_sign_in_provider). Names the
    # provider only: never the provider identifier, provider email or the
    # administrator.
    "account.sign_in_method_disconnected": TemplateDefault(
        subject="{{provider_name}} sign-in was removed from your MyKhaya account",
        body=(
            "Hi {{user_first_name}},\n\n"
            "On {{disconnected_at}}, the MyKhaya support team removed the connection "
            "between your {{provider_name}} account and your MyKhaya account.\n\n"
            "You can no longer sign in to MyKhaya with {{provider_name}} until you "
            "reconnect it. Your {{provider_name}} account itself has not been changed, and "
            "your Homes, information and subscription are not affected.\n\n"
            "You can still sign in with your other sign-in methods, and reconnect "
            "{{provider_name}} at any time from Settings > Security > Sign-in methods.\n\n"
            "If you did not expect this change, please contact {{support_email}}.\n\n"
            "MyKhaya"
        ),
        allowed_variables=frozenset(
            {"user_first_name", "provider_name", "disconnected_at", "support_email"}
        ),
        required_variables=frozenset({"provider_name"}),
        description=(
            "Sent when a Platform administrator disconnects a user's Apple or Google sign-in."
        ),
        module="account_security",
        disableable=False,
        security_critical=True,
    ),
    "household_invitation": TemplateDefault(
        subject="You're invited to join a MyKhaya Home",
        body=(
            "{{inviter_display_name}} invited you to join {{home_name}}.\n\n"
            "Use this secure link to accept the invitation:\n\n"
            "{{link}}\n\n"
            "This invitation expires on {{expires_at}}.\n\n"
            "If you were not expecting this invitation, you can ignore this email."
        ),
        allowed_variables=frozenset({"inviter_display_name", "home_name", "link", "expires_at"}),
        required_variables=frozenset({"link"}),
        description="Sent when a household admin or partner invites someone to join.",
        module="invitations",
        disableable=False,
        security_critical=True,
    ),
    "calendar_share_invitation": TemplateDefault(
        subject="{{home_name}} wants to share a calendar with you",
        body=(
            "{{inviter_display_name}} from {{home_name}} wants to share the "
            '"{{calendar_name}}" calendar with you on MyKhaya ({{permission}}).\n\n'
            "Use this secure link to view the invitation and accept or decline:\n\n"
            "{{link}}\n\n"
            "This invitation expires on {{expires_at}}. You don't need MyKhaya Family "
            "to accept — a free account is enough.\n\n"
            "If you were not expecting this invitation, you can ignore this email."
        ),
        allowed_variables=frozenset(
            {
                "inviter_display_name",
                "home_name",
                "calendar_name",
                "permission",
                "link",
                "expires_at",
            }
        ),
        required_variables=frozenset({"link"}),
        description="Sent when a Home shares one of its calendars with someone outside the Home.",
        module="calendar_sharing",
        disableable=False,
        security_critical=True,
    ),
    "calendar_share_accepted": TemplateDefault(
        subject="{{recipient_display_name}} accepted your calendar share",
        body=(
            "{{recipient_display_name}} accepted your invitation to share the "
            '"{{calendar_name}}" calendar.'
        ),
        allowed_variables=frozenset({"recipient_display_name", "calendar_name"}),
        description="Sent to the sharer when an external calendar-share invitation is accepted.",
        module="calendar_sharing",
    ),
    "calendar_share_declined": TemplateDefault(
        subject="{{recipient_display_name}} declined your calendar share",
        body=(
            "{{recipient_display_name}} declined your invitation to share the "
            '"{{calendar_name}}" calendar.'
        ),
        allowed_variables=frozenset({"recipient_display_name", "calendar_name"}),
        description="Sent to the sharer when an external calendar-share invitation is declined.",
        module="calendar_sharing",
    ),
    "calendar_share_revoked": TemplateDefault(
        subject='Your access to "{{calendar_name}}" has been removed',
        body=(
            '{{home_name}} has removed your access to the "{{calendar_name}}" calendar. '
            "You will no longer see its events or receive notifications for it."
        ),
        allowed_variables=frozenset({"home_name", "calendar_name"}),
        description="Sent to the recipient when a Home revokes an external calendar share.",
        module="calendar_sharing",
    ),
    "platform_administrator_invitation": TemplateDefault(
        subject="You are invited to administer MyKhaya",
        body=(
            "{{inviter_display_name}} has invited you to become a Platform Administrator "
            "for this MyKhaya installation, with the role of {{role}}.\n\n"
            "This is not an invitation to a Home — it gives privileged access to manage "
            "the entire MyKhaya platform, not a single household.\n\n"
            "Use this secure link to set up your administrator account:\n\n"
            "{{link}}\n\n"
            "This invitation expires on {{expires_at}}.\n\n"
            "If you were not expecting this invitation, you can ignore this email — no "
            "account will be created unless the link above is used."
        ),
        allowed_variables=frozenset({"inviter_display_name", "role", "link", "expires_at"}),
        required_variables=frozenset({"link"}),
        description="Sent when a Platform Owner invites a new global platform administrator.",
        module="platform",
        disableable=False,
        security_critical=True,
    ),
    "support.ticket.received": TemplateDefault(
        subject="We've received your MyKhaya {{ticket_type}}",
        body=(
            "We've received your {{ticket_type}}.\n\n"
            "Reference: {{reference}}\n\n"
            "You don't need to do anything right now. We'll get back to you as soon as we can."
        ),
        allowed_variables=frozenset({"reference", "ticket_type", "subject"}),
        required_variables=frozenset({"reference"}),
        description="Sent when a MyKhaya support ticket is created.",
        module="support",
        disableable=False,
        security_critical=False,
    ),
    "support.ticket.reply": TemplateDefault(
        subject="A reply to your MyKhaya support request {{reference}}",
        body=(
            "The MyKhaya support team replied to your request.\n\n"
            "Reference: {{reference}}\n\n{{reply_text}}"
        ),
        allowed_variables=frozenset({"reference", "subject", "reply_text"}),
        required_variables=frozenset({"reference", "reply_text"}),
        description="Sent when the MyKhaya support team replies to a ticket.",
        module="support",
        disableable=False,
        security_critical=False,
    ),
    "support.ticket.resolved": TemplateDefault(
        subject="Your MyKhaya support request has been resolved",
        body=(
            "Your MyKhaya support request has been resolved.\n\n"
            "Reference: {{reference}}\n\n"
            "If you still need help, you can contact us again through MyKhaya."
        ),
        allowed_variables=frozenset({"reference", "subject"}),
        required_variables=frozenset({"reference"}),
        description="Sent when a MyKhaya support ticket is resolved.",
        module="support",
        disableable=False,
        security_critical=False,
    ),
    # Team-only: never sent to the requester (they just wrote the message
    # themselves) — see mykhaya.support_notifications.ticket_follow_up. Only
    # queued when MYKHAYA_SUPPORT_NOTIFICATION_EMAIL is configured, exactly
    # like support.ticket.received's own team copy.
    "support.ticket.follow_up": TemplateDefault(
        subject="A requester replied to MyKhaya support request {{reference}}",
        body=(
            "The requester replied to their {{ticket_type}}.\n\n"
            "Reference: {{reference}}\n\n{{reply_text}}"
        ),
        allowed_variables=frozenset({"reference", "subject", "ticket_type", "reply_text"}),
        required_variables=frozenset({"reference", "reply_text"}),
        description="Sent to the support team when a requester follows up on their own ticket.",
        module="support",
        disableable=False,
        security_critical=False,
    ),
    # Sent to the PCC roles (and optionally the support inbox) selected in PCC
    # Support settings when a new ticket is created
    # (support_notifications._notify_team_of_new_ticket). Operational detail
    # only: never the description, attachments or diagnostics.
    "support.ticket.new_for_team": TemplateDefault(
        subject="[MyKhaya {{environment}}] New {{priority}} support ticket {{reference}}",
        body=(
            "A new {{ticket_type}} has been submitted.\n\n"
            "Reference: {{reference}}\n"
            "Subject: {{subject}}\n"
            "Priority: {{priority}}\n"
            "Submitted: {{submitted_at}}\n\n"
            "Open it in the Platform Control Centre:\n\n{{link}}"
        ),
        allowed_variables=frozenset(
            {
                "environment",
                "reference",
                "subject",
                "ticket_type",
                "priority",
                "submitted_at",
                "link",
            }
        ),
        required_variables=frozenset({"reference", "link"}),
        description=(
            "Sent to the PCC roles selected in Support settings when a new ticket is created."
        ),
        module="support",
        disableable=False,
        security_critical=False,
    ),
    # --- Platform monitoring ----------------------------------------------------
    # Sent to Platform Control Centre administrators by mykhaya.monitoring.alerts.
    # The subject/summary are composed by monitoring itself (service, environment,
    # status, failure, timings); this template only frames them. Operational, not
    # account-security mail, and never disableable: an outage alert that can be
    # switched off from the template page would defeat its purpose (recipients
    # and on/off live in PCC Health -> Alert recipients, which is audited).
    "platform.monitoring_alert": TemplateDefault(
        subject="{{subject}}",
        body=(
            "{{summary}}\n\n"
            "This is an automated MyKhaya monitoring alert sent to Platform Control "
            "Centre administrators."
        ),
        allowed_variables=frozenset({"subject", "summary", "link"}),
        required_variables=frozenset({"subject", "summary"}),
        description="Sent to PCC administrators when automated monitoring confirms a "
        "service failure, recovery, or that monitoring itself has stopped.",
        module="platform",
        disableable=False,
        security_critical=False,
    ),
    # --- Calendar (in-app / push) --------------------------------------------
    # These four cover routers.calendar's per-event-member notifications
    # (Home-side) and notifications.calendar_shares' equivalent for external
    # calendar-share recipients — "updated"/"cancelled" wording is identical
    # between the two call sites, so they share one template each; the
    # "created" wording for a share recipient differs from the Home-side
    # "member added" wording (see calendar.event.shared_created below), so
    # that one stays separate. All four use channel=in_app: these
    # notifications are sent with one shared title/body across whichever of
    # in-app/push a recipient has enabled (see notifications.engine.notify),
    # so a single stored override channel covers both by design.
    "calendar.event.member_added": TemplateDefault(
        subject="Added to an event",
        body="{{actor_name}} added you to {{event_title}}. {{event_when}}.",
        allowed_variables=frozenset({"actor_name", "event_title", "event_when"}),
        description="Sent to a household member newly assigned to a Home calendar event.",
        module="calendar",
        channel=NotificationChannel.in_app,
    ),
    "calendar.event.member_removed": TemplateDefault(
        subject="Removed from an event",
        body="{{actor_name}} removed you from {{event_title}}.",
        allowed_variables=frozenset({"actor_name", "event_title"}),
        description="Sent to a household member removed from a Home calendar event.",
        module="calendar",
        channel=NotificationChannel.in_app,
    ),
    "calendar.event.updated": TemplateDefault(
        subject="Event updated",
        body="{{actor_name}} updated {{event_title}}. {{event_when}}.",
        allowed_variables=frozenset({"actor_name", "event_title", "event_when"}),
        description=(
            "Sent when a calendar event's details change — to assigned Home members and to "
            "external calendar-share recipients alike."
        ),
        module="calendar",
        channel=NotificationChannel.in_app,
    ),
    "calendar.event.cancelled": TemplateDefault(
        subject="Event cancelled",
        body="{{actor_name}} cancelled {{event_title}}.",
        allowed_variables=frozenset({"actor_name", "event_title"}),
        description=(
            "Sent when a calendar event is deleted — to assigned Home members and to "
            "external calendar-share recipients alike."
        ),
        module="calendar",
        channel=NotificationChannel.in_app,
    ),
    "calendar.event.shared_created": TemplateDefault(
        subject="New event",
        body="{{actor_name}} added {{event_title}}. {{event_when}}.",
        allowed_variables=frozenset({"actor_name", "event_title", "event_when"}),
        description="Sent to an external calendar-share recipient when a new event is added.",
        module="calendar",
        channel=NotificationChannel.in_app,
    ),
    "calendar.event.reminder": TemplateDefault(
        subject="{{event_title}}",
        body="{{event_title}} starts {{event_when}}{{event_location}}.",
        allowed_variables=frozenset({"event_title", "event_when", "event_location"}),
        description="Sent ahead of a calendar event, per its own reminder setting.",
        module="calendar",
        channel=NotificationChannel.in_app,
    ),
    # --- Household routines ---------------------------------------------------
    "routine.due": TemplateDefault(
        subject="{{routine_title}}",
        body="Don't forget: {{routine_title}}.",
        allowed_variables=frozenset({"routine_title"}),
        description=(
            "Fallback wording for a household routine reminder that has no custom "
            "description of its own (a routine with a description uses that verbatim "
            "instead — this template is never shown alongside one)."
        ),
        module="routines",
        channel=NotificationChannel.in_app,
    ),
    # --- Standalone reminders ---------------------------------------------------
    "reminder.due": TemplateDefault(
        subject="{{reminder_title}}",
        body="Reminder: {{reminder_title}}.",
        allowed_variables=frozenset({"reminder_title"}),
        description=(
            "A standalone Reminder's due (or repeat-nag) notification — the same "
            "wording is reused for every cadence tick until the reminder is "
            "completed."
        ),
        module="reminders",
        channel=NotificationChannel.in_app,
    ),
    # --- Daily briefing (wording fragments only — see briefing.py) -----------
    # Deliberately NOT templated: which events/meals/birthdays appear, their
    # ordering, the empty-day rotation, and the "+N more" overflow line —
    # those are computed, not copy, and stay in mykhaya.notifications.briefing
    # exactly as today. Only the two fixed, non-computed lines are exposed.
    "briefing.title": TemplateDefault(
        subject="You have {{count_phrase}} today.",
        body="You have {{count_phrase}} today.",
        allowed_variables=frozenset({"count_phrase"}),
        description=(
            "The daily briefing's heading. {{count_phrase}} is a pre-formatted phrase "
            'such as "3 events" or "1 event" — the count and pluralisation are computed '
            "by MyKhaya, not editable here."
        ),
        module="daily_briefing",
        channel=NotificationChannel.in_app,
    ),
    "briefing.intro": TemplateDefault(
        subject="Please take care of yourself!",
        body="Please take care of yourself!",
        allowed_variables=frozenset(),
        description="The daily briefing's fixed introduction line, shown above the day's items.",
        module="daily_briefing",
        channel=NotificationChannel.in_app,
    ),
    # --- Nudges summaries -------------------------------------------------
    # Daily Nudge Summary — see mykhaya.notifications.nudges.
    # deliver_daily_nudge_summary(). A user-configurable *morning* digest
    # ("what do I need to do today?"), entirely distinct from Daily Briefing
    # ("what's happening today?", briefing.title/briefing.intro above) and
    # from the *evening* nudges.evening_cleanup/nudges.day_complete below.
    # Keyed to match its notification_type ("daily_nudge_summary") exactly,
    # not namespaced under "nudges.", so PCC's titleCase(template_type)
    # display reads unambiguously as "Daily Nudge Summary" rather than
    # colliding in wording with Daily Briefing — see migration
    # 0059_rename_nudges_summary_template for the key's prior name.
    # {{count_summary}} is a pre-formatted, correctly-pluralised phrase
    # (e.g. "1 routine, 2 to-dos and 0 reminders") computed in the
    # notification service — this template engine only does plain
    # {{variable}} substitution with no conditional/plural support, so
    # raw counts are never interpolated directly into prose here.
    "daily_nudge_summary": TemplateDefault(
        subject="Your Nudges today",
        body="You have {{count_summary}} today.\n\n{{item_summary}}",
        allowed_variables=frozenset(
            {
                "user_display_name",
                "routine_count",
                "todo_count",
                "reminder_count",
                "total_count",
                "count_summary",
                "item_summary",
                "delivery_date",
                "deep_link",
            }
        ),
        description=(
            "Daily Nudge Summary: a morning digest of the recipient's outstanding "
            "Routines, Reminders and assigned To-dos for today, sent at their own "
            "configured Daily Nudge Summary time. Never sent on a day with nothing "
            "outstanding."
        ),
        module="nudges",
        channel=NotificationChannel.in_app,
    ),
    "nudges.evening_cleanup": TemplateDefault(
        subject="A quick evening tidy-up",
        body="You’ve got {{outstanding_count}} things still open today.\n\n{{summary}}",
        allowed_variables=frozenset(
            {
                "first_name",
                "outstanding_count",
                "routine_count",
                "todo_count",
                "overdue_count",
                "summary",
                "deep_link",
            }
        ),
        description="A calm summary of relevant outstanding Nudges at the end of the day.",
        module="nudges",
        channel=NotificationChannel.in_app,
    ),
    "nudges.day_complete": TemplateDefault(
        subject="You’re all caught up 🌿",
        body="Everything you needed to deal with today is done.",
        allowed_variables=frozenset({"first_name", "completed_count", "deep_link"}),
        description="A positive acknowledgement when the user's relevant Nudges are clear.",
        module="nudges",
        channel=NotificationChannel.in_app,
    ),
    # --- Birthdays --------------------------------------------------------
    # notifications.birthdays sends exactly two wording variants — never a
    # third — regardless of whether the birthday belongs to an adult user or
    # a child: the birthday person themself (self) sees one message, every
    # other household member (other) sees a different one naming them. The
    # *external* notify() notification_type stays the single, unchanged
    # "birthday_reminder" for both — preferences, idempotency keys and
    # existing delivery-log/analytics rows keyed on that string are
    # unaffected; only these two internal template keys are new.
    "birthday.reminder.self": TemplateDefault(
        subject="Happy Birthday!",
        body="Happy Birthday! We hope you have a wonderful day.",
        allowed_variables=frozenset(),
        description="Sent to a household member on their own birthday.",
        module="birthdays",
        channel=NotificationChannel.in_app,
    ),
    "birthday.reminder.other": TemplateDefault(
        subject="{{display_name}}'s birthday",
        body="Today is {{display_name}}'s birthday.",
        allowed_variables=frozenset({"display_name"}),
        description=(
            "Sent to everyone else in the household when it's a member's or child's birthday."
        ),
        module="birthdays",
        channel=NotificationChannel.in_app,
    ),
    # --- Lists ----------------------------------------------------------------
    "list_item_assigned": TemplateDefault(
        subject="List item assigned",
        body='{{actor_display_name}} assigned "{{item_name}}" to you on {{list_name}}.',
        allowed_variables=frozenset({"actor_display_name", "item_name", "list_name"}),
        description="Sent to a household member newly assigned a shared list item.",
        module="lists",
        channel=NotificationChannel.in_app,
    ),
    # --- Wishlists --------------------------------------------------------
    # {{recipient_scope}}/{{access_scope}} are pre-formatted by MyKhaya, not
    # independently editable here — a wishlist can be shared with a single
    # named recipient ("you") or with an entire Home ("your Home"), and the
    # wording needs to read naturally either way. Both call shapes use the
    # same notification_type/template, so this is one canonical template
    # covering both contexts rather than two near-duplicate keys.
    "wishlist_share_created": TemplateDefault(
        subject="Wishlist shared with {{recipient_scope}}",
        body='{{actor_display_name}} shared "{{wishlist_name}}" with {{recipient_scope}}.',
        allowed_variables=frozenset({"actor_display_name", "wishlist_name", "recipient_scope"}),
        description=(
            "Sent when a wishlist is shared with a specific person or made visible to a whole Home."
        ),
        module="wishlists",
        channel=NotificationChannel.in_app,
    ),
    "wishlist_share_revoked": TemplateDefault(
        subject="Wishlist access removed",
        body='{{actor_display_name}} removed {{access_scope}} access to "{{wishlist_name}}".',
        allowed_variables=frozenset({"actor_display_name", "wishlist_name", "access_scope"}),
        description=(
            "Sent when a wishlist share is revoked, or Home-wide visibility is turned off."
        ),
        module="wishlists",
        channel=NotificationChannel.in_app,
    ),
    # --- Meal plans -------------------------------------------------------
    # Deliberately NOT fully decomposed, matching the same principle as
    # Daily Briefing's briefing.title/briefing.intro: date-relativity
    # ("today" vs. a weekday name), capitalisation and the optional cook
    # attribution line are computed by mykhaya.notifications.meal_plans, not
    # copy — {{meal_date}}/{{meal_day}}/{{meal_slot_lower}}/{{meal_time}}/
    # {{cook_line}} are pre-formatted, not independently editable here.
    # meal_plan_removed's {{removal_reason}} covers two genuinely different
    # sentence shapes under one notification_type (the whole entry was
    # deleted, vs. you personally were unassigned from a still-existing
    # entry) — kept as one pre-composed phrase rather than forcing both into
    # an artificial shared sentence structure.
    "meal_plan_created": TemplateDefault(
        subject="{{meal_slot}} planned for {{meal_date}}",
        body="{{meal_name}}{{meal_time}}{{cook_line}}",
        allowed_variables=frozenset(
            {"meal_slot", "meal_date", "meal_name", "meal_time", "cook_line"}
        ),
        description="Sent to a meal plan entry's participants and cook when it is added.",
        module="meal_plans",
        channel=NotificationChannel.in_app,
    ),
    "meal_plan_updated": TemplateDefault(
        subject="{{meal_day}}'s {{meal_slot_lower}} changed",
        body="{{meal_name}}{{meal_time}}{{cook_line}}",
        allowed_variables=frozenset(
            {"meal_day", "meal_slot_lower", "meal_name", "meal_time", "cook_line"}
        ),
        description=("Sent to a meal plan entry's participants and cook when its details change."),
        module="meal_plans",
        channel=NotificationChannel.in_app,
    ),
    "meal_plan_removed": TemplateDefault(
        subject="{{removal_reason}}",
        body="{{meal_name}}{{meal_time}}{{cook_line}}",
        allowed_variables=frozenset({"removal_reason", "meal_name", "meal_time", "cook_line"}),
        description=(
            "Sent when a meal plan entry is deleted, or when a participant is removed "
            "from one that still exists for others."
        ),
        module="meal_plans",
        channel=NotificationChannel.in_app,
    ),
    # --- Home join requests -------------------------------------------------
    # Best-effort, not mandatory: a Home Admin who never sees this in-app is
    # still not locked out of the flow — the request stays fully visible from
    # Members/pending-requests regardless (see routers.home_join). Ordinary
    # disableable notification, not a MANDATORY_EMAIL_TYPES-style workflow.
    "home_join_request": TemplateDefault(
        subject="New Home join request",
        body="{{requester_display_name}} wants to join {{home_name}} using your Home join code.",
        allowed_variables=frozenset({"requester_display_name", "home_name"}),
        description="Sent to a Home Admin when someone requests to join using a join code.",
        module="households",
        channel=NotificationChannel.in_app,
    ),
    # --- App Themes (shown in the app, never sent) ----------------------------
    # The seasonal welcome sheet's wording (ADR 0015 amendment). It is part of
    # the theme, not a notification: rendered for the appearance answer only,
    # never delivered (deliverable=False). Edit it here in PCC; whether it is
    # shown is PCC -> Platform -> Themes.
    "theme.christmas.welcome": TemplateDefault(
        subject="It's Christmas! 🎄",
        body="Enjoy the {{theme_name}} Theme! 😊",
        allowed_variables=frozenset({"theme_name"}),
        description="Shown once per person each season on Home when PCC invites people to "
        "use the Christmas theme or turns it on automatically. Never sent as a notification.",
        module="app_themes",
        channel=NotificationChannel.in_app,
        disableable=False,
        deliverable=False,
    ),
}

for _template_type, _default in TEMPLATES.items():
    _unknown_required = _default.required_variables - _default.allowed_variables
    if _unknown_required:
        raise AssertionError(
            f"{_template_type}: required_variables {sorted(_unknown_required)} "
            "must be a subset of allowed_variables"
        )
del _template_type, _default, _unknown_required

# Realistic placeholder values for the Platform Admin preview/test-send actions — never
# real user data, since a preview must never leak anything from an actual account.
SAMPLE_VARIABLES: dict[str, dict[str, str]] = {
    "driveway_vehicle_report": {
        "user_first_name": "Jamie",
        "vehicle_name": "Peugeot e-208",
        "registration": "MK21 HYA",
        "report_type": "Full",
        "generated_date": "2026-11-17",
        "link": "https://app.example.test",
    },
    "platform.monitoring_alert": {
        "subject": "[MyKhaya DEV] Service Degraded: DVSA MOT History",
        "summary": (
            "Service: DVSA MOT History\nEnvironment: DEV\nStatus: Degraded\n"
            "Detected: 09/11/2026 19:25 UTC\nFailure: TLS or certificate failure\n"
            "Consecutive failures: 3\nLast successful check: 19:21 UTC"
        ),
        "link": "https://admin.example.test/health",
    },
    "legal_acceptance_confirmation": {
        "user_first_name": "Jamie",
        "document_name": "Terms & Conditions",
        "document_version": "1.0",
        "accepted_at": "8 November 2026, 12:00",
        "accepted_timezone": "Europe/London",
        "ip_address": "203.0.113.10",
        "acceptance_reference": "00000000-0000-0000-0000-000000000000",
        "support_email": "support@example.com",
    },
    "mfa_email_code": {"code": "123456"},
    "daily_nudge_summary": {
        "user_display_name": "Jamie",
        "routine_count": "2",
        "todo_count": "3",
        "reminder_count": "1",
        "total_count": "6",
        "count_summary": "2 routines, 3 to-dos and 1 reminder",
        "item_summary": "• Take Tablet\n• Sign school trip form",
        "delivery_date": "2026-01-01",
        "deep_link": "/settings/routines-reminders",
    },
    "nudges.evening_cleanup": {
        "first_name": "Jamie",
        "outstanding_count": "2",
        "routine_count": "1",
        "todo_count": "1",
        "overdue_count": "1",
        "summary": "Overdue\n• Call plumber",
        "deep_link": "/settings/routines-reminders",
    },
    "nudges.day_complete": {
        "first_name": "Jamie",
        "completed_count": "5",
        "deep_link": "/settings/routines-reminders",
    },
    "email_verification": {"link": "https://example.com/verify-email?token=SAMPLE-TOKEN"},
    "founding_beta_welcome": {
        "first_name": "Jamie",
        "home_name": "The Example Family",
        "link": "https://example.com/home",
    },
    "founding_beta_waitlist_confirmation": {
        "first_name": "Jamie",
        "link": "https://example.com/founding-beta",
    },
    "founding_beta_invitation": {
        "first_name": "Jamie",
        "link": "https://example.com/founding-beta?invitation=SAMPLE-TOKEN",
        "expires_at": "2026-12-31",
    },
    "password_reset": {"link": "https://example.com/reset-password?token=SAMPLE-TOKEN"},
    "password_setup": {"link": "https://example.com/setup-password?token=SAMPLE-TOKEN"},
    "account.sign_in_method_disconnected": {
        "user_first_name": "Jamie",
        "provider_name": "Apple",
        "disconnected_at": "10 November 2026, 09:30 UTC",
        "support_email": "support@example.com",
    },
    "household_invitation": {
        "inviter_display_name": "Jamie Example",
        "home_name": "The Example Family",
        "link": "https://example.com/register?invitation=SAMPLE-TOKEN",
        "expires_at": "2026-12-31",
    },
    "platform_administrator_invitation": {
        "inviter_display_name": "Jamie Example",
        "role": "Platform Administrator",
        "link": "https://admin.example.com/accept-invitation?token=SAMPLE-TOKEN",
        "expires_at": "2026-12-31",
    },
    "calendar_share_invitation": {
        "inviter_display_name": "Jamie Example",
        "home_name": "The Example Family",
        "calendar_name": "School",
        "permission": "Can view",
        "link": "https://example.com/calendar-shares/accept?token=SAMPLE-TOKEN",
        "expires_at": "2026-12-31",
    },
    "calendar_share_accepted": {
        "recipient_display_name": "Margaret Example",
        "calendar_name": "School",
    },
    "calendar_share_declined": {
        "recipient_display_name": "Margaret Example",
        "calendar_name": "School",
    },
    "calendar_share_revoked": {
        "home_name": "The Example Family",
        "calendar_name": "School",
    },
    "calendar.event.member_added": {
        "actor_name": "Megan",
        "event_title": "School Trip",
        "event_when": "Friday, 28 August at 09:00",
    },
    "calendar.event.member_removed": {
        "actor_name": "Megan",
        "event_title": "School Trip",
    },
    "calendar.event.updated": {
        "actor_name": "Megan",
        "event_title": "School Trip",
        "event_when": "Friday, 28 August at 09:00",
    },
    "calendar.event.cancelled": {
        "actor_name": "Megan",
        "event_title": "School Trip",
    },
    "calendar.event.shared_created": {
        "actor_name": "Megan",
        "event_title": "School Trip",
        "event_when": "Friday, 28 August at 09:00",
    },
    "calendar.event.reminder": {
        "event_title": "School Trip",
        "event_when": "at 09:00",
        "event_location": " at Riverside School",
    },
    "routine.due": {"routine_title": "Put the bins out"},
    "reminder.due": {"reminder_title": "Call the dentist"},
    "briefing.title": {"count_phrase": "3 events"},
    "briefing.intro": {},
    "birthday.reminder.self": {},
    "birthday.reminder.other": {"display_name": "Megan"},
    "list_item_assigned": {
        "actor_display_name": "Megan",
        "item_name": "Milk",
        "list_name": "Weekly shop",
    },
    "wishlist_share_created": {
        "actor_display_name": "Megan",
        "wishlist_name": "Birthday ideas",
        "recipient_scope": "you",
    },
    "wishlist_share_revoked": {
        "actor_display_name": "Megan",
        "wishlist_name": "Birthday ideas",
        "access_scope": "your",
    },
    "meal_plan_created": {
        "meal_slot": "Dinner",
        "meal_date": "Friday",
        "meal_name": "Lasagne",
        "meal_time": " at 18:30",
        "cook_line": "\nMegan is cooking",
    },
    "meal_plan_updated": {
        "meal_day": "Friday",
        "meal_slot_lower": "dinner",
        "meal_name": "Lasagne",
        "meal_time": " at 18:30",
        "cook_line": "\nMegan is cooking",
    },
    "meal_plan_removed": {
        "removal_reason": "Friday's dinner was removed",
        "meal_name": "Lasagne",
        "meal_time": " at 18:30",
        "cook_line": "",
    },
    "home_join_request": {
        "requester_display_name": "Megan",
        "home_name": "The Example Family",
    },
    "support.ticket.received": {
        "reference": "MK-1042",
        "ticket_type": "support request",
        "subject": "Account help",
    },
    "support.ticket.new_for_team": {
        "environment": "DEV",
        "reference": "MK-1042",
        "subject": "Account help",
        "ticket_type": "support request",
        "priority": "Normal",
        "submitted_at": "10 November 2026, 09:30 UTC",
        "link": "https://admin.example.test/support/tickets/00000000-0000-0000-0000-000000000000",
    },
    "support.ticket.reply": {
        "reference": "MK-1042",
        "subject": "Account help",
        "reply_text": "Thanks for getting in touch. We can help with that.",
    },
    "support.ticket.resolved": {
        "reference": "MK-1042",
        "subject": "Account help",
    },
    "support.ticket.follow_up": {
        "reference": "MK-1042",
        "ticket_type": "support request",
        "subject": "Account help",
        "reply_text": "Still seeing this after the last update — any news?",
    },
    "theme.christmas.welcome": {"theme_name": "Christmas"},
}
