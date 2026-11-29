# -*- coding: utf-8 -*-
"""The purchase agreement knows which job and which subcontract it serves.

A subcontract's call-off is a purchase agreement (blanket order) with the
orders raised against it. Odoo lacks only the two things the site asks of it:
the project, and the framework subcontract whose rates it draws on.
"""
from odoo import fields, models


class PurchaseRequisition(models.Model):
    _inherit = 'purchase.requisition'

    construction_project_id = fields.Many2one(
        'project.project', string="Project", index=True, tracking=True,
        help="The job this agreement is for.")
    construction_subcontract_id = fields.Many2one(
        'construction.subcontract', string="Subcontract", index=True, tracking=True,
        help="The framework subcontract this agreement is called off.")
    construction_scope = fields.Char(
        string="Scope of Work",
        help="What the subcontractor does under this agreement.")
    construction_certificate_ids = fields.One2many(
        'construction.request', 'requisition_id', string="Payment Certificates",
        domain=[('type_code', '=', 'SPC')])
    construction_certificate_count = fields.Integer(
        string="Certificates", compute='_compute_construction_certificate_count')

    def _compute_construction_certificate_count(self):
        grouped = self.env['construction.request'].sudo()._read_group(
            [('requisition_id', 'in', self.ids), ('type_code', '=', 'SPC')],
            ['requisition_id'], ['__count'])
        counts = {requisition.id: count for requisition, count in grouped}
        for requisition in self:
            requisition.construction_certificate_count = counts.get(requisition.id, 0)

    def action_open_construction_certificates(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Payment Certificates"),
            'res_model': 'construction.request',
            'view_mode': 'list,form',
            'domain': [('requisition_id', '=', self.id), ('type_code', '=', 'SPC')],
            'context': {'default_requisition_id': self.id},
        }
