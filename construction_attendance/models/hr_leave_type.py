# -*- coding: utf-8 -*-
from odoo import fields, models


class HrLeaveType(models.Model):
    """Which kinds of leave write to the office when they are approved.

    The template is the switch. A type with one opens the email window on its
    first approval; a type with none is approved the way Odoo approves it. So
    turning the email off for a type is emptying a field, and giving another
    type a different wording is choosing another template - neither is code.
    """
    _inherit = 'hr.work.entry.type'

    construction_first_approval_template_id = fields.Many2one(
        'mail.template', string="Email on First Approval",
        domain="[('model', '=', 'hr.leave')]", ondelete='set null',
        help="With a template here, Approve opens the email ready to be read, "
             "edited and sent, and the request is approved when it is sent. "
             "Empty: the request is approved at once and nothing is sent.",
    )
    construction_second_approval_template_id = fields.Many2one(
        'mail.template', string="Email on Second Approval",
        domain="[('model', '=', 'hr.leave')]", ondelete='set null',
        help="With a template here, the request asks HR for the leave "
             "salaries and the air ticket once it is submitted, and its "
             "second approval opens this email - to the accounts department - "
             "and is given when the email is sent. Only used on types with "
             "two approvals.",
    )
