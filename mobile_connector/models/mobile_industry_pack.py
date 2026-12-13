"""Industry packs: ready-made home screens for a whole kind of business (Mobile App > Industry Packs).

A pack creates, for the Odoo apps of the industry that are installed, the record lists ("My ..."), KPIs and quick
actions of the Home Screen, and two Role Layouts (people who work in the app / managers) that show them together with
the grid of Odoo apps. Nothing is hard-wired: everything is ordinary configuration (Home Screen items, Role Layouts)
that can be changed afterwards; applying a pack again updates it. Apps that are not installed are skipped.
"""
from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

# model, (group of the people who work in it, group of the managers), items, layouts' blocks.
# Item: (kind, name, model, domain, icon, color) - lists and KPIs; ('shortcut', name, model, icon, color) opens the
# Odoo menu of the model's list.
PACKS = {
    'manufacturing': {
        'label': 'Manufacturing',
        'model': 'mrp.production',
        'groups': ('mrp.group_mrp_user', 'mrp.group_mrp_manager'),
        'items': [
            ('list', 'My manufacturing orders', 'mrp.production',
             "[('state', 'in', ['confirmed', 'progress']), ('user_id', '=', uid)]", 'factory', 'indigo'),
            ('list', 'Work orders in progress', 'mrp.workorder', "[('state', '=', 'progress')]", 'cog-play', 'teal'),
            ('kpi', 'Manufacturing orders in progress', 'mrp.production', "[('state', '=', 'progress')]",
             'factory', 'indigo'),
            ('kpi', 'Manufacturing orders to start', 'mrp.production', "[('state', '=', 'confirmed')]",
             'clipboard-clock-outline', 'amber'),
            ('shortcut', 'Report a fault', 'maintenance.request', 'wrench-outline', 'rose'),
            ('shortcut', 'Work orders', 'mrp.workorder', 'cog-outline', 'teal'),
        ],
        # The app's own screens of the industry, when their module is installed (mobile_mrp): a tab and a tile for the
        # people, a tile for the managers. A menu shortcut to the same records is then left out.
        'native': {'workorders': 'mrp.workorder'},
        # Not on the home of the people of the shop floor: a manufacturing order is "mine" for whoever is responsible
        # for it (the foreman), so the list stayed empty for a worker; their work orders are the Work orders tab.
        'people_skip': {'My manufacturing orders', 'Work orders in progress'},
    },
    'services': {
        'label': 'Services',
        'model': 'project.task',
        'groups': ('project.group_project_user', 'project.group_project_manager'),
        'items': [
            ('list', 'My open tasks', 'project.task', "[('user_ids', 'in', [uid]), ('state', 'not in', ['1_done', '1_canceled'])]",
             'checkbox-marked-circle-outline', 'indigo'),
            ('kpi', 'Open tasks', 'project.task', "[('state', 'not in', ['1_done', '1_canceled'])]", 'clipboard-text-outline', 'indigo'),
            ('kpi', 'Overdue tasks', 'project.task',
             "[('state', 'not in', ['1_done', '1_canceled']), ('date_deadline', '<', current_date)]", 'alarm', 'rose'),
            ('shortcut', 'Log time', 'account.analytic.line', 'timer-outline', 'green'),
            ('shortcut', 'Tasks', 'project.task', 'format-list-checks', 'indigo'),
        ],
        'native': {'tasks': 'project.task'},
    },
    'education': {
        'label': 'Education & training',
        'model': 'event.event',
        'groups': ('event.group_event_user', 'event.group_event_manager'),
        'items': [
            ('list', 'Upcoming classes and events', 'event.event', "[('date_end', '>=', current_date)]",
             'school-outline', 'violet'),
            ('kpi', 'Upcoming classes and events', 'event.event', "[('date_end', '>=', current_date)]",
             'school-outline', 'violet'),
            ('kpi', 'Registrations to confirm', 'event.registration', "[('state', '=', 'draft')]",
             'account-clock-outline', 'amber'),
            ('shortcut', 'Registrations', 'event.registration', 'account-check-outline', 'teal'),
            ('shortcut', 'Classes and events', 'event.event', 'calendar-star', 'violet'),
        ],
    },
}

# Pack shortcuts that open the empty form of their menu (a report is written, not looked up).
NEW_SHORTCUTS = {'Report a fault', 'Log time'}

# Lists of "today in my team", for the managers' layout only (the people layout keeps its own work).
TEAM_ITEMS = [
    ('list', 'Away today', 'hr.leave',
     "[('state', '=', 'validate'), ('date_from', '<=', datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')), "
     "('date_to', '>=', datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))]", 'beach', 'amber'),
]
TEAM_BY_INDUSTRY = {
    'manufacturing': [('list', 'Late manufacturing orders', 'mrp.production',
                       "[('state', 'in', ['confirmed', 'progress']), "
                       "('date_deadline', '<', datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))]",
                       'alarm', 'rose')],
    'services': [('list', 'Overdue tasks', 'project.task',
                  "[('state', 'not in', ['1_done', '1_canceled']), ('date_deadline', '<', current_date)]", 'alarm', 'rose')],
    'education': [('list', 'Classes today', 'event.event',
                   "[('date_begin', '<=', current_date + ' 23:59:59'), ('date_end', '>=', current_date)]",
                   'school-outline', 'violet')],
}

# What every role needs besides the work of the industry (each only where its feature is installed and allowed).
COMMON_TILES = {
    'managers': ['dashboard', 'timeoff_approve', 'expense_approve', 'purchase_to_approve', 'sale_to_approve',
                 'attendance_today', 'timeoff_team', 'crm_team', 'crm_followup', 'employees', 'payroll'],
    'people': ['timeoff', 'timeoff_approve', 'expense', 'expense_approve', 'crm_mine', 'payroll', 'attendance_history', 'employees'],
}
COMMON_SHORTCUTS = {
    'managers': ['Request time off', 'Add an expense'],
    'people': ['Check in / out', 'Request time off', 'Add an expense'],
}
COMMON_TABS = {'managers': ['dashboard', 'activities', 'notifications'], 'people': ['attendance', 'activities', 'notifications']}

# Names of the items and layouts in the other languages (by language prefix), written on languages that are active.
TRANSLATIONS = {
    'vi': {'My manufacturing orders': 'Lệnh sản xuất của tôi', 'Work orders in progress': 'Lệnh công việc đang chạy', 'Manufacturing orders in progress': 'Lệnh sản xuất đang chạy', 'Manufacturing orders to start': 'Lệnh sản xuất chờ bắt đầu', 'Report a fault': 'Báo sự cố', 'Work orders': 'Lệnh công việc', 'My open tasks': 'Công việc của tôi', 'Open tasks': 'Công việc đang mở', 'Overdue tasks': 'Công việc quá hạn', 'Log time': 'Ghi giờ', 'Timesheets': 'Bảng chấm công', 'Tasks': 'Công việc', 'Upcoming classes and events': 'Lớp và sự kiện sắp tới', 'Registrations to confirm': 'Đăng ký chờ xác nhận', 'Registrations': 'Đăng ký', 'Classes and events': 'Lớp và sự kiện', 'Away today': 'Nghỉ hôm nay', 'Late manufacturing orders': 'Lệnh sản xuất trễ hạn', 'Classes today': 'Lớp hôm nay', 'Manufacturing': 'Sản xuất', 'Services': 'Dịch vụ', 'Education & training': 'Giáo dục và đào tạo', 'managers': 'quản lý', 'people': 'người làm'},
    'fr': {'My manufacturing orders': 'Mes ordres de fabrication', 'Work orders in progress': 'Ordres de travail en cours', 'Manufacturing orders in progress': 'Ordres de fabrication en cours', 'Manufacturing orders to start': 'Ordres de fabrication à démarrer', 'Report a fault': 'Signaler une panne', 'Work orders': 'Ordres de travail', 'My open tasks': 'Mes tâches ouvertes', 'Open tasks': 'Tâches ouvertes', 'Overdue tasks': 'Tâches en retard', 'Log time': 'Saisir du temps', 'Timesheets': 'Feuilles de temps', 'Tasks': 'Tâches', 'Upcoming classes and events': 'Cours et événements à venir', 'Registrations to confirm': 'Inscriptions à confirmer', 'Registrations': 'Inscriptions', 'Classes and events': 'Cours et événements', 'Away today': "Absents aujourd'hui", 'Late manufacturing orders': 'Ordres de fabrication en retard', 'Classes today': 'Cours du jour', 'Manufacturing': 'Fabrication', 'Services': 'Services', 'Education & training': 'Éducation et formation', 'managers': 'responsables', 'people': 'équipe'},
    'de': {'My manufacturing orders': 'Meine Fertigungsaufträge', 'Work orders in progress': 'Laufende Arbeitsgänge', 'Manufacturing orders in progress': 'Laufende Fertigungsaufträge', 'Manufacturing orders to start': 'Zu startende Fertigungsaufträge', 'Report a fault': 'Störung melden', 'Work orders': 'Arbeitsgänge', 'My open tasks': 'Meine offenen Aufgaben', 'Open tasks': 'Offene Aufgaben', 'Overdue tasks': 'Überfällige Aufgaben', 'Log time': 'Zeit erfassen', 'Timesheets': 'Zeiterfassung', 'Tasks': 'Aufgaben', 'Upcoming classes and events': 'Kommende Kurse und Veranstaltungen', 'Registrations to confirm': 'Zu bestätigende Anmeldungen', 'Registrations': 'Anmeldungen', 'Classes and events': 'Kurse und Veranstaltungen', 'Away today': 'Heute abwesend', 'Late manufacturing orders': 'Verspätete Fertigungsaufträge', 'Classes today': 'Kurse heute', 'Manufacturing': 'Fertigung', 'Services': 'Dienstleistungen', 'Education & training': 'Bildung und Weiterbildung', 'managers': 'Leitung', 'people': 'Mitarbeitende'},
    'es': {'My manufacturing orders': 'Mis órdenes de fabricación', 'Work orders in progress': 'Órdenes de trabajo en curso', 'Manufacturing orders in progress': 'Órdenes de fabricación en curso', 'Manufacturing orders to start': 'Órdenes de fabricación por iniciar', 'Report a fault': 'Reportar una avería', 'Work orders': 'Órdenes de trabajo', 'My open tasks': 'Mis tareas abiertas', 'Open tasks': 'Tareas abiertas', 'Overdue tasks': 'Tareas atrasadas', 'Log time': 'Registrar horas', 'Timesheets': 'Partes de horas', 'Tasks': 'Tareas', 'Upcoming classes and events': 'Clases y eventos próximos', 'Registrations to confirm': 'Inscripciones por confirmar', 'Registrations': 'Inscripciones', 'Classes and events': 'Clases y eventos', 'Away today': 'Ausentes hoy', 'Late manufacturing orders': 'Órdenes de fabricación atrasadas', 'Classes today': 'Clases de hoy', 'Manufacturing': 'Fabricación', 'Services': 'Servicios', 'Education & training': 'Educación y formación', 'managers': 'responsables', 'people': 'equipo'},
    'zh': {'My manufacturing orders': '我的生产订单', 'Work orders in progress': '进行中的工单', 'Manufacturing orders in progress': '进行中的生产订单', 'Manufacturing orders to start': '待开始的生产订单', 'Report a fault': '报告故障', 'Work orders': '工单', 'My open tasks': '我的未完成任务', 'Open tasks': '未完成任务', 'Overdue tasks': '逾期任务', 'Log time': '记录工时', 'Timesheets': '工时表', 'Tasks': '任务', 'Upcoming classes and events': '即将开始的课程和活动', 'Registrations to confirm': '待确认的报名', 'Registrations': '报名', 'Classes and events': '课程和活动', 'Away today': '今日请假', 'Late manufacturing orders': '延误的生产订单', 'Classes today': '今日课程', 'Manufacturing': '生产', 'Services': '服务', 'Education & training': '教育与培训', 'managers': '管理人员', 'people': '员工'},
    'ja': {'My manufacturing orders': '自分の製造オーダー', 'Work orders in progress': '進行中の作業オーダー', 'Manufacturing orders in progress': '進行中の製造オーダー', 'Manufacturing orders to start': '開始待ちの製造オーダー', 'Report a fault': '故障を報告', 'Work orders': '作業オーダー', 'My open tasks': '自分の未完了タスク', 'Open tasks': '未完了タスク', 'Overdue tasks': '期限超過タスク', 'Log time': '工数を記録', 'Timesheets': 'タイムシート', 'Tasks': 'タスク', 'Upcoming classes and events': '開講予定のクラスとイベント', 'Registrations to confirm': '確認待ちの申込み', 'Registrations': '申込み', 'Classes and events': 'クラスとイベント', 'Away today': '本日の休み', 'Late manufacturing orders': '遅延中の製造オーダー', 'Classes today': '本日のクラス', 'Manufacturing': '製造', 'Services': 'サービス', 'Education & training': '教育・研修', 'managers': '管理者', 'people': '担当者'},
    'ko': {'My manufacturing orders': '내 제조 주문', 'Work orders in progress': '진행 중인 작업 지시', 'Manufacturing orders in progress': '진행 중인 제조 주문', 'Manufacturing orders to start': '시작 대기 제조 주문', 'Report a fault': '고장 신고', 'Work orders': '작업 지시', 'My open tasks': '내 열린 작업', 'Open tasks': '열린 작업', 'Overdue tasks': '기한 지난 작업', 'Log time': '시간 기록', 'Timesheets': '타임시트', 'Tasks': '작업', 'Upcoming classes and events': '예정된 수업 및 행사', 'Registrations to confirm': '확인할 등록', 'Registrations': '등록', 'Classes and events': '수업 및 행사', 'Away today': '오늘 휴가', 'Late manufacturing orders': '지연된 제조 주문', 'Classes today': '오늘 수업', 'Manufacturing': '제조', 'Services': '서비스', 'Education & training': '교육 및 훈련', 'managers': '관리자', 'people': '담당자'},
    'th': {'My manufacturing orders': 'ใบสั่งผลิตของฉัน', 'Work orders in progress': 'ใบสั่งงานที่กำลังดำเนินการ', 'Manufacturing orders in progress': 'ใบสั่งผลิตที่กำลังดำเนินการ', 'Manufacturing orders to start': 'ใบสั่งผลิตที่รอเริ่ม', 'Report a fault': 'แจ้งเหตุขัดข้อง', 'Work orders': 'ใบสั่งงาน', 'My open tasks': 'งานที่เปิดอยู่ของฉัน', 'Open tasks': 'งานที่เปิดอยู่', 'Overdue tasks': 'งานที่เลยกำหนด', 'Log time': 'บันทึกเวลา', 'Timesheets': 'บันทึกเวลาทำงาน', 'Tasks': 'งาน', 'Upcoming classes and events': 'ชั้นเรียนและกิจกรรมที่กำลังจะมาถึง', 'Registrations to confirm': 'การลงทะเบียนที่รอยืนยัน', 'Registrations': 'การลงทะเบียน', 'Classes and events': 'ชั้นเรียนและกิจกรรม', 'Away today': 'ลาวันนี้', 'Late manufacturing orders': 'ใบสั่งผลิตที่ล่าช้า', 'Classes today': 'ชั้นเรียนวันนี้', 'Manufacturing': 'การผลิต', 'Services': 'บริการ', 'Education & training': 'การศึกษาและการฝึกอบรม', 'managers': 'ผู้จัดการ', 'people': 'ผู้ปฏิบัติงาน'},
    'id': {'My manufacturing orders': 'Order produksi saya', 'Work orders in progress': 'Order kerja yang berjalan', 'Manufacturing orders in progress': 'Order produksi yang berjalan', 'Manufacturing orders to start': 'Order produksi yang akan dimulai', 'Report a fault': 'Laporkan kerusakan', 'Work orders': 'Order kerja', 'My open tasks': 'Tugas terbuka saya', 'Open tasks': 'Tugas terbuka', 'Overdue tasks': 'Tugas terlambat', 'Log time': 'Catat waktu', 'Timesheets': 'Lembar waktu', 'Tasks': 'Tugas', 'Upcoming classes and events': 'Kelas dan acara mendatang', 'Registrations to confirm': 'Pendaftaran yang perlu dikonfirmasi', 'Registrations': 'Pendaftaran', 'Classes and events': 'Kelas dan acara', 'Away today': 'Cuti hari ini', 'Late manufacturing orders': 'Order produksi terlambat', 'Classes today': 'Kelas hari ini', 'Manufacturing': 'Manufaktur', 'Services': 'Layanan', 'Education & training': 'Pendidikan dan pelatihan', 'managers': 'manajer', 'people': 'pelaksana'},
}


class MobileIndustryPack(models.TransientModel):
    _name = 'mobile.industry.pack'
    _description = 'Mobile Industry Pack'

    industry = fields.Selection(selection='_selection_industry', required=True)
    note = fields.Text(compute='_compute_note')

    @api.model
    def _selection_industry(self):
        return [(key, _(pack['label'])) for key, pack in PACKS.items()]

    @api.depends('industry')
    def _compute_note(self):
        for wizard in self:
            pack = PACKS.get(wizard.industry)
            if not pack:
                wizard.note = False
            elif pack['model'] not in self.env:
                wizard.note = _('The Odoo app of this industry is not installed: nothing will be created.')
            else:
                wizard.note = _('Creates the lists, KPIs and quick actions of this industry and two Role Layouts '
                                '(people and managers). Everything can be edited afterwards; apply again to update.')

    def action_apply(self):
        self.ensure_one()
        layouts = self.env['mobile.home.layout']._apply_industry_pack(self.industry)
        return {
            'type': 'ir.actions.act_window', 'name': _('Role Layouts'), 'res_model': 'mobile.home.layout',
            'view_mode': 'list,form', 'domain': [('id', 'in', layouts.ids)],
        }


class MobileHomeLayoutPack(models.Model):
    _inherit = 'mobile.home.layout'

    @api.model
    def _industry_menu(self, model):
        """The Odoo menu that lists `model` (the first outside Configuration and Reporting), or an empty recordset."""
        Menu = self.env['ir.ui.menu'].sudo()
        actions = self.env['ir.actions.act_window'].sudo().search([('res_model', '=', model)])
        menus = Menu.search([('action', 'in', [f'ir.actions.act_window,{a.id}' for a in actions])], order='sequence, id')
        good = menus.filtered(lambda m: not any(w in (m.complete_name or '') for w in ('Configuration', 'Reporting')))
        return (good or menus)[:1]

    @api.model
    def _industry_translate(self, record, field, source):
        """Write the translations of `source` on `record.field` for every active language that has one."""
        for code, words in self._industry_languages():
            if source in words:
                record.with_context(lang=code).write({field: words[source]})

    @api.model
    def _industry_word(self, source, lang):
        """The pack's own translation of an item or layout name in `lang`, or None."""
        prefix = (lang or '').split('_')[0]
        words = TRANSLATIONS.get(prefix) if prefix != 'zh' or lang == 'zh_CN' else None
        return (words or {}).get(source)

    @api.model
    def _industry_languages(self):
        """[(code, words)] of the active languages we have words for (Chinese: Simplified only)."""
        result = []
        for code, _name in self.env['res.lang'].get_installed():
            prefix = code.split('_')[0]
            words = TRANSLATIONS.get(prefix) if prefix != 'zh' or code == 'zh_CN' else None
            if words and code != 'en_US':
                result.append((code, words))
        return result

    @api.model
    def _industry_items(self, pack, industry=None, skip_shortcuts=()):
        """Create or update the items of `pack`; {(kind, name): item} of those whose app is installed.
        `skip_shortcuts`: models the app has its own screen for (a menu shortcut to them would repeat its tile)."""
        Item = self.env['mobile.home.item'].sudo().with_context(lang='en_US', active_test=False)
        found = {}
        for spec in pack['items'] + TEAM_ITEMS + TEAM_BY_INDUSTRY.get(industry, []):
            kind, name, model = spec[0], spec[1], spec[2]
            if model not in self.env or (kind == 'shortcut' and model in skip_shortcuts):
                continue
            menu = self._industry_menu(model)
            if not menu:
                continue
            if kind == 'shortcut':
                icon, color = spec[3], spec[4]
                # A shortcut whose name says "report"/"log": the empty form at once, not the list (API 1.26).
                vals = {'shortcut_key': 'menu_new' if name in NEW_SHORTCUTS else 'menu', 'menu_id': menu.id}
            else:
                domain, icon, color = spec[3], spec[4], spec[5]
                vals = {'model_id': self.env['ir.model']._get(model).id, 'domain': domain, 'menu_id': menu.id}
                if kind == 'list':
                    vals['list_limit'] = 5
            vals.update({'kind': kind, 'name': name, 'icon': icon, 'color': color, 'active': True,
                         'default_visible': True})
            item = Item.search([('kind', '=', kind), ('name', '=', name)], limit=1)
            if item:
                item.write(vals)
            else:
                item = Item.create(vals)
            self._industry_translate(item, 'name', name)
            found[(kind, name)] = item
        return found

    @api.model
    def _apply_industry_pack(self, industry):
        """Create or update the items and the two layouts of `industry`; returns the layouts."""
        pack = PACKS.get(industry)
        if not pack:
            raise UserError(_('Unknown industry pack.'))
        if pack['model'] not in self.env:
            raise UserError(_('Install the Odoo app of this industry first (%s).', pack['model']))
        tiles_declared = {t['key'] for t in self.env['mobile.api']._mobile_home_tiles()}
        native = [key for key in pack.get('native', {}) if key in tiles_declared]
        native_models = {pack['native'][key] for key in native}
        items = self._industry_items(pack, industry, skip_shortcuts=native_models)
        team_names = {spec[1] for spec in TEAM_ITEMS + TEAM_BY_INDUSTRY.get(industry, [])}
        by_kind = {kind: [i for (k, _name), i in items.items() if k == kind] for kind in ('list', 'kpi', 'shortcut')}
        tabs = {t['key'] for t in self.env['mobile.api']._mobile_home_tabs()}
        sections_declared = {s['key'] for s in self.env['mobile.api']._mobile_home_sections()}
        Item = self.env['mobile.home.item'].sudo().with_context(lang='en_US', active_test=False)
        Layout = self.sudo().with_context(lang='en_US', active_test=False)
        Line = self.env['mobile.home.layout.line'].sudo()
        layouts = self.browse()
        # Before the generic layouts (Management, Sales...): a company that applies the pack works in this industry.
        for suffix, sequence in (('managers', 8), ('people', 9)):
            group = self.env.ref(pack['groups'][0 if suffix == 'people' else 1], raise_if_not_found=False)
            if not group:
                continue
            name = f"{pack['label']} - {suffix}"
            layout = Layout.search([('name', '=', name)], limit=1) or Layout.create({'name': name})
            layout.write({'sequence': sequence, 'active': True, 'group_ids': [Command.set(group.ids)]})
            for code, words in self._industry_languages():
                layout.with_context(lang=code).name = f"{words[pack['label']]} - {words[suffix]}"
            Line.search([('layout_id', '=', layout.id)]).unlink()
            sections = ['announcements'] + (['attendance'] if 'attendance' in sections_declared else [])
            if suffix == 'managers':
                sections += ['kpis=large'] if by_kind['kpi'] else []
            skip = set() if suffix == 'managers' else team_names | (pack.get('people_skip', set()) if native else set())
            sections += [f'list:{i.id}' for i in by_kind['list'] if i.name not in skip]
            sections += ['shortcuts=buttons' if suffix == 'people' else 'shortcuts', 'activities', 'tiles=cols2', 'apps']
            values = []
            for block in sections:
                key, _sep, size = block.partition('=')
                if key == 'shortcuts' and not by_kind['shortcut']:
                    continue
                values.append({'kind': 'section', 'section_key': key, 'size': size or False})
            if suffix == 'managers':
                values += [{'kind': 'kpi', 'item_id': i.id} for i in by_kind['kpi']]
            values += [{'kind': 'tile', 'tile_key': key}
                       for key in native + [k for k in COMMON_TILES[suffix] if k not in native] if key in tiles_declared]
            common = Item.search([('kind', '=', 'shortcut'), ('name', 'in', COMMON_SHORTCUTS[suffix])])
            values += [{'kind': 'shortcut', 'item_id': i.id}
                       for i in by_kind['shortcut'] + [common.filtered(lambda c, n=n: c.name == n)[:1]
                                                       for n in COMMON_SHORTCUTS[suffix]] if i]
            pack_tabs = native if suffix == 'people' else []
            values += [{'kind': 'tab', 'tab_key': key} for key in pack_tabs + COMMON_TABS[suffix] if key in tabs]
            Line.create([dict(v, layout_id=layout.id, sequence=n) for n, v in enumerate(values)])
            layouts |= layout
        self._industry_add_apps_grid(layouts)
        return layouts

    @api.model
    def _industry_add_apps_grid(self, keep):
        """The grid of Odoo apps also on the other role layouts that lack it (HR, team leaders...): the people of an
        industry reach the apps of their industry from Home, whatever their role. `keep` (the pack's layouts) is left as is."""
        Line = self.env['mobile.home.layout.line'].sudo()
        for layout in self.sudo().with_context(active_test=False).search([('id', 'not in', keep.ids)]):
            lines = Line.search([('layout_id', '=', layout.id)])
            if 'apps' not in lines.filtered(lambda l: l.kind == 'section').mapped('section_key'):
                Line.create({'layout_id': layout.id, 'kind': 'section', 'section_key': 'apps',
                             'sequence': max(lines.mapped('sequence') or [0]) + 1})
