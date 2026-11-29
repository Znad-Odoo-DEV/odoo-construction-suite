# -*- coding: utf-8 -*-
"""Tools in the hands of an employee: custody."""
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    construction_custody_count = fields.Integer(
        string="Custody", compute='_compute_construction_custody_count',
        groups='stock.group_stock_user',
    )

    def _construction_custody_locations(self):
        return self.env['stock.location'].with_context(active_test=False).search(
            [('construction_custody_employee_id', 'in', self.ids)])

    def _compute_construction_custody_count(self):
        data = self.env['stock.quant']._read_group(
            [('location_id.construction_custody_employee_id', 'in', self.ids),
             ('quantity', '>', 0)],
            ['location_id'], ['__count'])
        counts = {}
        for location, count in data:
            emp_id = location.construction_custody_employee_id.id
            counts[emp_id] = counts.get(emp_id, 0) + count
        for employee in self:
            employee.construction_custody_count = counts.get(employee._origin.id or employee.id, 0)

    def _construction_check_stock_user(self):
        if not self.env.su and not self.env.user.has_group('stock.group_stock_user'):
            raise AccessError(_("Only inventory users can hand over or take back tools."))

    def _construction_custody_location(self, company=None):
        """The internal location holding what this employee has been handed,
        made on first use under the company's "Custody" view location. It
        belongs to no warehouse, so no site forecast counts it."""
        self.ensure_one()
        self._construction_check_stock_user()
        company = company or self.env.company
        Location = self.env['stock.location'].with_context(active_test=False)
        location = Location.search([
            ('construction_custody_employee_id', '=', self.id),
            ('company_id', '=', company.id)], limit=1)
        if location:
            if not location.active:
                location.sudo().active = True
            return location
        # Made on demand, also for a storekeeper who may not create locations:
        # the values are fixed here and nothing from the caller is taken in.
        Location = Location.sudo()
        root = Location.search([
            ('name', '=', 'Custody'), ('usage', '=', 'view'),
            ('location_id', '=', False), ('company_id', '=', company.id)], limit=1)
        if not root:
            root = Location.create({
                'name': 'Custody', 'usage': 'view', 'company_id': company.id})
        return Location.create({
            'name': self.name,
            'usage': 'internal',
            'location_id': root.id,
            'company_id': company.id,
            'construction_custody_employee_id': self.id,
        }).with_env(self.env)

    def action_construction_open_custody(self):
        self.ensure_one()
        self._construction_check_stock_user()
        locations = self._construction_custody_locations()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Custody: %s", self.name),
            'res_model': 'stock.quant',
            'view_mode': 'list',
            'views': [(self.env.ref('construction_store.view_stock_quant_custody_list').id, 'list')],
            'domain': [('location_id', 'in', locations.ids), ('quantity', '>', 0)],
            'context': {'create': False, 'edit': False, 'delete': False},
        }

    def _construction_own_store(self):
        """The user's first site store in the current company, if he has one."""
        return self.env.user.construction_warehouse_ids.filtered(
            lambda w: w.company_id == self.env.company)[:1]

    def _construction_transfer_action(self, source, dest, name):
        picking_type = self.env['stock.picking.type']
        domain = [('code', '=', 'internal'),
                  ('company_id', '=', self.env.company.id)]
        store = self._construction_own_store()
        if store:
            picking_type = picking_type.search(
                domain + [('warehouse_id', '=', store.id)], limit=1)
        if not picking_type:
            picking_type = picking_type.search(domain, limit=1)
        if not picking_type:
            raise UserError(_("There is no internal operation type for %s.",
                              self.env.company.name))
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': 'stock.picking',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': {
                'default_picking_type_id': picking_type.id,
                'default_location_id': source.id if source else False,
                'default_location_dest_id': dest.id if dest else False,
            },
        }

    def action_construction_hand_over(self):
        self.ensure_one()
        custody = self._construction_custody_location(self.env.company)
        return self._construction_transfer_action(
            self._construction_own_store().lot_stock_id, custody, _("Hand Over Tools"))

    def action_construction_return(self):
        self.ensure_one()
        custody = self._construction_custody_location(self.env.company)
        return self._construction_transfer_action(custody, False, _("Return Tools"))
