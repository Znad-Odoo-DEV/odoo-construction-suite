# -*- coding: utf-8 -*-
"""The programme: when the priced work is meant to happen.

A programme is not a list of dates. It is the bill of quantities laid out in
time - every activity carrying a share of the money, so that "we are four weeks
behind" can be answered with a number rather than a feeling.

That is why an activity points at a package rather than typing its own value:
the package is worth what its bill items are worth, so the programme is cost
loaded the moment it is drawn, and it cannot drift away from the bill.
"""
import secrets

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

# A programme's status and baseline are changed by its buttons, which check who
# may press them, and by nothing else. The buttons write with this key in the
# context; it is made when the server starts and a client cannot send it, so a
# write of the status or of a baseline date over RPC (the engineer has write on
# the programme to fill it in) is refused.
ACTION_KEY = 'construction_planning_action'
ACTION_TOKEN = secrets.token_hex(16)


def refuse_unless_action(records, vals_list, fields_guarded):
    """Refuse a write of the guarded fields that did not come from a button."""
    env = records.env
    if env.su or env.context.get(ACTION_KEY) == ACTION_TOKEN:
        return
    for vals in vals_list:
        if fields_guarded & set(vals):
            raise AccessError(env._(
                "The status and the baseline of a programme are set with its "
                "buttons, not by writing on it."))


class ConstructionProgramme(models.Model):
    _name = 'construction.programme'
    _description = "Programme"
    # mail.thread only. mail.activity.mixin would put its own activity_ids
    # on this model, and on a programme the word activity means the thing
    # being built, not a reminder to phone somebody.
    _inherit = ['mail.thread']
    _order = 'project_id, revision desc, id desc'

    name = fields.Char(
        string="Reference", required=True, copy=False, readonly=True,
        default=lambda self: self.env._("New"), tracking=True,
    )
    project_id = fields.Many2one(
        'project.project', string="Project", required=True, index=True,
        tracking=True, ondelete='cascade',
        domain="[('is_construction', '=', True)]",
    )
    boq_id = fields.Many2one(
        'construction.boq', string="Bill of Quantities",
        compute='_compute_boq_id', store=True, readonly=False,
        domain="[('project_id', '=', project_id)]",
        help="Which priced bill this programme lays out. It follows the "
             "project's approved bill unless it is pointed somewhere else.",
    )
    revision = fields.Integer(
        string="Revision", default=0, required=True, copy=False, tracking=True,
    )
    state = fields.Selection(
        [
            ('draft', "Draft"),
            ('baseline', "Baseline"),
            ('superseded', "Superseded"),
            ('cancelled', "Cancelled"),
        ],
        string="Status", default='draft', required=True, copy=False,
        tracking=True, index=True,
    )
    purpose = fields.Selection(
        [
            ('tender', "Tender Programme"),
            ('baseline', "Baseline Programme"),
            ('revised', "Revised Programme"),
            ('recovery', "Recovery Programme"),
        ],
        string="Purpose", default='baseline', required=True, tracking=True,
    )
    date_baseline = fields.Date(
        string="Baselined On", readonly=True, copy=False, tracking=True,
    )
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency', string="Currency", required=True,
        default=lambda self: self.env.company.currency_id,
    )
    note = fields.Html(string="Notes")
    active = fields.Boolean(string="Active", default=True)

    activity_ids = fields.One2many(
        'construction.programme.activity', 'programme_id', string="Activities",
        copy=True,
    )
    activity_count = fields.Integer(
        string="Number of Activities", compute='_compute_figures', store=True,
    )
    date_start = fields.Date(
        string="Start", compute='_compute_figures', store=True,
    )
    date_finish = fields.Date(
        string="Finish", compute='_compute_figures', store=True,
    )
    duration_days = fields.Integer(
        string="Duration (days)", compute='_compute_figures', store=True,
    )
    amount_planned = fields.Monetary(
        string="Programme Value", compute='_compute_figures', store=True,
        currency_field='currency_id', tracking=True,
        help="What the activities on this programme are worth. It is the bill "
             "laid out in time, so it should come to the bill total - and when "
             "it does not, the difference is work nobody has programmed.",
    )
    amount_unplanned = fields.Monetary(
        string="Not Programmed", compute='_compute_figures', store=True,
        currency_field='currency_id',
        help="The bill total less what the activities cover.",
    )

    _revision_unique = models.Constraint(
        'UNIQUE(project_id, revision)',
        "A project cannot have the same programme revision twice.",
    )

    @api.depends('project_id.construction_boq_id')
    def _compute_boq_id(self):
        for programme in self:
            if not programme.boq_id:
                programme.boq_id = programme.project_id.construction_boq_id

    @api.depends('activity_ids.date_start', 'activity_ids.date_finish',
                 'activity_ids.amount_planned', 'activity_ids.parent_id',
                 'boq_id.amount_total')
    def _compute_figures(self):
        for programme in self:
            activities = programme.activity_ids
            starts = [a.date_start for a in activities if a.date_start]
            finishes = [a.date_finish for a in activities if a.date_finish]
            programme.activity_count = len(activities)
            programme.date_start = min(starts) if starts else False
            programme.date_finish = max(finishes) if finishes else False
            programme.duration_days = (
                (programme.date_finish - programme.date_start).days + 1
                if starts and finishes else 0)
            # only the top of the tree: a summary is already worth what
            # its children are, so adding both counts the same money twice
            tops = activities.filtered(lambda a: not a.parent_id)
            programme.amount_planned = sum(tops.mapped('amount_planned'))
            programme.amount_unplanned = (
                programme.boq_id.amount_total - programme.amount_planned)

    _GUARDED_FIELDS = frozenset({'state', 'date_baseline'})

    def write(self, vals):
        refuse_unless_action(self, [vals], self._GUARDED_FIELDS)
        return super().write(vals)

    def _action_write(self, vals):
        return self.with_context(**{ACTION_KEY: ACTION_TOKEN}).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        refuse_unless_action(
            self,
            [{key: value for key, value in vals.items()
              if key in self._GUARDED_FIELDS
              and not (key == 'state' and value == 'draft') and value}
             for vals in vals_list],
            self._GUARDED_FIELDS)
        for vals in vals_list:
            if vals.get('name', self.env._("New")) == self.env._("New"):
                company_id = vals.get('company_id') or self.env.company.id
                vals['name'] = self.env['ir.sequence'].with_company(
                    company_id).next_by_code('construction.programme') or self.env._("New")
            if vals.get('project_id') and 'revision' not in vals:
                last = self.search([('project_id', '=', vals['project_id'])],
                                   order='revision desc', limit=1)
                vals['revision'] = last.revision + 1 if last else 0
        return super().create(vals_list)

    @api.depends('name', 'revision')
    def _compute_display_name(self):
        for programme in self:
            programme.display_name = "%s (Rev %s)" % (programme.name or '',
                                                      programme.revision)

    # --- what happens to it -------------------------------------------------

    def _check_manager(self, what):
        """A hidden button is not a rule.

        A site engineer has to be able to write on this record to fill it in,
        so nothing in the access rights stops them calling the method the
        button is on. The rule lives here, where it cannot be got round.
        """
        if not self.env.user.has_group('construction_project.group_project_manager'):
            raise AccessError(self.env._(
                "Only a project manager can %s.", what))

    def action_set_baseline(self):
        self._check_manager(self.env._("baseline a programme"))
        """Freeze the dates. Everything after this is measured against them.

        A programme with no baseline cannot say whether anything is late, so
        the dates are copied onto each activity here and never written again.
        """
        for programme in self:
            if programme.state != 'draft':
                raise UserError(self.env._(
                    "%s is not a draft.", programme.display_name))
            if not programme.activity_ids:
                raise UserError(self.env._(
                    "%s has no activities on it.", programme.display_name))
            undated = programme.activity_ids.filtered(
                lambda a: not a.date_start or not a.date_finish)
            if undated:
                raise UserError(self.env._(
                    "%(count)s activities have no dates: %(names)s",
                    count=len(undated),
                    names=", ".join(undated[:5].mapped('name'))))
            previous = self.search([
                ('project_id', '=', programme.project_id.id),
                ('state', '=', 'baseline'),
                ('id', '!=', programme.id),
            ])
            previous._action_write({'state': 'superseded'})
            for old in previous:
                old.message_post(body=self.env._(
                    "Superseded by %s.", programme.display_name))
            for activity in programme.activity_ids:
                activity._action_write({
                    'date_start_baseline': activity.date_start,
                    'date_finish_baseline': activity.date_finish,
                })
            programme._action_write({
                'state': 'baseline',
                'date_baseline': fields.Date.context_today(programme),
            })
        return True

    def action_reset_to_draft(self):
        self._check_manager(self.env._("reopen a programme"))
        for programme in self:
            if programme.state == 'superseded':
                raise UserError(self.env._(
                    "%s was superseded. Raise a revised programme rather than "
                    "reopening this one.", programme.display_name))
        self._action_write({'state': 'draft'})
        return True

    def action_cancel(self):
        self._action_write({'state': 'cancelled'})
        return True

    def action_new_revision(self):
        self.ensure_one()
        new = self.copy({'state': 'draft', 'purpose': 'revised'})
        new.message_post(body=self.env._("Raised from %s.", self.display_name))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'construction.programme',
            'res_id': new.id,
            'view_mode': 'form',
        }

    def action_generate_from_packages(self):
        """One activity per package, so a programme starts from what was priced.

        It makes only the packages that are not on the programme already, so it
        can be run again after the bill grows without doubling anything.
        """
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(self.env._("Only a draft programme can be filled in."))
        if not self.boq_id:
            raise UserError(self.env._(
                "%s does not say which bill it lays out.", self.display_name))
        already = self.activity_ids.mapped('package_id')
        made = self.env['construction.programme.activity']
        sequence = max(self.activity_ids.mapped('sequence') or [0])
        for package in self.boq_id.package_ids - already:
            sequence += 10
            made |= made.create({
                'programme_id': self.id,
                'name': package.name,
                'code': package.code,
                'package_id': package.id,
                'work_type_id': package.work_type_id.id,
                'sequence': sequence,
            })
        self.message_post(body=self.env._(
            "%s activities made from the work packages.", len(made)))
        return True

    def action_open_activities(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Activities of %s", self.display_name),
            'res_model': 'construction.programme.activity',
            'domain': [('programme_id', '=', self.id)],
            'context': {'default_programme_id': self.id},
            'view_mode': 'list,form',
        }
