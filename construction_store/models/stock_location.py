# -*- coding: utf-8 -*-
"""A store belongs to a project, and says who keeps it.

A location knows its warehouse and its company, and on a construction site that
is not enough to answer "what is on this site's store" without knowing which
project the store belongs to.
"""
from odoo import fields, models


class StockLocation(models.Model):
    _inherit = 'stock.location'

    construction_project_id = fields.Many2one(
        'project.project', string="Construction Project", index=True,
        help="The job this store serves. Set it and stock can be read per "
             "project as well as per warehouse.",
    )
    construction_storekeeper_id = fields.Many2one(
        'hr.employee', string="Storekeeper",
        help="Who answers for what is on these shelves.",
    )

    def _construction_store_project(self):
        """The project this store serves: its own, or - for a shelf under a
        site store - the one set on its warehouse's stock location, where the
        project of a site store is kept. An employee's custody serves none."""
        self.ensure_one()
        if self.usage != 'internal' or self.construction_custody_employee_id:
            return self.env['project.project']
        return self.construction_project_id or self.warehouse_id.lot_stock_id.construction_project_id
