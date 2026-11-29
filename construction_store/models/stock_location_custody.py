# -*- coding: utf-8 -*-
"""A location can be the custody of one employee."""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class StockLocation(models.Model):
    _inherit = 'stock.location'

    construction_custody_employee_id = fields.Many2one(
        'hr.employee', string="Custody Of", index=True, copy=False,
        ondelete='restrict', check_company=False,
        help="The employee who holds what is in this location, such as power "
             "tools handed out against his name.",
    )

    _construction_custody_employee_company_uniq = models.Constraint(
        'unique(construction_custody_employee_id, company_id)',
        "An employee has one custody location per company.",
    )

    @api.constrains('construction_custody_employee_id', 'usage')
    def _check_construction_custody_usage(self):
        for location in self:
            if location.construction_custody_employee_id and location.usage != 'internal':
                raise ValidationError(_("A custody location must be internal."))
