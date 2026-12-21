from odoo import models


class MailThread(models.AbstractModel):
    _inherit = "mail.thread"

    def _notify_get_recipients_classify(self, message, recipients_data,
                                        model_description, msg_vals=None):
        """Only internal users get the "View <document>" button.

        For anyone else it opens Odoo's own portal, which clients do not
        use: they work in MySAE.
        """
        groups = super()._notify_get_recipients_classify(
            message, recipients_data, model_description, msg_vals=msg_vals)
        for group in groups:
            if group.get("notification_group_name") != "user":
                group["has_button_access"] = False
        return groups
