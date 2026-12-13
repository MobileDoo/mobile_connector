from odoo import http
from odoo.http import request

from .utils import mobile_route, require_access


class MobileDashboardController(http.Controller):

    @mobile_route('/mobile/api/v1/dashboard')
    def dashboard(self, payload):
        """The overview cards (module-declared, computed with the user's rights).

        `card_kinds` (optional, API 1.20): the kinds of card beyond `count` and `amount` that this app version can draw
        (`list`). A kind the app did not list is never sent, so an older app keeps working.
        """
        require_access('dashboard', 'view')
        kinds = payload.get('card_kinds')
        kinds = [k for k in kinds if isinstance(k, str)] if isinstance(kinds, list) else []
        data = request.env['mobile.dashboard.service'].with_context(mobile_card_kinds=kinds)._mobile_dashboard()
        return {key: value for key, value in data.items() if not key.startswith('_')}
