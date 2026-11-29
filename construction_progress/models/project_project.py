# -*- coding: utf-8 -*-
"""The project, told how far along it is - as a division, not an opinion.

And told what the contract lets the client hold back from each interim
certificate: the retention, and the share of each certificate that recovers the
advance he paid - and the advance itself. All are terms of the contract with
the employer, so they sit on the job, not on each invoice.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ProjectProject(models.Model):
    _inherit = 'project.project'

    construction_progress_ids = fields.One2many(
        'construction.progress.period', 'project_id', string="Measurements",
    )
    construction_progress_count = fields.Integer(
        string="Number of Measurements", compute='_compute_construction_progress',
    )
    construction_amount_earned = fields.Monetary(
        string="Earned to Date", compute='_compute_construction_progress',
        currency_field='currency_id',
    )
    construction_percent_complete = fields.Float(
        string="Complete %", compute='_compute_construction_progress',
    )
    construction_retention_percent = fields.Float(
        string="Retention %", digits=(16, 2), tracking=True,
        help="The share of each interim certificate the client holds back "
             "until the job is handed over. Taken off the client invoice of "
             "every approved measurement.",
    )
    construction_advance_recovery_percent = fields.Float(
        string="Advance Recovery %", digits=(16, 2), tracking=True,
        help="The share of each interim certificate that pays back the "
             "advance the client paid. Taken off the client invoice of every "
             "approved measurement until the advance is recovered: each "
             "certificate takes this share of its work, but never more than "
             "the advance invoiced and posted less what the job's live "
             "certificates, drafts included, already recovered. Nothing is "
             "taken back of an advance that was never invoiced.",
    )
    construction_advance_percent = fields.Float(
        string="Advance %", digits=(16, 2), tracking=True,
        help="The contract advance as a share of the approved bill's value. "
             "Typing it fills the advance amount; a later revision of the "
             "bill leaves the amount as it is, as the contract advance does "
             "not move with variations.",
    )
    construction_advance_amount = fields.Monetary(
        string="Contract Advance", currency_field='currency_id',
        compute='_compute_construction_advance_amount', store=True, readonly=False,
        tracking=True,
        help="The advance the contract lets the client pay up front, "
             "invoiced to him as a tax invoice with Create Advance Invoice. "
             "Filled from the advance % and the approved bill's value, or "
             "typed as the contract states it.",
    )

    @api.constrains('construction_retention_percent', 'construction_advance_recovery_percent')
    def _check_construction_certificate_percents(self):
        for project in self:
            retention = project.construction_retention_percent
            recovery = project.construction_advance_recovery_percent
            if (not 0.0 <= retention <= 100.0 or not 0.0 <= recovery <= 100.0
                    or retention + recovery > 100.0):
                raise ValidationError(self.env._(
                    "%s: retention and advance recovery are each between 0 "
                    "and 100%%, and together no more than the certificate.",
                    project.display_name))

    @api.constrains('construction_advance_percent', 'construction_advance_amount')
    def _check_construction_advance(self):
        for project in self:
            if (not 0.0 <= project.construction_advance_percent <= 100.0
                    or project.construction_advance_amount < 0.0):
                raise ValidationError(self.env._(
                    "%s: the advance is between 0 and 100%% of the bill, and "
                    "never a negative amount.", project.display_name))

    # The bill's value is read, not depended on: the advance is fixed by the
    # contract when it is agreed, and a variation approved later does not
    # change what the client paid up front.
    @api.depends('construction_advance_percent')
    def _compute_construction_advance_amount(self):
        for project in self:
            project.construction_advance_amount = project.currency_id.round(
                project.construction_boq_amount * project.construction_advance_percent / 100.0)

    @api.depends('construction_progress_ids.state', 'construction_progress_ids.amount_period',
                 'construction_boq_amount')
    def _compute_construction_progress(self):
        for project in self:
            approved = project.construction_progress_ids.filtered(
                lambda period: period.state == 'approved')
            project.construction_progress_count = len(project.construction_progress_ids)
            project.construction_amount_earned = sum(approved.mapped('amount_period'))
            project.construction_percent_complete = (
                project.construction_amount_earned / project.construction_boq_amount * 100.0
                if project.construction_boq_amount else 0.0)

    def action_open_progress(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Measurements of %s", self.display_name),
            'res_model': 'construction.progress.period',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
            'view_mode': 'list,form',
        }

    def action_open_s_curve(self):
        """The S-curve of this job: planned against earned, month by month."""
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'construction_progress.action_construction_progress_curve')
        action.update({
            'name': self.env._("S-Curve of %s", self.display_name),
            'domain': [('project_id', '=', self.id)],
        })
        return action
