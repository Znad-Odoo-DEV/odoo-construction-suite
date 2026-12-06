# -*- coding: utf-8 -*-
"""The HR side of a request, and what approving one produces.

These fields are here rather than on construction.request because only the advance and
the notice of resigning have them. A resignation has a last day of duty; a
payment certificate does not, and should not be asked about it. Leave requests
are raised in Time Off, with their own fields.

The "amount in words" is not stored - a report can spell a number, and a
column that stores the spelling of another column disagrees with it eventually.
"""
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ConstructionRequest(models.Model):
    _inherit = 'construction.request'

    # A document HR keeps: the signed resignation notice. Adding it
    # here puts it in the chatter when it is uploaded, which is where somebody
    # looks for a signed notice a year later.
    def _visible_files(self):
        return super()._visible_files() + ('signed_nor',)

    # ------------------------------------------------------------------
    # what the employee file already knows
    # ------------------------------------------------------------------
    # Read through the link, not copied onto the request: a leaver whose
    # passport was renewed would otherwise have two numbers on file and no way
    # to tell which was current. A related field is one number, and it is the
    # one on the employee today.
    # The number the office knows a person by, and the one every approval
    # email prints. It is registration_number on hr.employee.
    #
    # Computed rather than related, as the system: the contract figures are
    # behind the HR groups, and a requester or an approver is not HR. A
    # related field would inherit those groups and go blank on the very form
    # that has to print them.
    employee_code = fields.Char(
        string="Employee ID", compute='_compute_payroll_employee_fields')
    employee_nationality = fields.Char(
        string="Nationality", compute='_compute_payroll_employee_fields')
    # passport_id and job_title live on hr.version in 19 and reach hr.employee
    # by delegation, so the path is the same and the field is behind
    # hr.group_hr_user - which is right: a passport number is not for everyone
    # who can raise a request.
    employee_passport = fields.Char(
        related='employee_id.passport_id', string="Passport #", readonly=True,
        groups="hr.group_hr_user")
    employee_job = fields.Char(
        related='employee_id.job_title', string="Designation", readonly=True)
    employee_joining_date = fields.Date(
        string="Date of Joining", compute='_compute_payroll_employee_fields')
    employee_position = fields.Char(
        string="Position", compute='_compute_payroll_employee_fields')

    @api.depends('employee_id')
    def _compute_payroll_employee_fields(self):
        for rec in self:
            employee = rec.employee_id.sudo()
            rec.employee_code = employee.registration_number or False
            rec.employee_nationality = employee.country_id.name or False
            rec.employee_joining_date = employee.contract_date_start or False
            rec.employee_position = employee.job_title or False

    # Every other request this employee has raised, as a query rather than a
    # stored copy.
    other_request_ids = fields.One2many(
        'construction.request', compute='_compute_other_requests',
        string="Previous Requests",
    )

    # ------------------------------------------------------------------
    # resigning: RES
    # ------------------------------------------------------------------
    resignation_reason = fields.Char(string="Reason for Resigning")
    last_day_of_duty = fields.Date(string="Last Day of Duty", tracking=True)
    # Two ways of leaving, and they are measured to different dates.
    leaving_reason = fields.Selection(
        [('resign', "Resigning"), ('no_renew', "Not Renewing")],
        string="Leaving By", tracking=True,
        help="A resignation is measured to the last day of duty; a "
             "non-renewal to the visa's expiry.",
    )
    end_of_service_date = fields.Date(
        string="End of Service Date",
        help="The last day worked. The settlement is calculated to it.",
    )
    # Odoo's own field on hr.employee, behind hr.group_hr_user - which is
    # right, a visa number is not for everybody who can raise a request.
    employee_visa_expiry = fields.Date(
        related='employee_id.visa_expire', string="Visa Expiry",
        readonly=True, groups="hr.group_hr_user")

    # ------------------------------------------------------------------
    # the notice period
    # ------------------------------------------------------------------
    # A month's notice, checked before the request can go anywhere. It is not
    # decoration: submitting the notice is guarded by it, so a resignation
    # giving less than thirty days cannot be submitted at all.
    #
    # The notice is measured from today, not from a date somebody typed.
    #
    # And the warning is not stored as HTML. A message to a person is not data.
    # The banner is on the form, written once in the view, and the database
    # holds the number of days it was worked out from.
    NOTICE_DAYS = 30

    notice_deadline = fields.Date(
        string="Notice Measured To", compute='_compute_notice',
        help="The last day of duty for a resignation, the visa expiry for a "
             "non-renewal.",
    )
    notice_days = fields.Integer(
        string="Days of Notice", compute='_compute_notice',
        help="From today to the date above. Negative when it has passed.",
    )
    notice_is_short = fields.Boolean(
        string="Short Notice", compute='_compute_notice',
        help="Fewer than thirty days, or no date to measure to.",
    )

    @api.depends('leaving_reason', 'last_day_of_duty', 'end_of_service_date',
                 'employee_visa_expiry', 'type_code')
    def _compute_notice(self):
        today = fields.Date.context_today(self)
        for rec in self:
            deadline = False
            if rec.leaving_reason == 'resign':
                deadline = rec.end_of_service_date or rec.last_day_of_duty
            elif rec.leaving_reason == 'no_renew':
                deadline = rec.employee_visa_expiry
            rec.notice_deadline = deadline
            rec.notice_days = (deadline - today).days if deadline else 0
            # No date is short notice, not adequate notice - a rule that lets
            # everything through when a field is empty is not a rule.
            rec.notice_is_short = (
                rec.type_code == 'RES'
                and (not deadline or rec.notice_days < rec.NOTICE_DAYS))

    def action_submit(self):
        """A resignation gives a month, or it does not go.

        Refusing at submission is
        the point: a notice period that is discovered at approval has already
        been agreed with somebody by then.

        The message says the number of days and the date it was measured to,
        because "short notice" on its own sends a person back to the form to
        guess which of the two dates is wrong.
        """
        for rec in self:
            if rec.type_code != 'RES' or not rec.notice_is_short:
                continue
            if not rec.leaving_reason:
                raise UserError(self.env._(
                    "Say whether %s is a resignation or a non-renewal. The "
                    "notice period is measured to a different date for each.",
                    rec.display_name))
            if not rec.notice_deadline:
                raise UserError(self.env._(
                    "%(request)s has no date to measure the notice period to. "
                    "A resignation needs its end of service date; a "
                    "non-renewal needs the employee's visa expiry.",
                    request=rec.display_name))
            raise UserError(self.env._(
                "%(request)s gives %(days)s day(s) of notice, to "
                "%(deadline)s. %(needed)s are required.",
                request=rec.display_name, days=rec.notice_days,
                deadline=rec.notice_deadline, needed=rec.NOTICE_DAYS))
        return super().action_submit()

    hr_note = fields.Text(string="HR Review & Note")
    signed_nor = fields.Binary(string="Signed Notice of Resigning",
                               attachment=True)
    signed_nor_filename = fields.Char(string="Signed Notice Filename")

    # ------------------------------------------------------------------
    # advance: ASR
    # ------------------------------------------------------------------
    advance_reason = fields.Char(string="Reason for the Advance")
    repayment_method = fields.Selection(
        [('salary', "Salary Deduction"), ('separately', "Paid Separately")],
        string="Repaid By", default='salary',
    )
    supporting_notes = fields.Text(string="Supporting Notes")
    approval_email_sent = fields.Boolean(
        string="Approval Email Sent", copy=False, readonly=True,
        help="So that reopening and re-approving a request does not send the "
             "accounts department a second copy of the same instruction.",
    )

    # The advance page prints two sentences about how the money comes back:
    # "Repayment Summary" and "Received in full by". Typed prose such as
    # "Monthly salary deduction of 500 from Oct to Feb" sits beside an
    # installment schedule holding those same facts as dates and amounts. Two
    # accounts of one thing, and the prose is the one that goes stale when a
    # repayment is rescheduled.
    #
    # Both are read off the schedule now. Change the schedule and the page
    # changes with it; leave the schedule empty and the page says so rather
    # than printing a sentence that was true in March.
    repayment_summary = fields.Char(
        string="Repayment Summary", compute='_compute_repayment',
        help="Composed from the installments, so it cannot disagree with them.",
    )
    repaid_in_full_by = fields.Date(
        string="Received in Full By", compute='_compute_repayment',
        help="The last installment's due date.",
    )

    @api.depends('repayment_method', 'currency_id',
                 'installment_ids.due_date', 'installment_ids.amount')
    def _compute_repayment(self):
        for rec in self:
            installments = rec.installment_ids.filtered('due_date')
            if not installments:
                rec.repayment_summary = ''
                rec.repaid_in_full_by = False
                continue
            dates = sorted(installments.mapped('due_date'))
            rec.repaid_in_full_by = dates[-1]
            total = sum(installments.mapped('amount'))
            method = dict(rec._fields['repayment_method'].selection).get(
                rec.repayment_method, "Repayment")
            rec.repayment_summary = "%s, %s installment(s) from %s to %s, %s" % (
                method, len(installments),
                dates[0].strftime('%B %Y'), dates[-1].strftime('%B %Y'),
                rec.currency_id.amount_to_text(total) if rec.currency_id
                else "%.2f" % total)

    # ------------------------------------------------------------------
    # what it produced, so it is visible and cannot be produced twice
    # ------------------------------------------------------------------
    advance_id = fields.Many2one(
        'construction.advance', string="Advance", readonly=True, copy=False,
    )
    end_of_service_id = fields.Many2one(
        'construction.end.of.service', string="Final Settlement", readonly=True, copy=False,
    )
    produced_count = fields.Integer(
        string="Produced", compute='_compute_produced_count',
    )

    @api.depends('employee_id')
    def _compute_other_requests(self):
        for rec in self:
            if not rec.employee_id:
                rec.other_request_ids = False
                continue
            rec.other_request_ids = self.search([
                ('employee_id', '=', rec.employee_id.id),
                ('id', '!=', rec._origin.id or 0),
            ], order='date_request desc', limit=20)

    @api.depends('advance_id', 'end_of_service_id')
    def _compute_produced_count(self):
        for rec in self:
            rec.produced_count = (
                (1 if rec.advance_id else 0)
                + (1 if rec.end_of_service_id else 0))

    # ------------------------------------------------------------------
    # approval
    # ------------------------------------------------------------------
    def _on_approved(self):
        """Make whatever this kind of approved request is for.

        Every branch is idempotent: a request that has already produced its
        record does not produce a second one. Approving twice is refused
        upstream, but a script, an import or a repair can call this again and
        should not double a settlement.
        """
        super()._on_approved()
        for rec in self:
            handler = {
                'ASR': rec._produce_advance,
                'RES': rec._produce_end_of_service,
            }.get(rec.type_code)
            if handler:
                handler()
            rec._send_advance_email()
        return True

    def _send_request_email(self, template):
        """Send it as the system, and remember that it went.

        As the system because the template prints things the approver is not
        allowed to read - it carries a passport number, which is behind
        hr.group_hr_user, and a template renders the record it is about.
        Rendering as the approver raised an AccessError the first time a
        project manager approved a request.

        Sending as the system is not showing the approver anything: the mail
        goes to accounts, who are the people it has always gone to.
        """
        self.ensure_one()
        # A switch for a period of trials: with the system parameter
        # construction_requests_payroll.emails_paused set to 1, nothing is sent and
        # the request says so, rather than accounts receiving test approvals.
        paused = self.env['ir.config_parameter'].sudo().get_param(
            'construction_requests_payroll.emails_paused')
        if (paused or '').strip().lower() in ('1', 'true', 'yes'):
            self.message_post(body=self.env._(
                "No email was sent: the approval emails are paused."))
            return
        # And one for trying the emails themselves: with
        # construction_requests_payroll.emails_test_recipient set to an address, every
        # approval email goes to that address alone - nobody in To, Cc or the
        # followers receives it - and the request says where it went.
        test_to = (self.env['ir.config_parameter'].sudo().get_param(
            'construction_requests_payroll.emails_test_recipient') or '').strip()
        if test_to:
            template.sudo().send_mail(self.id, force_send=False, email_values={
                'email_to': test_to, 'email_cc': False, 'recipient_ids': [],
                'partner_ids': [],
            })
            self.message_post(body=self.env._(
                "Trial: the approval email was sent to %s only.", test_to))
            return
        template.sudo().send_mail(self.id, force_send=False)
        self.sudo().approval_email_sent = True

    def _reverse_what_it_produced(self):
        """An approved advance is undone while nothing has been deducted for
        it: its unpaid deduction lines, its Salary Adjustment and the advance
        itself go, and the request can be cancelled. Once a salary has paid a
        part of it back, it is stopped on the adjustment instead."""
        self.ensure_one()
        advance = self.advance_id.sudo()
        if not advance and self.type_code != 'ASR':
            return super()._reverse_what_it_produced()
        adjustment = advance.salary_adjustment_id
        if not advance:
            # The advance was already deleted by hand. What may be left of it
            # is its Salary Adjustment, which carries the request's number.
            employee = self._construction_employee()
            adjustment = self.env['hr.salary.attachment'].sudo().search([
                ('employee_ids', 'in', employee.ids), ('description', '=', self.name),
            ]) if employee else adjustment
        domain = [('advance_id', '=', advance.id)] if advance else []
        if adjustment:
            domain = (['|'] if domain else []) + [('salary_adjustment_id', 'in', adjustment.ids)] + domain
        rows = self.env['construction.attachment'].sudo().search(domain) if (advance or adjustment) \
            else self.env['construction.attachment'].sudo().browse()
        if (rows.filtered(lambda r: r.state == 'paid') or advance.installment_ids.filtered('paid')
                or sum(adjustment.mapped('paid_amount'))):
            raise UserError(self.env._(
                "%s has already been deducted on a paid salary, so it cannot be "
                "cancelled. Stop its Salary Adjustment on the employee instead.",
                self.display_name))
        name = advance.display_name if advance else self.name
        rows.unlink()
        # Payroll refuses to delete an adjustment that is still running.
        adjustment.filtered(lambda a: a.state == 'open').write({'state': 'close'})
        adjustment.unlink()
        advance.unlink()
        self.message_post(body=self.env._(
            "Cancelled after approval: advance %s, its Salary Adjustment and its "
            "deduction lines were removed. Nothing had been deducted. If the money "
            "was already handed over, it has to be taken back outside payroll.", name))
        return True
        return True

    def _send_advance_email(self):
        """Tell accounts an advance was approved, once.

        Guarded by approval_email_sent: a request reopened and approved again
        must not send a second instruction to pay the same advance.
        """
        self.ensure_one()
        if self.type_code != 'ASR' or self.approval_email_sent:
            return False
        template = self.env.ref(
            'construction_requests_payroll.mail_template_advance_approved',
            raise_if_not_found=False)
        if not template:
            self.message_post(body=self.env._(
                "No confirmation was sent: the advance template is not on "
                "this database."))
            return False
        return self._send_request_email(template)

    def _construction_employee(self):
        """This request's employee, as the payroll records take it.

        Read as the system, not as the person clicking Approve. hr.employee
        refuses its private fields to anybody without HR rights, and a project
        manager approving somebody's request has none - so approving one
        raised an AccessError about a field the approver was never being shown
        in the first place. Following a link to find a record is
        not the same as showing somebody its contents.
        """
        self.ensure_one()
        return self.employee_id.sudo()

    def _produce_advance(self):
        """The advance, with the repayment the request already scheduled."""
        self.ensure_one()
        if self.advance_id:
            return self.advance_id
        employee = self._construction_employee()
        if not employee:
            _logger.warning(
                "construction_requests_payroll: %s names no payroll employee; no advance "
                "made", self.display_name)
            return self.env['construction.advance'].browse([])

        advance = self.env['construction.advance'].create({
            'employee_id': employee.id,
            'total_amount': self.amount,
            'no_of_installments': len(self.installment_ids) or self.installment_count,
            'date': self.date_request and self.date_request.date(),
            'approval_date': self.approval_date and self.approval_date.date(),
            'request_link': self.name,
        })
        # The schedule the requester agreed to, rather than a fresh even split:
        # a request approved for three months and then rebuilt into four is a
        # different agreement from the one that was signed.
        if self.installment_ids:
            advance.installment_ids = [
                (0, 0, {'name': line.name, 'amount': line.amount,
                        'due_date': line.due_date})
                for line in self.installment_ids
            ]
        else:
            advance.action_generate_installments()
        self.advance_id = advance.id
        if self.repayment_method == 'separately':
            # Paid back outside the payroll. The advance and its schedule are
            # still kept, so what is owed shows on the employee and at the
            # final settlement, but nothing is taken from a salary: no Salary
            # Adjustment, no deduction row. Each installment is ticked paid on
            # the advance as the money comes back.
            self.message_post(body=self.env._(
                "Approved: advance %s created. It is paid back separately: nothing is "
                "deducted from the salary. Tick each installment paid on the advance "
                "as the money comes back.", advance.display_name))
            return advance
        # And what pays it back: a Salary Adjustment on the employee, whose
        # month lands on each payslip until the total is paid. Without one the
        # advance is money that went out and never comes back - so when no
        # Salary Adjustment type is set for advances yet, the deductions are
        # scheduled the old way, one row per installment.
        if advance._construction_open_salary_adjustment():
            advance.action_generate_deductions()
            self.message_post(body=self.env._(
                "Approved: advance %s created, with %s deduction(s) scheduled.",
                advance.display_name, len(advance.installment_ids)))
        else:
            self.message_post(body=self.env._(
                "Approved: advance %s created and deducted through a Salary Adjustment "
                "on the employee.", advance.display_name))
        return advance

    def _produce_end_of_service(self):
        """The final settlement an approved resignation opens."""
        self.ensure_one()
        if self.end_of_service_id:
            return self.end_of_service_id
        employee = self._construction_employee()
        if not employee:
            _logger.warning(
                "construction_requests_payroll: %s names no payroll employee; no "
                "settlement opened", self.display_name)
            return self.env['construction.end.of.service'].browse([])

        settlement = self.env['construction.end.of.service'].create({
            'employee_id': employee.id,
            'date_of_request': self.date_request and self.date_request.date(),
            'last_day_of_duty': self.end_of_service_date or self.last_day_of_duty,
            'hr_review': self.hr_note,
        })
        self.end_of_service_id = settlement.id
        # The employee is leaving, and the roster has to know before the next
        # payroll runs rather than after somebody notices a salary: the
        # departure date is what withholds the end-of-month advance. Only
        # written when HR has not already set one.
        last_day = self.end_of_service_date or self.last_day_of_duty
        if last_day and not employee.departure_date:
            employee.departure_date = last_day
        self.message_post(body=self.env._(
            "Approved: final settlement %s opened.", settlement.display_name))
        return settlement

    # ------------------------------------------------------------------
    def action_open_produced(self):
        """Open whatever this request produced."""
        self.ensure_one()
        if self.advance_id:
            return self._open_one('construction.advance', self.advance_id.id)
        if self.end_of_service_id:
            return self._open_one('construction.end.of.service', self.end_of_service_id.id)
        return False

    def _open_one(self, model, res_id):
        return {
            'type': 'ir.actions.act_window',
            'res_model': model,
            'res_id': res_id,
            'view_mode': 'form',
        }
