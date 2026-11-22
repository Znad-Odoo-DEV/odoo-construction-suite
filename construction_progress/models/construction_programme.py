# -*- coding: utf-8 -*-
"""The programme, totalled against what has been built."""
from odoo import api, fields, models


class ConstructionProgramme(models.Model):
    _inherit = 'construction.programme'

    amount_earned = fields.Monetary(
        string="Earned Value", compute='_compute_earned',
        currency_field='currency_id',
    )
    amount_planned_to_date = fields.Monetary(
        string="Should Have Earned", compute='_compute_earned',
        currency_field='currency_id',
    )
    schedule_variance = fields.Monetary(
        string="Schedule Variance", compute='_compute_earned',
        currency_field='currency_id',
    )
    percent_complete = fields.Float(
        string="Complete %", compute='_compute_earned',
    )

    @api.depends('activity_ids.amount_earned', 'activity_ids.parent_id',
                 'amount_planned')
    def _compute_earned(self):
        for programme in self:
            # the top of the tree only, for the same reason the money is
            tops = programme.activity_ids.filtered(lambda a: not a.parent_id)
            programme.amount_earned = sum(tops.mapped('amount_earned'))
            programme.amount_planned_to_date = sum(
                tops.mapped('amount_planned_to_date'))
            programme.schedule_variance = (
                programme.amount_earned - programme.amount_planned_to_date)
            programme.percent_complete = (
                programme.amount_earned / programme.amount_planned * 100.0
                if programme.amount_planned else 0.0)
