"""Send a document to the customer from the phone (API 1.26): the link of Odoo's customer portal.

The way Odoo's own "Share" does it: the customer opens the quotation, the order or the invoice online (and signs or
pays it there when the company allows it), no PDF to download and attach. The app hands the link to the phone's share
sheet (Zalo, e-mail, messages).
"""
from odoo import _, api, models
from odoo.exceptions import UserError


class MobileRecordViewer(models.AbstractModel):
    _inherit = 'mobile.record.viewer'

    @api.model
    def _mobile_can_share(self, record):
        return 'access_token' in record._fields and hasattr(record, 'get_portal_url')

    @api.model
    def _mobile_share(self, record):
        """{url, title} of the record's portal page, with its access token; a record without one is refused."""
        if not self._mobile_can_share(record):
            raise UserError(_('This document cannot be shared with a link.'))
        url = record.get_base_url() + record.get_portal_url()
        self._mobile_shared(record)
        return {'url': url, 'title': record.display_name}

    @api.model
    def _mobile_shared(self, record):
        """After the link went out: modules mark the document as sent (a quotation: "Quotation Sent")."""
