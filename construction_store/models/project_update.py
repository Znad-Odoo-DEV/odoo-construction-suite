# -*- coding: utf-8 -*-
"""A new Project Update of a construction job opens with the dashboard figures.

Odoo already fills a new update with its progress, a status and a description
made from a QWeb template; this adds the job's figures to that template. They
are read from the Progress and Planning dashboard as the user who writes the
update, so what lands in the description (which every internal user can read)
is what that user may see: the money figures only when the dashboard shows him
the budget.
"""
from odoo import api, models
from odoo.tools import format_amount, formatLang

LATE = 0.9
VERY_LATE = 0.7


class ProjectUpdate(models.Model):
    _inherit = 'project.update'

    @api.model
    def default_get(self, fields):
        context = self.env.context
        project = self.env['project.project'].browse(
            context.get('default_project_id') or context.get('active_id'))
        figures = (self.env['construction.project.dashboard'].construction_update_figures(project)
                   if project.exists() else None)
        result = super(ProjectUpdate, self.with_context(
            construction_update_figures=figures)).default_get(fields)
        if figures:
            if (figures['progress'] is not None and 'progress' in fields
                    and 'default_progress' not in context):
                result['progress'] = int(figures['progress'])
            # Only a proposal: the project manager sets the status.
            if ('status' in fields and 'default_status' not in context
                    and figures['spi'] is not None):
                result['status'] = ('off_track' if figures['spi'] < VERY_LATE
                                    else 'at_risk' if figures['spi'] < LATE
                                    else 'on_track')
        return result

    @api.model
    def _get_template_values(self, project):
        values = super()._get_template_values(project)
        context = self.env.context
        values['construction_figures'] = (
            context['construction_update_figures'] if 'construction_update_figures' in context
            else self.env['construction.project.dashboard'].construction_update_figures(project))
        values['construction_index'] = lambda value: (
            formatLang(self.env, value, digits=2) if value is not None else '-')
        values['construction_pct'] = lambda value: (
            '%s %%' % formatLang(self.env, value, digits=1)
            if value is not None else '-')
        values['construction_money'] = lambda value: (
            format_amount(self.env, value, project.currency_id,
                          trailing_zeroes=False) if value is not None else '-')
        return values
