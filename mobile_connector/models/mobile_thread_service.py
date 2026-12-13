"""The conversation on a record (Odoo's chatter) for the app (API 1.25).

Read the whole history, answer, log an internal note, mention a colleague and send photos, on any record that has
a chatter: a time off request, a purchase order, a delivery, a custom model. Everything goes through Odoo's own
`message_post`, so the web chatter shows the same thread, followers are notified as on the web, and a mention
lands in the colleague's Inbox (and on their phone, through the Inbox push of `mail_thread.py`).
"""
import base64
import binascii
import re

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import html2plaintext, plaintext2html

PAGE = 30
PAGE_MAX = 100
BODY_MAX = 5000
FILES_MAX = 5
FILE_BYTES_MAX = 10 * 1024 * 1024
MENTIONS_MAX = 8
KINDS = ('note', 'message')
# The field report (API 1.27): photos before / after the work and the customer's signature, each an internal note of
# its own kind (a marker in the body would be stripped by the sanitizer).
REPORT_SUBTYPES = {
    'before': 'mobile_connector.mt_photos_before',
    'after': 'mobile_connector.mt_photos_after',
    'signature': 'mobile_connector.mt_signature',
}
# Work done at the customer's: tasks, maintenance, repairs, tickets. Modules may add theirs (`_report_models`).
REPORT_MODELS = ('project.task', 'maintenance.request', 'repair.order', 'helpdesk.ticket')
SIGNER_MAX = 120
LINK = re.compile(r'<a\b[^>]*>(.*?)</a>', re.I | re.S)
BLANK_LINES = re.compile(r'\n{3,}')


def message_text(html):
    """The text of a message for the app. `html2plaintext` turns each link into a footnote ("@Name [1] ... [1] /web#...");
    a mention or a link reads as its own text instead."""
    text = html2plaintext(LINK.sub(r'\1', str(html or '')))
    return BLANK_LINES.sub('\n\n', text).strip()


class MobileThreadService(models.AbstractModel):
    _name = 'mobile.thread.service'
    _description = 'Mobile Record Conversation'

    # ------------------------------------------------------------------
    # Access
    # ------------------------------------------------------------------

    @api.model
    def _has_access(self, record, mode):
        if hasattr(record, 'has_access'):  # Odoo 18+
            return record.has_access(mode)
        try:  # Odoo 17
            record.check_access_rights(mode)
            record.check_access_rule(mode)
            return True
        except AccessError:
            return False

    @api.model
    def _can_post(self, record):
        """The right the web chatter asks for to post (write on the document, or read where the model allows it)."""
        if not hasattr(record, 'message_post'):
            return False
        return self._has_access(record, getattr(type(record), '_mail_post_access', 'write'))

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------

    @api.model
    def _kind(self, message, note_subtype):
        if message.message_type in ('comment', 'email', 'email_outgoing'):
            internal = (message.subtype_id == note_subtype or getattr(message, 'is_internal', False)
                        or message.subtype_id.internal)
            return 'note' if internal else 'message'
        return 'system'

    @api.model
    def _tracking(self, message):
        """"Status: To approve → Approved" lines of a system message; the format moved between versions."""
        trackings = message.sudo().tracking_value_ids if 'tracking_value_ids' in message._fields else None
        if not trackings or not hasattr(trackings, '_tracking_value_format'):
            return []
        try:
            formatted = trackings._tracking_value_format()
        except Exception:  # a tracking the server cannot format must not hide the thread
            return []

        def text(value):
            value = value.get('value') if isinstance(value, dict) else value
            if value in (None, False, ''):
                return ''
            return '%g' % value if isinstance(value, float) else str(value)

        lines = []
        for item in formatted:
            info = item.get('fieldInfo') or item
            if info.get('isPropertyField'):
                continue
            lines.append({
                'field': info.get('changedField') or '',
                'old': text(item.get('oldValue')),
                'new': text(item.get('newValue')),
            })
        return lines

    @api.model
    def _serialize(self, message, note_subtype):
        author = message.author_id
        body = message_text(message.body)
        kind = self._kind(message, note_subtype)
        tracking = self._tracking(message) if kind == 'system' else []
        if kind == 'system' and not body and not tracking and message.subtype_id:
            body = message.subtype_id.description or message.subtype_id.name or ''
        return {
            'id': message.id,
            'kind': kind,
            'author': {'id': author.id, 'name': author.display_name or ''} if author else False,
            'is_mine': bool(author) and author == self.env.user.partner_id,
            'date': fields.Datetime.to_string(message.date),
            'body': body,
            'tracking': tracking,
            'attachments': [{'id': a.id, 'name': a.name or '', 'mimetype': a.mimetype or ''}
                            for a in message.sudo().attachment_ids],
        }

    @api.model
    def _recipients(self, record):
        """Followers outside the company (customers, vendors): a message, unlike a note, is emailed to them."""
        if 'message_partner_ids' not in record._fields:
            return []
        me = self.env.user.partner_id
        partners = record.sudo().message_partner_ids.filtered(
            lambda p: p != me and not any(not user.share for user in p.user_ids))
        return partners.mapped('display_name')

    @api.model
    def _localize_creation(self, record, messages):
        """"Contact created" is written once, in the language of who created the record (often English for records made
        by an import or the administrator): read in the reader's language instead (API 1.27)."""
        if not hasattr(record, '_creation_message') or not any(m['kind'] == 'system' for m in messages):
            return
        try:
            mine = message_text(record._creation_message())
            written = {message_text(record.with_context(lang=lang)._creation_message())
                       for lang, _name in self.env['res.lang'].get_installed()}
        except Exception:  # a module's own creation message that cannot be computed here: leave the text as is
            return
        for message in messages:
            if message['kind'] == 'system' and message['body'] in written:
                message['body'] = mine

    @api.model
    def _mobile_thread(self, record, before_id=None, limit=PAGE):
        """Newest first, `before_id` for the next (older) page."""
        limit = max(1, min(int(limit or PAGE), PAGE_MAX))
        if 'message_ids' not in record._fields:
            return {'messages': [], 'has_more': False, 'can_post': False, 'recipients': [],
                    'display_name': record.display_name}
        domain = [('model', '=', record._name), ('res_id', '=', record.id),
                  ('message_type', '!=', 'user_notification')]
        if before_id:
            domain.append(('id', '<', int(before_id)))
        # Rules of mail.message apply: an internal note stays hidden from a portal user, as on the web.
        messages = self.env['mail.message'].search(domain, limit=limit + 1, order='id desc')
        note_subtype = self.env.ref('mail.mt_note', raise_if_not_found=False)
        shown = [m for m in messages[:limit] if m.body or m.attachment_ids or m.subtype_id
                 or ('tracking_value_ids' in m._fields and m.sudo().tracking_value_ids)]
        serialized = [self._serialize(m, note_subtype) for m in shown]
        self._localize_creation(record, serialized)
        # An automatic line with nothing to read (a follower added...): left out, not an empty bubble.
        serialized = [m for m in serialized if m['kind'] != 'system' or m['body'] or m['tracking'] or m['attachments']]
        return {
            'display_name': record.display_name,
            'messages': serialized,
            'has_more': len(messages) > limit,
            'can_post': self._can_post(record),
            'recipients': self._recipients(record),
            'report': self._mobile_report(record),
        }

    # ------------------------------------------------------------------
    # Writing
    # ------------------------------------------------------------------

    @api.model
    def _mention_html(self, body, partners):
        """The text as Odoo's composer writes it: `@Name` becomes the link the web shows as a mention."""
        html = plaintext2html(body)
        mentioned = self.env['res.partner']
        for partner in partners:
            name = partner.name or ''  # what the web composer writes after @
            plain = escape('@' + name)
            if not name or plain not in html:
                continue
            link = Markup(
                '<a href="/web#model=res.partner&amp;id=%s" class="o_mail_redirect" data-oe-id="%s" '
                'data-oe-model="res.partner" target="_blank">%s</a>') % (partner.id, partner.id, '@' + name)
            html = Markup(html.replace(plain, link))
            mentioned |= partner
        return html, mentioned

    @api.model
    def _files(self, files):
        if not files:
            return []
        if not isinstance(files, list) or len(files) > FILES_MAX:
            raise UserError(_('Send %(max)s files at most at once.', max=FILES_MAX))
        result = []
        for item in files:
            if not isinstance(item, dict) or not item.get('datas'):
                raise UserError(_('A file is empty.'))
            try:
                raw = base64.b64decode(item['datas'], validate=True)
            except (binascii.Error, ValueError, TypeError):
                raise UserError(_('A file could not be read.'))
            if len(raw) > FILE_BYTES_MAX:
                raise UserError(_('A file is larger than %(size)s MB.', size=FILE_BYTES_MAX // (1024 * 1024)))
            result.append((str(item.get('name') or 'photo.jpg')[:200], raw))
        return result

    @api.model
    def _mobile_post(self, record, body=None, kind='note', partner_ids=None, files=None):
        """Post like the web composer: `note` (internal, "Log note") or `message` ("Send message": followers,
        customers included, are notified). Mentioned colleagues are notified in both cases."""
        if kind not in KINDS:
            raise UserError(_('Choose a note or a message.'))
        body = (body or '').strip()
        attachments = self._files(files)
        if not body and not attachments:
            raise UserError(_('Write something or add a photo.'))
        if len(body) > BODY_MAX:
            raise UserError(_('The text is too long (%(max)s characters at most).', max=BODY_MAX))
        if not self._can_post(record):
            raise AccessError(_('You cannot write on this record.'))
        ids = [int(i) for i in (partner_ids or []) if str(i).isdigit()][:MENTIONS_MAX]
        # Only colleagues can be mentioned (what the mention search offers).
        partners = self.env['res.users'].search([('partner_id', 'in', ids), ('share', '=', False)]).partner_id
        html, mentioned = self._mention_html(body, partners) if body else (Markup(''), partners.browse())
        message = record.message_post(
            body=html, message_type='comment', partner_ids=mentioned.ids, attachments=attachments,
            subtype_xmlid='mail.mt_note' if kind == 'note' else 'mail.mt_comment')
        return self._serialize(message, self.env.ref('mail.mt_note', raise_if_not_found=False))

    # ------------------------------------------------------------------
    # Field report: photos before / after, the customer's signature
    # ------------------------------------------------------------------

    @api.model
    def _report_models(self):
        return REPORT_MODELS

    @api.model
    def _report_subtypes(self):
        return {stage: self.env.ref(xmlid, raise_if_not_found=False) for stage, xmlid in REPORT_SUBTYPES.items()}

    @api.model
    def _mobile_report(self, record):
        """What the report of the work has so far, or False on a record that has none (an invoice, a time off).
        Read from the chatter: the web shows the same photos and signature, and nothing else has to be stored."""
        if record._name not in self._report_models() or 'message_ids' not in record._fields:
            return False
        subtypes = self._report_subtypes()
        by_subtype = {subtype.id: stage for stage, subtype in subtypes.items() if subtype}
        messages = self.env['mail.message'].search([
            ('model', '=', record._name), ('res_id', '=', record.id), ('subtype_id', 'in', list(by_subtype))],
            order='id desc', limit=200)
        report = {'before': [], 'after': [], 'signature': False}
        for message in messages:
            stage = by_subtype[message.subtype_id.id]
            attachments = message.sudo().attachment_ids
            if stage == 'signature':
                if not report['signature']:  # signed again: the last one counts
                    report['signature'] = {
                        'by': self._signer_of(message),
                        'date': fields.Datetime.to_string(message.date),
                        'attachment_id': attachments[:1].id or False,
                    }
            else:
                report[stage] += [{'id': a.id, 'name': a.name or '', 'mimetype': a.mimetype or ''}
                                  for a in attachments]
        partner = record.partner_id if 'partner_id' in record._fields else None
        if not partner and 'project_id' in record._fields:
            partner = record.project_id.partner_id
        report['signer'] = (partner.commercial_partner_id.name if partner else '') or ''
        report['can_add'] = self._can_post(record)
        return report

    @api.model
    def _signer_of(self, message):
        # The name typed by the customer is the attachment's name: "signature - <name>.png".
        attachment = message.sudo().attachment_ids[:1]
        name = (attachment.name or '')
        if name.startswith('signature - ') and name.endswith('.png'):
            return name[len('signature - '):-len('.png')]
        return ''

    @api.model
    def _report_check(self, record):
        if record._name not in self._report_models():
            raise UserError(_('This record has no field report.'))
        if not self._can_post(record):
            raise AccessError(_('You cannot write on this record.'))

    @api.model
    def _mobile_report_photos(self, record, stage, files):
        """Photos taken before or after the work, an internal note with the photos on the record."""
        self._report_check(record)
        if stage not in ('before', 'after'):
            raise UserError(_('Choose photos before or after the work.'))
        attachments = self._files(files)
        if not attachments:
            raise UserError(_('Take a photo first.'))
        body = _('Photos before the work') if stage == 'before' else _('Photos after the work')
        record.message_post(body=body, message_type='comment', attachments=attachments,
                            subtype_id=self._report_subtypes()[stage].id)
        return self._mobile_report(record)

    @api.model
    def _mobile_report_sign(self, record, signer, signature):
        """The customer signs on the phone to confirm the work: the signature (PNG) and their name on the record."""
        self._report_check(record)
        signer = ' '.join(str(signer or '').split())[:SIGNER_MAX]
        if not signer:
            raise UserError(_('Write the name of the person who signs.'))
        if not isinstance(signature, dict):
            raise UserError(_('The signature is empty.'))
        png = base64.b64decode(self.env['mobile.form.spec']._signature_png(signature))
        record.message_post(
            body=_('Work confirmed by %(name)s (signature attached).', name=signer), message_type='comment',
            attachments=[('signature - %s.png' % signer.replace('/', '-'), png)],
            subtype_id=self._report_subtypes()['signature'].id)
        return self._mobile_report(record)

    @api.model
    def _mobile_mentions(self, record, search=''):
        """Colleagues to mention (internal users of the company), who can read the record or not: Odoo notifies
        them anyway, as the web composer does."""
        domain = [('share', '=', False), ('id', '!=', self.env.uid)]
        search = (search or '').strip()
        if search:
            domain.append(('name', 'ilike', search))
        users = self.env['res.users'].search(domain, limit=MENTIONS_MAX, order='name')
        return [{'partner_id': u.partner_id.id, 'name': u.partner_id.name or u.name} for u in users]
