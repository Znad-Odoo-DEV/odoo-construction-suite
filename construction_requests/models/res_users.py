# -*- coding: utf-8 -*-
"""A person's signature, kept once.

A signature is not a property of a box on a page. It is a property of a
person, and copying it onto every request they touch would leave one image
in many places.

So it lives on the user, and the printed page reads it through whoever
actually signed - the submitter, the reviewer, the approver. One image in one
place. When somebody's signature is redrawn, every page printed afterwards
carries the new one and no row has to be found and corrected.

A value copied is a value that disagrees with itself eventually.
"""
from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    construction_signature = fields.Image(
        string="Signature", max_width=1024, max_height=512,
        # A person sees and replaces their own signature on their preferences
        # page (Odoo 20 marks such fields user_writeable, no SELF_ lists).
        user_writeable=True,
        help="Printed on the requests this person submits, reviews or "
             "approves. Uploaded once, not attached to each request.",
    )
