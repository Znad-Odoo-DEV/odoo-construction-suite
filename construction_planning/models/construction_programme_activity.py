# -*- coding: utf-8 -*-
"""An activity: a piece of the priced work, with dates on it.

The weight is not typed. An activity is worth what its package is worth, and
its weight is its share of the programme - so nobody can write eight per cent
against a job that is a fifth of the money, and the weights always come to a
hundred because they are a division rather than a guess.

The baseline dates are written once, when the programme is baselined, and never
again. The working dates move. The difference between the two is the only
honest answer to "are we late", and it exists because there are two sets of
dates rather than one that somebody keeps correcting.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .construction_programme import ACTION_KEY, ACTION_TOKEN, refuse_unless_action


class ConstructionProgrammeActivity(models.Model):
    _name = 'construction.programme.activity'
    _description = "Programme Activity"
    _parent_name = 'parent_id'
    _parent_store = True
    _order = 'programme_id, sequence, date_start, id'

    name = fields.Char(string="Activity", required=True)
    code = fields.Char(
        string="WBS", index=True,
        help="The activity number on the programme: 3.2.1.",
    )
    complete_name = fields.Char(
        string="Full Name", compute='_compute_complete_name',
        store=True, recursive=True,
    )
    programme_id = fields.Many2one(
        'construction.programme', string="Programme", required=True, index=True,
        ondelete='cascade',
    )
    project_id = fields.Many2one(
        related='programme_id.project_id', store=True, index=True,
    )
    company_id = fields.Many2one(related='programme_id.company_id', store=True)
    currency_id = fields.Many2one(related='programme_id.currency_id')
    state = fields.Selection(related='programme_id.state', store=True, index=True)

    parent_id = fields.Many2one(
        'construction.programme.activity', string="Under", index=True,
        ondelete='cascade',
        domain="[('programme_id', '=', programme_id), ('id', '!=', id)]",
    )
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many(
        'construction.programme.activity', 'parent_id', string="Sub-activities",
    )
    is_summary = fields.Boolean(
        string="Summary", compute='_compute_is_summary', store=True,
        help="An activity that only holds others. Its dates and its money are "
             "theirs, so nothing is counted twice.",
    )

    package_id = fields.Many2one(
        'construction.boq.package', string="Work Package", index=True,
        ondelete='restrict',
        domain="[('boq_id', '=', boq_id)]",
        help="What this activity delivers. The money comes from here, so the "
             "programme is cost loaded off the bill rather than typed.",
    )
    boq_id = fields.Many2one(related='programme_id.boq_id', store=True)
    work_type_id = fields.Many2one(
        'construction.work.type', string="Work Type", index=True, ondelete='restrict',
    )
    discipline = fields.Selection(
        related='work_type_id.discipline', store=True, index=True,
    )
    zone_id = fields.Many2one(
        'construction.project.zone', string="Zone", index=True, ondelete='restrict',
        domain="[('project_id', '=', project_id)]",
    )
    responsible_id = fields.Many2one(
        'res.users', string="Responsible",
        domain="[('share', '=', False)]",
    )

    sequence = fields.Integer(string="Sequence", default=10)

    # --- when it is meant to happen -----------------------------------------
    date_start = fields.Date(
        string="Start", index=True, compute='_compute_dates',
        store=True, readonly=False, recursive=True,
    )
    date_finish = fields.Date(
        string="Finish", index=True, compute='_compute_dates',
        store=True, readonly=False, recursive=True,
    )
    duration_days = fields.Integer(
        string="Duration (days)", compute='_compute_duration', store=True,
        help="Worked out from the dates. There is one set of facts here, not "
             "a duration and a pair of dates that disagree.",
    )
    date_start_baseline = fields.Date(
        string="Baseline Start", readonly=True, copy=False,
    )
    date_finish_baseline = fields.Date(
        string="Baseline Finish", readonly=True, copy=False,
    )
    _GUARDED_FIELDS = frozenset({'date_start_baseline', 'date_finish_baseline'})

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
              if key in self._GUARDED_FIELDS and value}
             for vals in vals_list],
            self._GUARDED_FIELDS)
        return super().create(vals_list)

    slip_days = fields.Integer(
        string="Slip (days)", compute='_compute_slip', store=True,
        help="How far the finish has moved from the baseline. Positive is late.",
    )

    predecessor_ids = fields.Many2many(
        'construction.programme.activity', 'construction_programme_activity_link_rel',
        'successor_id', 'predecessor_id', string="After",
        domain="[('programme_id', '=', programme_id), ('id', '!=', id)]",
    )
    successor_ids = fields.Many2many(
        'construction.programme.activity', 'construction_programme_activity_link_rel',
        'predecessor_id', 'successor_id', string="Before",
    )
    out_of_sequence = fields.Boolean(
        string="Out of Sequence", compute='_compute_out_of_sequence',
        store=True,
        help="This activity starts before something it is supposed to follow "
             "has finished.",
    )

    # --- what it is worth ---------------------------------------------------
    amount_planned = fields.Monetary(
        string="Planned Value", compute='_compute_amount_planned',
        store=True, readonly=False, recursive=True,
        currency_field='currency_id',
        help="Taken from the package. Typed only for an activity that carries "
             "money the bill does not - mobilisation, a provisional sum.",
    )
    weight = fields.Float(
        string="Weight %", compute='_compute_weight', store=True,
        help="This activity's share of the programme value. It is a division, "
             "not a judgement, so the weights always come to a hundred.",
    )

    note = fields.Text(string="Note")

    @api.depends('name', 'parent_id.complete_name')
    def _compute_complete_name(self):
        for activity in self:
            if activity.parent_id:
                activity.complete_name = "%s / %s" % (
                    activity.parent_id.complete_name, activity.name or '')
            else:
                activity.complete_name = activity.name or ''

    @api.depends('child_ids')
    def _compute_is_summary(self):
        for activity in self:
            activity.is_summary = bool(activity.child_ids)

    @api.depends('child_ids.date_start', 'child_ids.date_finish')
    def _compute_dates(self):
        """A summary activity runs from the first of its children to the last.

        It has no dates of its own to type - a planner who moves a sub-activity
        past the end of its parent has not created a conflict, they have made
        the parent longer, and that is what the programme should say.
        """
        for activity in self:
            starts = [child.date_start for child in activity.child_ids
                      if child.date_start]
            finishes = [child.date_finish for child in activity.child_ids
                        if child.date_finish]
            if starts:
                activity.date_start = min(starts)
            if finishes:
                activity.date_finish = max(finishes)

    @api.depends('date_start', 'date_finish')
    def _compute_duration(self):
        for activity in self:
            if activity.date_start and activity.date_finish:
                activity.duration_days = (
                    activity.date_finish - activity.date_start).days + 1
            else:
                activity.duration_days = 0

    @api.depends('date_finish', 'date_finish_baseline')
    def _compute_slip(self):
        for activity in self:
            if activity.date_finish and activity.date_finish_baseline:
                activity.slip_days = (
                    activity.date_finish - activity.date_finish_baseline).days
            else:
                activity.slip_days = 0

    @api.depends('date_start', 'predecessor_ids.date_finish')
    def _compute_out_of_sequence(self):
        for activity in self:
            latest = [p.date_finish for p in activity.predecessor_ids
                      if p.date_finish]
            activity.out_of_sequence = bool(
                latest and activity.date_start and activity.date_start <= max(latest))

    @api.depends('package_id.amount_total', 'child_ids.amount_planned')
    def _compute_amount_planned(self):
        """A summary activity is worth what it holds; a working one, its package.

        Both together would count the same money twice, which is the usual way
        a cost loaded programme comes to more than the contract.
        """
        for activity in self:
            if activity.child_ids:
                activity.amount_planned = sum(
                    activity.child_ids.mapped('amount_planned'))
            elif activity.package_id:
                activity.amount_planned = activity.package_id.amount_total

    @api.depends('amount_planned', 'programme_id.amount_planned')
    def _compute_weight(self):
        for activity in self:
            total = activity.programme_id.amount_planned
            activity.weight = (
                activity.amount_planned / total * 100.0 if total else 0.0)

    @api.constrains('parent_id')
    def _check_hierarchy(self):
        if self._has_cycle():
            raise ValidationError(self.env._(
                "An activity cannot sit under itself."))

    @api.constrains('predecessor_ids')
    def _check_no_dependency_loop(self):
        """Follow the links forward; if we arrive back where we started, stop.

        A programme with a loop in it cannot be scheduled by anything, and the
        loop is always made by somebody linking two activities the wrong way
        round rather than on purpose.
        """
        for activity in self:
            seen, ahead = set(), activity.predecessor_ids
            while ahead:
                if activity in ahead:
                    raise ValidationError(self.env._(
                        "%s would have to happen before itself.",
                        activity.display_name))
                seen |= set(ahead.ids)
                ahead = ahead.mapped('predecessor_ids').filtered(
                    lambda a: a.id not in seen)

    @api.constrains('date_start', 'date_finish')
    def _check_dates(self):
        for activity in self:
            if (activity.date_start and activity.date_finish
                    and activity.date_finish < activity.date_start):
                raise ValidationError(self.env._(
                    "%s finishes before it starts.", activity.display_name))

    @api.constrains('package_id', 'programme_id')
    def _check_package_project(self):
        for activity in self:
            if (activity.package_id
                    and activity.package_id.project_id != activity.project_id):
                raise ValidationError(self.env._(
                    "%(package)s is not a package of %(project)s.",
                    package=activity.package_id.display_name,
                    project=activity.project_id.display_name))

    @api.onchange('package_id')
    def _onchange_package_id(self):
        if self.package_id:
            if not self.name:
                self.name = self.package_id.name
            if not self.code:
                self.code = self.package_id.code
            if not self.work_type_id:
                self.work_type_id = self.package_id.work_type_id

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for activity in self:
            if activity.code:
                activity.display_name = "[%s] %s" % (activity.code,
                                                     activity.name or '')
            else:
                activity.display_name = activity.name or ''
