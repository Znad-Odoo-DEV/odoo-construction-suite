# -*- coding: utf-8 -*-
import base64
import io
from datetime import date, timedelta

from PIL import Image

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

# Base64 strings, as the browser sends a file (Odoo 20 refuses bytes).
PDF = base64.b64encode(
    b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n").decode()
NOT_PDF = base64.b64encode(b"just a photo of the paper, not a PDF").decode()
REPORT = 'construction_requests_payroll.report_advance_request_form'


def _photo():
    buffer = io.BytesIO()
    Image.new('RGB', (60, 80), (180, 140, 100)).save(buffer, 'PNG')
    return base64.b64encode(buffer.getvalue()).decode()


@tagged('post_install', '-at_install', 'construction_advance_form')
class TestAdvanceRequestForm(TransactionCase):
    """A draft advance request is submitted with the form its employee signed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.asr_type = cls.env.ref('construction_requests.request_type_asr')
        cls.employee = cls.env['hr.employee'].create({
            'name': "Advance Form Employee",
            'job_title': "Steel Fixer",
            'passport_id': "P7654321",
        })

    def _request(self, env=None, **vals):
        env = env or self.env
        return env['construction.request'].create(dict({
            'request_type_id': self.asr_type.id,
            'description': "Advance for family expenses",
            'employee_id': self.employee.id,
            'amount': 3000.0,
            'installment_count': 3,
            'advance_reason': "Family expenses",
            'supporting_notes': "Paid back over three months",
        }, **vals))

    def _window(self, request):
        action = request.action_submit()
        self.assertEqual(action['res_model'], 'construction.advance.form.wizard')
        return self.env['construction.advance.form.wizard'].with_context(
            action['context']).create({})

    # ---------------------------------------------------------------- Submit
    def test_submit_without_signed_form_opens_the_window(self):
        request = self._request()
        action = request.action_submit()
        self.assertEqual(action['res_model'], 'construction.advance.form.wizard')
        self.assertEqual(action['target'], 'new')
        self.assertEqual(action['context']['default_request_id'], request.id)
        self.assertEqual(request.state, 'draft', "nothing is submitted yet")
        self.assertFalse(request.name)

    def test_download_then_attach_submits(self):
        request = self._request()
        wizard = self._window(request)
        self.assertEqual(wizard.request_id, request)
        self.assertFalse(wizard.form_downloaded, "upload comes after the download")

        report_action = wizard.action_download_form()
        self.assertEqual(report_action['type'], 'ir.actions.report')
        self.assertEqual(report_action['report_name'], REPORT)
        self.assertEqual(report_action['context']['active_ids'], request.ids)
        self.assertTrue(wizard.form_downloaded)

        wizard.write({'signed_form': PDF, 'signed_form_filename': "signed.pdf"})
        result = wizard.action_attach_and_submit()
        self.assertEqual(result['type'], 'ir.actions.act_window_close')
        self.assertNotEqual(request.state, 'draft')
        self.assertTrue(request.name)
        self.assertEqual(request.signed_advance_form_filename, "signed.pdf")
        self.assertTrue(request.with_context(bin_size=False).signed_advance_form)
        posted = request.message_ids.attachment_ids.filtered(
            lambda a: a.name == "signed.pdf")
        self.assertTrue(posted, "the signed copy is in the chatter")

    def test_attach_without_file_is_refused(self):
        request = self._request()
        wizard = self._window(request)
        wizard.action_download_form()
        with self.assertRaises(UserError):
            wizard.action_attach_and_submit()
        self.assertEqual(request.state, 'draft')

    def test_signed_form_must_be_a_pdf(self):
        request = self._request()
        wizard = self._window(request)
        wizard.action_download_form()
        wizard.signed_form = NOT_PDF
        with self.assertRaises(ValidationError):
            wizard.action_attach_and_submit()
        with self.assertRaises(ValidationError):
            request.signed_advance_form = NOT_PDF

    def test_signed_request_submits_directly(self):
        request = self._request(signed_advance_form=PDF)
        self.assertIs(request.action_submit(), True)
        self.assertNotEqual(request.state, 'draft')

    def test_several_unsigned_are_refused_by_name(self):
        first, second = self._request(), self._request()
        with self.assertRaises(UserError):
            (first | second).action_submit()
        self.assertEqual(first.state, 'draft')
        self.assertEqual(second.state, 'draft')

    def test_other_requests_are_not_asked_for_it(self):
        notice = self.env['construction.request'].create({
            'request_type_id': self.env.ref('construction_requests.request_type_res').id,
            'description': "Notice of resigning",
            'employee_id': self.employee.id,
            'leaving_reason': 'resign',
            'end_of_service_date': date.today() + timedelta(days=60),
        })
        self.assertIs(notice.action_submit(), True)
        self.assertNotEqual(notice.state, 'draft')

    def test_copy_must_be_signed_again(self):
        request = self._request(signed_advance_form=PDF)
        self.assertFalse(request.copy().signed_advance_form)

    # ---------------------------------------------------------- the form
    def test_form_prints_the_fields_in_order(self):
        request = self._request()
        html = self.env['ir.actions.report']._render_qweb_html(
            REPORT, request.ids)[0].decode()
        self.assertIn(request.company_id.name, html)
        self.assertIn("Advance Salary Request Form", html)
        self.assertIn("Family expenses", html)
        self.assertIn("Steel Fixer", html)
        labels = [
            "Requested For", "Amount", "Installments", "Repaid By",
            "Reason for the Advance", "Repayment Schedule", "Designation",
            "Company", "Project", "Date of Joining", "Nationality",
            "Passport #", "Supporting Notes", "Employee Name:",
            "Employee Signature:",
        ]
        positions = [html.find(label, html.find("The Advance")) for label in labels]
        self.assertNotIn(-1, positions, dict(zip(labels, positions)))
        self.assertEqual(positions, sorted(positions), "printed in this order")
        # the employee's name is filled in under the form, before the signature
        self.assertIn("Advance Form Employee", html[positions[-2]:])

    def test_form_has_its_own_narrow_a4(self):
        # the default A4 keeps 84 mm for a header and footer this page does not
        # have, which pushed the signature onto a second sheet
        report = self.env.ref('construction_requests_payroll.action_report_advance_request_form')
        paper = report.paperformat_id
        self.assertEqual(paper, self.env.ref(
            'construction_requests_payroll.paperformat_advance_request_form'))
        self.assertEqual(paper.format, 'A4')
        self.assertLessEqual(paper.margin_top + paper.margin_bottom, 20)

    def test_photo_on_the_request_and_the_form(self):
        requester = new_test_user(
            self.env, login='adv_form_photo',
            groups='base.group_user,construction_requests.group_request_user')
        self.employee.image_1920 = _photo()
        request = self._request(env=self.env(user=requester))
        # the requester is not HR and still sees who the request is for
        photo = request.with_context(bin_size=False).employee_image
        self.assertTrue(photo)
        html = self.env['ir.actions.report'].with_user(requester)._render_qweb_html(
            REPORT, request.ids)[0].decode()
        self.assertIn(photo.to_base64()[:80], html)

    def test_no_photo_no_letters_avatar_on_paper(self):
        employee = self.env['hr.employee'].create({'name': "No Photo Employee"})
        request = self._request(employee_id=employee.id)
        self.assertFalse(request._advance_form_photo())
        html = self.env['ir.actions.report']._render_qweb_html(
            REPORT, request.ids)[0].decode()
        self.assertNotIn('alt="Employee Photo"', html)

    def test_passport_only_for_hr(self):
        requester = new_test_user(
            self.env, login='adv_form_requester',
            groups='base.group_user,construction_requests.group_request_user')
        officer = new_test_user(
            self.env, login='adv_form_hr',
            groups='base.group_user,construction_requests.group_request_hr_review,hr.group_hr_user')
        request = self._request(env=self.env(user=requester))
        Report = self.env['ir.actions.report']
        html = Report.with_user(requester)._render_qweb_html(
            REPORT, request.ids)[0].decode()
        self.assertNotIn("P7654321", html)
        self.assertIn("Passport #", html)
        html = Report.with_user(officer)._render_qweb_html(
            REPORT, request.ids)[0].decode()
        self.assertIn("P7654321", html)
