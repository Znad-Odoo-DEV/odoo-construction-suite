# -*- coding: utf-8 -*-
from odoo import api, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    @api.model
    def _cron_remind_weekly_update(self):
        """Every running construction project's manager gets a To-Do to write
        the week's Project Update; none while the last one is still open. The
        update itself is Odoo's own, written by the manager."""
        projects = self.search([
            ('is_construction', '=', True),
            ('construction_closeout_state', 'in', ('running', 'practical')),
            ('user_id', '!=', False),
        ]).filtered(lambda p: not p.user_id.share)
        if not projects:
            return
        reminder = self.env.ref('construction_store.mail_activity_type_weekly_update')
        reminded = set(self.env['mail.activity'].search([
            ('res_model', '=', 'project.project'),
            ('res_id', 'in', projects.ids),
            ('activity_type_id', '=', reminder.id),
        ]).mapped('res_id'))
        for project in projects:
            if project.id in reminded:
                continue
            manager = project.user_id
            project.with_context(
                mail_activity_quick_update=True,
            ).activity_schedule(
                'construction_store.mail_activity_type_weekly_update',
                summary=project.with_context(lang=manager.lang).env._(
                    "Write the weekly project update"),
                user_id=manager.id,
            )
