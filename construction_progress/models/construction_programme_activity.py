# -*- coding: utf-8 -*-
"""The programme, told what has actually been built.

An activity delivers a package, a package is a set of bill items, and a
measurement claims quantities of bill items. So the earned value of an activity
is the measured value of its package's items, and nothing has to be reported
twice: a site engineer measures a wall, and the programme moves.

Against that sits the planned value: what the baseline said should have been
earned by today, worked out by running each activity's money out evenly across
its own duration. That is the straight line every S-curve is built from, and
the difference between the two is the schedule variance the client asks about.
"""
from odoo import api, fields, models


class ConstructionProgrammeActivity(models.Model):
    _inherit = 'construction.programme.activity'

    amount_earned = fields.Monetary(
        string="Earned Value", compute='_compute_earned',
        currency_field='currency_id',
        help="What has been measured and approved against this activity's "
             "package, at bill rates.",
    )
    percent_complete = fields.Float(
        string="Complete %", compute='_compute_earned',
        help="Earned over planned. Nobody types it.",
    )
    amount_planned_to_date = fields.Monetary(
        string="Should Have Earned", compute='_compute_earned',
        currency_field='currency_id',
        help="What the baseline says should have been earned by today, the "
             "activity's money spread evenly over its own duration.",
    )
    schedule_variance = fields.Monetary(
        string="Schedule Variance", compute='_compute_earned',
        currency_field='currency_id',
        help="Earned less what should have been earned. Negative is behind.",
    )

    @api.depends('package_id', 'child_ids', 'amount_planned',
                 'date_start_baseline', 'date_finish_baseline')
    def _compute_earned(self):
        today = fields.Date.context_today(self)
        Line = self.env['construction.progress.line']
        for activity in self:
            if activity.child_ids:
                # a summary earns what its children earn, the same way it is
                # worth what they are worth
                activity.amount_earned = sum(
                    activity.child_ids.mapped('amount_earned'))
                activity.amount_planned_to_date = sum(
                    activity.child_ids.mapped('amount_planned_to_date'))
            else:
                items = activity.package_id.line_ids
                measured = Line.search([
                    ('boq_line_id', 'in', items.ids),
                    ('state', '=', 'approved'),
                ]) if items else Line.browse()
                if activity.zone_id:
                    measured = measured.filtered(
                        lambda line: line.zone_id == activity.zone_id
                        or not line.zone_id)
                activity.amount_earned = sum(measured.mapped('amount_period'))
                activity.amount_planned_to_date = activity._planned_to(today)
            activity.percent_complete = (
                activity.amount_earned / activity.amount_planned * 100.0
                if activity.amount_planned else 0.0)
            activity.schedule_variance = (
                activity.amount_earned - activity.amount_planned_to_date)

    def _planned_to(self, day):
        """The activity's money run out evenly between its baseline dates.

        Evenly, and not by any curve: a curve is a guess about how a trade
        ramps up, and a guess dressed as arithmetic is worse than a straight
        line everybody understands.
        """
        self.ensure_one()
        start = self.date_start_baseline or self.date_start
        finish = self.date_finish_baseline or self.date_finish
        if not start or not finish or not self.amount_planned:
            return 0.0
        if day >= finish:
            return self.amount_planned
        if day < start:
            return 0.0
        whole = (finish - start).days + 1
        done = (day - start).days + 1
        return self.amount_planned * done / whole
