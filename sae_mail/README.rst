=========
SAE Mail
=========

Outbound email guard. Every email Odoo sends passes through
``ir.mail_server.send_email``; this module checks each recipient there, so it
covers core Odoo, custom modules and future modules alike.

How it works
============

Unless the guard is switched off:

* Recipients on the allowlist get the email as normal.
* Every other recipient is removed. One copy goes to the redirect address
  instead, with the original recipients in the subject
  (``[Redirected from client@example.com] ...``) and in the
  ``X-SAE-Original-Recipients`` header.
* If an email has both kinds of recipient, the allowed recipients get a copy
  that lists only them, so blocked addresses are never shown to anyone else.
* If no redirect address is set, blocked recipients are dropped (logged as a
  warning).

Settings
========

System Parameters (Settings > Technical > System Parameters):

``sae_mail.mode``
    ``allowlist`` (set on install) or ``off``. Any value other than ``off``,
    or a missing parameter, keeps the guard on.

``sae_mail.allowlist``
    Comma, semicolon or space separated. ``name@example.com`` allows one
    address; ``example.com`` or ``@example.com`` allows a whole domain.
    Not case-sensitive.

``sae_mail.redirect_to``
    One address that receives the redirected copies.

Staging keeps ``allowlist`` permanently. Only the live production database
sets ``sae_mail.mode`` to ``off``.

Portal invite email
===================

Granting portal access (Contacts > Action > Grant portal access) sends
Odoo's "Portal: User Invite" template. This module replaces it: the email
names MySAE only and sends the person to MySAE's "Forgot password" page
(``https://portal.mysae.net/forgot-password``), where they get a MySAE link
to choose a password. It contains no Odoo link or branding.

The override sets the template's ``noupdate`` flag back afterwards, so
upgrading ``portal`` does not restore the Odoo text. Edits made in the UI are
overwritten when ``sae_mail`` is upgraded.

No Odoo branding
================

- Every HTML email is checked just before it is built: links to odoo.com
  and the "Powered by" text around them are removed (the whole grey strip
  when it holds nothing else). The plain-text part is regenerated.
- The notification layouts lose the "Powered by Odoo | Unfollow" line and
  show the company logo at the top.
- The "View <document>" button is shown to internal users only; for
  anyone else it opened Odoo's portal, which clients do not use.
- The password reset email sends portal users to MySAE's "Forgot
  password" page; staff keep Odoo's reset link.
- The security alert (login, password or email changed) does the same for
  its "Resetting your password" link and drops the 2FA tip (it linked to
  odoo.com).

The logo is the company logo in Settings > Companies. Change it there and
every email follows.

Not covered
===========

Emails that MySAE sends itself (for example portal invites) do not go through
Odoo, so this guard does not apply to them.
