# -*- coding: utf-8 -*-
"""How much of the client's retention to release, and its tax invoice."""
from odoo import api, fields, models


class ConstructionRetentionRelease(models.TransientModel):
    _name = 'construction.retention.release'
    _description = "Client Retention Release"

    project_id = fields.Many2one(
        'project.project', string="Project", required=True, readonly=True,
        ondelete='cascade')
    currency_id = fields.Many2one(
        'res.currency', compute='_compute_figures')
    retention_held = fields.Monetary(
        string="Retention Held", compute='_compute_figures',
        currency_field='currency_id')
    retention_released = fields.Monetary(
        string="Retention Released", compute='_compute_figures',
        currency_field='currency_id')
    retention_to_release = fields.Monetary(
        string="Retention Left", compute='_compute_figures',
        currency_field='currency_id')
    amount = fields.Monetary(
        string="Amount to Release", currency_field='currency_id',
        compute='_compute_amount', store=True, readonly=False,
        help="What this release invoice gives back, before VAT. At most the "
             "retention left: what the posted certificates held back less "
             "what release invoices, drafts included, already gave back.")

    @api.depends('project_id')
    def _compute_figures(self):
        # the figures are read as superuser: only for a job the user can read
        self.project_id.check_access('read')
        figures = self.project_id._construction_client_billing_figures()
        for wizard in self:
            project = wizard.project_id
            values = figures.get(project.id) or dict.fromkeys(
                ('retention_held', 'retention_released'), 0.0)
            wizard.currency_id = (project._construction_billing_company().currency_id
                                  if project else self.env.company.currency_id)
            wizard.retention_held = values['retention_held']
            wizard.retention_released = values['retention_released']
            wizard.retention_to_release = (
                values['retention_held'] - values['retention_released'])

    @api.depends('project_id')
    def _compute_amount(self):
        for wizard in self:
            wizard.amount = max(wizard.retention_to_release, 0.0)

    def action_create_invoice(self):
        self.ensure_one()
        move = self.project_id._construction_create_retention_release(self.amount)
        return move._get_records_action(
            name=self.env._("Retention Release Invoice"))
