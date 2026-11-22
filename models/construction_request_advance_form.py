# -*- coding: utf-8 -*-
"""The advance request form the employee signs, and the signed copy of it.

An advance is money lent against a salary, and the employee's signature on the
amount and the months is what makes the deductions agreed rather than imposed.
The office prints the form from the request, the employee signs the paper, and
the scanned PDF is attached to the request. A draft advance request is not
submitted without it: Submit opens a small window with the form to download and,
once it is downloaded, the place to upload the signed copy.

A request submitted before this existed has no signed form. Its Print button
gives the same page, and the signed copy is attached on the request.
"""
import base64
import binascii

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.mimetypes import guess_mimetype

ADVANCE_FORM_REPORT = 'construction_requests_payroll.action_report_advance_request_form'


def _is_pdf(data):
    """Whether a base64 file value holds a PDF, by its content, not its name."""
    try:
        raw = base64.b64decode(data, validate=False)
    except (binascii.Error, ValueError, TypeError):
        return False
    return guess_mimetype(raw) == 'application/pdf'


class ConstructionRequest(models.Model):
    _inherit = 'construction.request'

    signed_advance_form = fields.Binary(
        string="Signed Request Form", attachment=True, copy=False,
        help="The advance request form printed from this request and signed by "
             "the employee, scanned as a PDF. An advance request is not "
             "submitted without it.",
    )
    signed_advance_form_filename = fields.Char(
        string="Signed Request Form Filename", copy=False)

    # Uploading it posts it in the chatter too, with who sent it and when.
    def _visible_files(self):
        return super()._visible_files() + ('signed_advance_form',)

    @api.constrains('signed_advance_form')
    def _check_signed_advance_form_is_pdf(self):
        for rec in self.with_context(bin_size=False):
            if rec.signed_advance_form and not _is_pdf(rec.signed_advance_form):
                raise ValidationError(self.env._(
                    "The signed request form of %s must be a PDF file.",
                    rec.display_name))

    def action_submit(self):
        """A draft advance request goes with the form its employee signed.

        Without it, Submit on one request opens the window that gives the form
        and takes the signed copy back; the window submits the request once
        the copy is attached. Several at once cannot open one window each, so
        they are refused by name.
        """
        unsigned = self.filtered(
            lambda r: r.type_code == 'ASR' and r.state == 'draft'
            and not r.signed_advance_form)
        if unsigned:
            if len(self) == 1:
                return self._action_open_advance_form_wizard()
            raise UserError(self.env._(
                "These advance requests have no form signed by their employee: "
                "%s. Submit each one on its own to print its form and attach "
                "the signed copy.",
                ", ".join(unsigned.mapped('display_name'))))
        return super().action_submit()

    def _action_open_advance_form_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Signed Request Form"),
            'res_model': 'construction.advance.form.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_request_id': self.id},
        }

    # ------------------------------------------------------------------
    # what the printed form reads
    # ------------------------------------------------------------------
    def _advance_form_passport(self):
        """The passport number, for a person allowed to see it.

        The number is behind the HR officer group. Anyone else who prints the
        form gets an empty line, filled in by hand, rather than an access
        error or a number they are not meant to read.
        """
        self.ensure_one()
        if not self.env.user.has_group('hr.group_hr_user'):
            return ''
        return self.employee_passport or ''

    def _advance_form_photo(self):
        """The employee's photo for the printed form, or nothing.

        An employee with no photo carries the letters avatar Odoo draws for
        them. On paper that does not help anyone tell who signed, so it is
        left off rather than printed.
        """
        self.ensure_one()
        photo = self.with_context(bin_size=False).employee_image
        if not photo:
            return False
        try:
            mimetype = guess_mimetype(base64.b64decode(photo))
        except (binascii.Error, ValueError, TypeError):
            return False
        if not mimetype.startswith('image/') or 'svg' in mimetype:
            return False
        return photo

    def _advance_form_date(self):
        """The day the request was submitted, or today on a draft."""
        self.ensure_one()
        if self.date_request:
            return fields.Datetime.context_timestamp(self, self.date_request).date()
        return fields.Date.context_today(self)
