import copy
import logging
import re
from email.utils import formataddr, getaddresses, make_msgid

from lxml import html as lxml_html

from odoo import api, models
from odoo.tools import email_normalize, html2plaintext

_logger = logging.getLogger(__name__)

PARAM_MODE = "sae_mail.mode"
PARAM_ALLOWLIST = "sae_mail.allowlist"
PARAM_REDIRECT = "sae_mail.redirect_to"
RECIPIENT_HEADERS = ("To", "Cc", "Bcc")
TRAILING_POWERED_BY = re.compile(r"\s*powered\s+by\s*$", re.IGNORECASE)


class IrMailServer(models.Model):
    _inherit = "ir.mail_server"

    def build_email(self, email_from, email_to, subject, body, email_cc=None, email_bcc=None,
                    reply_to=False, attachments=None, message_id=None, references=None,
                    object_id=False, subtype="plain", headers=None, body_alternative=None,
                    subtype_alternative="plain"):
        """Strip Odoo's "Powered by Odoo" strip from every HTML email,
        whatever template or layout produced it."""
        if subtype == "html":
            cleaned = self._sae_strip_odoo_branding(body)
            if cleaned is not body:
                body = cleaned
                if body_alternative and subtype_alternative == "plain":
                    body_alternative = html2plaintext(body)
        return super().build_email(
            email_from, email_to, subject, body, email_cc=email_cc, email_bcc=email_bcc,
            reply_to=reply_to, attachments=attachments, message_id=message_id,
            references=references, object_id=object_id, subtype=subtype, headers=headers,
            body_alternative=body_alternative, subtype_alternative=subtype_alternative,
        )

    @api.model
    def _sae_strip_odoo_branding(self, body):
        """Remove links to odoo.com and the "Powered by" text around them.

        When the link sits alone in a strip (a row or table whose whole
        text is "Powered by Odoo"), the whole strip goes. Returns ``body``
        itself when there is nothing to remove.
        """
        if not body or "odoo.com" not in body:
            return body
        root = lxml_html.fromstring(str(body))
        links = root.xpath('//a[contains(@href, "odoo.com")]')
        if not links:
            return body

        def text(el):
            return " ".join(el.text_content().split()).lower()

        for link in links:
            if link is not root and root not in link.iterancestors():
                continue  # already removed with an earlier strip
            node, parent = link, link.getparent()
            while parent is not None and parent is not root and text(parent) in ("odoo", "powered by odoo"):
                node, parent = parent, parent.getparent()
            if node is link and parent is not None:
                previous = link.getprevious()
                if previous is not None:
                    previous.tail = TRAILING_POWERED_BY.sub("", previous.tail or "")
                else:
                    parent.text = TRAILING_POWERED_BY.sub("", parent.text or "")
            if node is root:
                return ""
            node.drop_tree()
        return lxml_html.tostring(root, encoding="unicode")

    @api.model
    def send_email(self, message, *args, **kwargs):
        """Every outgoing Odoo email passes through here.

        Unless ``sae_mail.mode`` is ``off``, recipients that are not on
        ``sae_mail.allowlist`` never get the email: their copy goes to
        ``sae_mail.redirect_to`` instead (or is dropped when no redirect
        address is set).
        """
        outgoing = self._sae_mail_guard(message)
        if outgoing is None:
            return super().send_email(message, *args, **kwargs)
        message_id = message["Message-Id"]
        # Recipient headers are already filtered, so lift mail.mail's
        # envelope pre-validation: it would drop the redirect address.
        server = self.with_context(send_validated_to=False)
        for guarded in outgoing:
            message_id = super(IrMailServer, server).send_email(guarded, *args, **kwargs)
        return message_id

    @api.model
    def _sae_mail_guard(self, message):
        """Return None to send ``message`` unchanged, else the list of
        messages to send instead (may be empty)."""
        params = self.env["ir.config_parameter"].sudo()
        if (params.get_param(PARAM_MODE) or "").strip().lower() == "off":
            return None

        addresses, domains = self._sae_mail_allowlist(params.get_param(PARAM_ALLOWLIST))
        # Same envelope pre-validation as base _prepare_email_message: a
        # header address outside it would not be sent to anyway.
        validated = {email_normalize(a) for a in self.env.context.get("send_validated_to") or []}

        def allowed(address):
            normalized = email_normalize(address)
            return bool(normalized) and (
                normalized in addresses or normalized.rsplit("@", 1)[1] in domains
            )

        recipients = {
            header: [
                (name, address)
                for name, address in getaddresses([str(v) for v in message.get_all(header, [])])
                if address and (not validated or email_normalize(address) in validated)
            ]
            for header in RECIPIENT_HEADERS
        }
        blocked = [
            address
            for pairs in recipients.values()
            for _name, address in pairs
            if not allowed(address)
        ]
        if not blocked:
            return None

        outgoing = []
        kept = {
            header: [(n, a) for n, a in pairs if allowed(a)]
            for header, pairs in recipients.items()
        }
        if any(kept.values()):
            allowed_copy = copy.deepcopy(message)
            for header, pairs in kept.items():
                del allowed_copy[header]
                if pairs:
                    allowed_copy[header] = ", ".join(formataddr(p) for p in pairs)
            outgoing.append(allowed_copy)

        redirect_to = email_normalize(params.get_param(PARAM_REDIRECT) or "")
        if redirect_to:
            redirected = copy.deepcopy(message)
            for header in (*RECIPIENT_HEADERS, "X-Forge-To", "Subject", "Message-Id"):
                del redirected[header]
            redirected["To"] = redirect_to
            redirected["Subject"] = "[Redirected from %s] %s" % (
                ", ".join(blocked), str(message["Subject"] or ""))
            redirected["X-SAE-Original-Recipients"] = ", ".join(blocked)
            # Own Message-Id: the redirect inbox may also get the allowed copy.
            redirected["Message-Id"] = make_msgid()
            outgoing.append(redirected)
            _logger.info("sae_mail: redirected %s to %s", blocked, redirect_to)
        else:
            _logger.warning("sae_mail: dropped %s (no %s set)", blocked, PARAM_REDIRECT)
        return outgoing

    @api.model
    def _sae_mail_allowlist(self, raw):
        """Parse the allowlist: ``name@x.com`` allows one address,
        ``x.com`` or ``@x.com`` a whole domain. Comma, semicolon or
        whitespace separated; case-insensitive."""
        addresses, domains = set(), set()
        for entry in (raw or "").replace(",", " ").replace(";", " ").split():
            entry = entry.strip().lower()
            if "@" in entry.lstrip("@"):
                normalized = email_normalize(entry)
                if normalized:
                    addresses.add(normalized)
            elif entry.lstrip("@"):
                domains.add(entry.lstrip("@"))
        return addresses, domains
