# -*- coding: utf-8 -*-
"""The construction project - Odoo's project, told what a construction job is.

Not a second model beside project.project: the fields below belong on the
project itself.

What a contractor needs on the project and Odoo does not give: who the employer
and the consultant are, what the contract is worth, how big the thing is, and
when it is supposed to start and finish. Everything else - the zones, the bill,
the programme, the progress - hangs off it in its own model.

And how it ends: practical completion, handover, the defects liability period
(DLP) and the final account, with a status read off those dates, a To-Do to
the project manager for each half of the retention, and a Close button that
refuses while measurements or subcontracts of the job are still open.
"""
import logging

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain

_logger = logging.getLogger(__name__)

CLOSEOUT_STATES = [
    ('running', "Running"),
    ('practical', "Practically Complete"),
    ('handed_over', "Handed Over"),
    ('in_dlp', "In DLP"),
    ('closed', "Closed"),
]


class ProjectProject(models.Model):
    _inherit = 'project.project'

    construction_code = fields.Char(
        string="Project Code", index=True, copy=False, tracking=True,
        help="The number this job is known by: PRJ-2024-017.",
    )
    is_construction = fields.Boolean(
        string="Construction Project", tracking=True,
        help="Turns on the bill of quantities, the programme and the progress "
             "reporting for this project.",
    )

    # who
    construction_client_id = fields.Many2one(
        'res.partner', string="Employer", tracking=True,
        help="Who the contract is with - the client the certificates are raised on.",
    )
    construction_consultant_id = fields.Many2one(
        'res.partner', string="Project Consultant", tracking=True,
        help="Who approves the work and signs the certificates.",
    )
    construction_main_contractor_id = fields.Many2one(
        'res.partner', string="Main Contractor", tracking=True,
        help="Set when we are the subcontractor rather than the main contractor.",
    )

    # what it is
    construction_contract_value = fields.Monetary(
        string="Contract Value", currency_field='currency_id', tracking=True,
    )
    construction_currency_id = fields.Many2one(related='currency_id', string="Contract Currency")
    construction_plot_no = fields.Char(string="Plot No.")
    construction_location = fields.Char(string="Location")
    construction_built_up_area = fields.Float(
        string="Built-up Area (m²)",
        help="Typed here if it is known before the zones are broken down; the "
             "zones' own total is shown beside it.",
    )
    construction_zone_area = fields.Float(
        string="Area from Zones (m²)", compute='_compute_zone_figures',
    )
    construction_floors = fields.Integer(string="Floors")
    construction_units = fields.Integer(string="Units")

    # when
    construction_date_award = fields.Date(string="Award Date", tracking=True)
    construction_date_start = fields.Date(string="Site Start", tracking=True)
    construction_duration_days = fields.Integer(
        string="Contract Duration (days)", tracking=True,
    )
    construction_date_completion = fields.Date(
        string="Contractual Completion", compute='_compute_date_completion',
        store=True, readonly=False, tracking=True,
        help="Worked out from the site start and the duration, and overridable "
             "when an extension of time is granted.",
    )
    construction_eot_days = fields.Integer(
        string="Extension of Time (days)", tracking=True,
    )

    # how it ends
    construction_date_practical_completion = fields.Date(
        string="Practical Completion", tracking=True, copy=False,
        help="The date the works were certified practically complete "
             "(taking-over): finished but for snags.",
    )
    construction_date_handover = fields.Date(
        string="Handover", tracking=True, copy=False,
        help="The date the works were handed over to the employer. The "
             "defects liability period runs from it, and the first half of "
             "the retention is released on it.",
    )
    construction_dlp_months = fields.Integer(
        string="Defects Liability (months)", default=12, tracking=True,
        help="How long after handover we answer for defects. The second half "
             "of the retention is released at its end.",
    )
    construction_date_dlp_end = fields.Date(
        string="DLP End", compute='_compute_date_dlp_end', store=True,
        help="Handover plus the defects liability months.",
    )
    construction_final_account_amount = fields.Monetary(
        string="Final Account", currency_field='currency_id', tracking=True,
        copy=False,
        help="The final contract sum agreed with the employer: the contract "
             "plus variations, less omissions, after remeasurement.",
    )
    construction_date_final_account = fields.Date(
        string="Final Account Agreed", tracking=True, copy=False,
    )
    # Written by the Close and Reopen buttons only, which check who presses
    # them and what is still open on the job.
    construction_date_closed = fields.Date(
        string="Closed On", readonly=True, copy=False, tracking=True,
    )
    construction_closeout_state = fields.Selection(
        CLOSEOUT_STATES, string="Close-out",
        compute='_compute_construction_closeout_state',
        search='_search_construction_closeout_state',
        help="Read off the dates, today. Running: before practical completion. "
             "Practically Complete: certified, not yet handed over. In DLP: "
             "handed over, the defects liability period still running. Handed "
             "Over: handed over with no defects liability period left to run, "
             "waiting to be closed. Closed: closed with the Close button.",
    )
    # So each reminder is given once per project, however often the dates
    # are corrected or the scheduled action runs.
    construction_handover_reminded = fields.Boolean(
        string="Retention Reminder Given (Handover)", copy=False)
    construction_dlp_end_reminded = fields.Boolean(
        string="Retention Reminder Given (DLP End)", copy=False)

    construction_zone_ids = fields.One2many(
        'construction.project.zone', 'project_id', string="Zones",
    )
    construction_zone_count = fields.Integer(
        string="Number of Zones", compute='_compute_zone_figures',
    )

    @api.depends('construction_zone_ids.area_total', 'construction_zone_ids.parent_id')
    def _compute_zone_figures(self):
        """The area of a project is the area of its top zones.

        Only the top ones: a floor's area is already inside its building's.
        """
        for project in self:
            zones = project.construction_zone_ids
            project.construction_zone_count = len(zones)
            project.construction_zone_area = sum(
                zone.area_total for zone in zones if not zone.parent_id)

    @api.depends('construction_date_start', 'construction_duration_days', 'construction_eot_days')
    def _compute_date_completion(self):
        from datetime import timedelta
        for project in self:
            if project.construction_date_start and project.construction_duration_days:
                project.construction_date_completion = project.construction_date_start + timedelta(
                    days=project.construction_duration_days + (project.construction_eot_days or 0))
            elif not project.construction_date_completion:
                project.construction_date_completion = False

    # --- close-out ------------------------------------------------------------

    @api.depends('construction_date_handover', 'construction_dlp_months')
    def _compute_date_dlp_end(self):
        for project in self:
            project.construction_date_dlp_end = (
                project.construction_date_handover
                + relativedelta(months=max(project.construction_dlp_months, 0))
                if project.construction_date_handover else False)

    @api.constrains('construction_date_practical_completion', 'construction_date_handover',
                    'construction_dlp_months')
    def _check_closeout_dates(self):
        for project in self:
            if project.construction_dlp_months < 0:
                raise ValidationError(self.env._(
                    "The defects liability period of %s cannot be negative.",
                    project.display_name))
            completion = project.construction_date_practical_completion
            handover = project.construction_date_handover
            if completion and handover and handover < completion:
                raise ValidationError(self.env._(
                    "%s cannot be handed over before it was practically "
                    "complete.", project.display_name))

    def _construction_closeout_state_on(self, today):
        self.ensure_one()
        if self.construction_date_closed:
            return 'closed'
        handover = self.construction_date_handover
        if handover and handover <= today:
            dlp_end = self.construction_date_dlp_end
            return 'in_dlp' if dlp_end and dlp_end > today else 'handed_over'
        completion = self.construction_date_practical_completion
        if completion and completion <= today:
            return 'practical'
        return 'running'

    @api.depends('construction_date_practical_completion', 'construction_date_handover',
                 'construction_date_dlp_end', 'construction_date_closed')
    def _compute_construction_closeout_state(self):
        # Not stored: it moves with the calendar, not with a write, so it is
        # worked out when read and searched by the dates themselves.
        today = fields.Date.context_today(self)
        for project in self:
            project.construction_closeout_state = project._construction_closeout_state_on(today)

    def _search_construction_closeout_state(self, operator, value):
        if operator == '=':
            operator, value = 'in', [value]
        if operator != 'in':
            return NotImplemented
        today = fields.Date.context_today(self)
        still_open = Domain('construction_date_closed', '=', False)
        handed_over = Domain('construction_date_handover', '<=', today)
        not_handed_over = (Domain('construction_date_handover', '=', False)
                           | Domain('construction_date_handover', '>', today))
        complete = Domain('construction_date_practical_completion', '<=', today)
        not_complete = (Domain('construction_date_practical_completion', '=', False)
                        | Domain('construction_date_practical_completion', '>', today))
        dlp_running = Domain('construction_date_dlp_end', '>', today)
        dlp_over = (Domain('construction_date_dlp_end', '=', False)
                    | Domain('construction_date_dlp_end', '<=', today))
        by_state = {
            'running': still_open & not_handed_over & not_complete,
            'practical': still_open & not_handed_over & complete,
            'in_dlp': still_open & handed_over & dlp_running,
            'handed_over': still_open & handed_over & dlp_over,
            'closed': Domain('construction_date_closed', '!=', False),
        }
        return Domain.OR(by_state[state] for state in value
                         if state in by_state)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(vals.get('construction_date_closed')
                                   for vals in vals_list):
            raise AccessError(self.env._(
                "A project is closed with its Close button."))
        projects = super().create(vals_list)
        projects.filtered('construction_date_handover')._construction_remind_retention_first_half()
        return projects

    def write(self, vals):
        if 'construction_date_closed' in vals and not self.env.su:
            raise AccessError(self.env._(
                "A project is closed and reopened with its Close and Reopen "
                "buttons, which check what is still open on the job."))
        result = super().write(vals)
        if vals.get('construction_date_handover'):
            self._construction_remind_retention_first_half()
        return result

    def _construction_closeout_user(self):
        """Who a close-out reminder goes to: the project manager, else whoever
        set the date, else whoever made the project."""
        self.ensure_one()
        if self.user_id:
            return self.user_id
        if not self.env.user._is_superuser():
            return self.env.user
        return self.create_uid

    def _construction_schedule_closeout_todo(self, summary, date_deadline):
        """One To-Do on the project, without an e-mail to the person it is
        for: it is on their activities, which is where they look."""
        for project in self:
            project.with_context(
                mail_activity_quick_update=True).activity_schedule(
                'mail.mail_activity_data_todo',
                date_deadline=date_deadline(project),
                summary=summary,
                user_id=project._construction_closeout_user().id,
            )

    def _construction_remind_retention_first_half(self):
        projects = self.filtered(
            lambda p: p.is_construction and p.construction_date_handover
            and not p.construction_handover_reminded)
        if not projects:
            return
        projects._construction_schedule_closeout_todo(
            self.env._("Raise the retention release invoice (first half)"),
            lambda project: project.construction_date_handover)
        projects.write({'construction_handover_reminded': True})

    @api.model
    def _cron_construction_dlp_ended(self):
        """Daily: a To-Do for every open job whose defects liability period
        has ended, once per job."""
        projects = self.search([
            ('is_construction', '=', True),
            ('construction_date_dlp_end', '<=', fields.Date.context_today(self)),
            ('construction_date_closed', '=', False),
            ('construction_dlp_end_reminded', '=', False),
        ])
        if not projects:
            return
        projects._construction_schedule_closeout_todo(
            self.env._("DLP ended: release the second half of retention and "
                       "close the project"),
            lambda project: project.construction_date_dlp_end)
        projects.write({'construction_dlp_end_reminded': True})
        _logger.info("DLP ended reminders given for %s project(s)",
                     len(projects))

    def _construction_close_blockers(self):
        """What is still open on the job, one short reason each.

        Counted as superuser: whoever closes the job must not be told it is
        clear because they cannot see another engineer's draft. Only counted,
        nothing is read out of those records. Each check runs only when its
        module is installed.
        """
        self.ensure_one()
        reasons = []
        if 'construction.progress.period' in self.env:
            count = self.env['construction.progress.period'].sudo().search_count([
                ('project_id', '=', self.id),
                ('state', 'in', ('draft', 'submitted')),
            ])
            if count:
                reasons.append(self.env._(
                    "%s measurement(s) still draft or submitted", count))
        if 'construction.subcontract' in self.env:
            count = self.env['construction.subcontract'].sudo().search_count([
                ('project_id', '=', self.id),
                ('state', 'not in', ('closed', 'cancelled')),
            ])
            if count:
                reasons.append(self.env._(
                    "%s subcontract(s) not closed", count))
        return reasons

    def _construction_check_closeout_rights(self):
        if not self.env.user.has_group('construction_project.group_project_manager'):
            raise AccessError(self.env._(
                "Only a Project / Commercial Manager closes or reopens a "
                "project."))
        # the projects must be ones this user may see (company rules)
        self.check_access('read')

    def action_construction_close(self):
        """Close the job: writes the date it was closed, and nothing else.

        Written as superuser after the checks above, because the closing
        right belongs to the Progress and Planning manager, who need not also
        be an administrator of Odoo's Project app.
        """
        self._construction_check_closeout_rights()
        for project in self:
            if project.construction_date_closed:
                raise UserError(self.env._(
                    "%s is already closed.", project.display_name))
            reasons = project._construction_close_blockers()
            if reasons:
                raise UserError(self.env._(
                    "%(project)s cannot be closed yet: %(reasons)s.",
                    project=project.display_name,
                    reasons="; ".join(reasons)))
        self.sudo().write({
            'construction_date_closed': fields.Date.context_today(self)})
        return True

    def action_construction_reopen(self):
        self._construction_check_closeout_rights()
        self.sudo().write({'construction_date_closed': False})
        return True

    def action_open_zones(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Zones of %s", self.display_name),
            'res_model': 'construction.project.zone',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
            'view_mode': 'list,form',
        }
