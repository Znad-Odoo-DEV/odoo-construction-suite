# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import TransactionCase, tagged

from .test_certified import approve_certificate

REPORT = 'construction_requests_subcontract.report_certificate'


@tagged('post_install', '-at_install', 'construction_subcontract_certificate_print')
class TestCertificatePrint(TransactionCase):
    """The printed certificate: previous, this certificate and to date."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': "Print Project"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Print Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def _contract(self, contract_type='unit_price', **values):
        contract = self.env['construction.subcontract'].create({
            'description': "Print %s" % contract_type,
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': contract_type,
            'item_ids': [
                Command.create({
                    'outside_boq': True, 'name': "Item A", 'sequence': 10,
                    'quantity': 10.0, 'unit_price': 100.0,
                    'sector_ids': [Command.create({
                        'name': "Block A", 'quantity': 10.0,
                        'unit_price': 100.0})]}),
                Command.create({
                    'outside_boq': True, 'name': "Item B", 'sequence': 20,
                    'quantity': 5.0, 'unit_price': 200.0,
                    'sector_ids': [Command.create({
                        'name': "Block B", 'quantity': 5.0,
                        'unit_price': 200.0})]}),
            ],
            **values,
        })
        contract.action_approve()
        return contract

    def _certificate(self, contract, date, claims, state='approved'):
        """claims: [(item index, quantity, rate)]."""
        lines = []
        for index, quantity, rate in claims:
            item = contract.item_ids[index]
            lines.append(Command.create({
                'item_id': item.id, 'unit_price': rate,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': quantity})],
            }))
        request = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_date': date,
            'certificate_line_ids': lines,
        })
        if state == 'draft':
            return request
        request.action_submit()
        if state == 'cancelled':
            request.action_cancel()
            return request
        return approve_certificate(request)

    def _rows(self, request):
        figures = request._construction_print_figures()
        return {r['item'].name: r for r in figures['rows']}, figures

    def _totals(self, figures):
        return {t['label']: t for t in figures['totals']}

    def _html(self, request):
        html, _kind = self.env['ir.actions.report']._render_qweb_html(
            REPORT, request.ids)
        return html.decode() if isinstance(html, bytes) else html

    def test_three_certificates_previous_this_to_date(self):
        contract = self._contract()
        first = self._certificate(
            contract, '2026-01-10', [(0, 4.0, 100.0), (1, 2.0, 200.0)])
        second = self._certificate(contract, '2026-02-10', [(0, 3.0, 100.0)])
        third = self._certificate(contract, '2026-03-10', [(0, 1.0, 100.0)])
        rows, figures = self._rows(second)
        self.assertEqual(list(rows), ["Item A", "Item B"])
        a, b = rows["Item A"], rows["Item B"]
        # the first is previous, the third is not counted
        self.assertAlmostEqual(a['prev_qty'], 4.0, 4)
        self.assertAlmostEqual(a['this_qty'], 3.0, 4)
        self.assertAlmostEqual(a['to_qty'], 7.0, 4)
        self.assertAlmostEqual(a['prev_amount'], 400.0, 2)
        self.assertAlmostEqual(a['this_amount'], 300.0, 2)
        self.assertAlmostEqual(a['to_amount'], 700.0, 2)
        self.assertEqual(a['contract_qty'], 10.0)
        # claimed only in the first: listed, this is 0
        self.assertAlmostEqual(b['prev_qty'], 2.0, 4)
        self.assertEqual(b['this_qty'], 0.0)
        self.assertAlmostEqual(b['to_qty'], 2.0, 4)
        self.assertAlmostEqual(b['prev_amount'], 400.0, 2)
        self.assertEqual(b['this_amount'], 0.0)
        self.assertEqual(b['contract_qty'], 5.0)
        totals = self._totals(figures)
        gross = totals["Work Done"]
        self.assertAlmostEqual(gross['previous'], first.certificate_gross, 2)
        self.assertAlmostEqual(gross['this'], second.certificate_gross, 2)
        self.assertAlmostEqual(
            gross['to_date'], gross['previous'] + gross['this'], 2)
        net = totals["NET PAYABLE"]
        self.assertAlmostEqual(net['previous'], first.certificate_net, 2)
        self.assertAlmostEqual(net['this'], second.certificate_net, 2)
        self.assertAlmostEqual(net['to_date'], first.certificate_net
                               + second.certificate_net, 2)
        # the first reprints as it stood: nothing before it
        rows, figures = self._rows(first)
        self.assertEqual(rows["Item A"]['prev_qty'], 0.0)
        self.assertAlmostEqual(rows["Item A"]['to_qty'], 4.0, 4)
        # the third sees both
        rows, figures = self._rows(third)
        self.assertAlmostEqual(rows["Item A"]['prev_qty'], 7.0, 4)
        self.assertAlmostEqual(rows["Item A"]['to_qty'], 8.0, 4)
        self.assertAlmostEqual(
            self._totals(figures)["Work Done"]['previous'],
            first.certificate_gross + second.certificate_gross, 2)

    def test_same_date_goes_by_id(self):
        contract = self._contract()
        first = self._certificate(contract, '2026-01-10', [(0, 4.0, 100.0)])
        second = self._certificate(contract, '2026-01-10', [(0, 3.0, 100.0)])
        rows, _figures = self._rows(second)
        self.assertAlmostEqual(rows["Item A"]['prev_qty'], 4.0, 4)
        rows, _figures = self._rows(first)
        self.assertEqual(rows["Item A"]['prev_qty'], 0.0)

    def test_draft_and_cancelled_are_never_previous(self):
        contract = self._contract()
        self._certificate(
            contract, '2026-01-05', [(0, 2.0, 100.0)], state='draft')
        self._certificate(
            contract, '2026-01-06', [(0, 5.0, 100.0)], state='cancelled')
        second = self._certificate(contract, '2026-02-10', [(0, 3.0, 100.0)])
        rows, figures = self._rows(second)
        self.assertEqual(rows["Item A"]['prev_qty'], 0.0)
        self.assertEqual(rows["Item A"]['prev_amount'], 0.0)
        self.assertEqual(self._totals(figures)["Work Done"]['previous'], 0.0)

    def test_previous_amount_is_the_line_own_amount(self):
        contract = self._contract()
        self._certificate(contract, '2026-01-10', [(0, 4.0, 120.0)])
        second = self._certificate(contract, '2026-02-10', [(0, 3.0, 100.0)])
        rows, _figures = self._rows(second)
        row = rows["Item A"]
        self.assertAlmostEqual(row['prev_amount'], 480.0, 2)
        self.assertAlmostEqual(row['this_amount'], 300.0, 2)
        self.assertAlmostEqual(row['to_amount'], 780.0, 2)

    def test_billed_percent_is_the_certified_quantity(self):
        contract = self._contract()
        first = self._certificate(
            contract, '2026-01-10', [(0, 4.0, 100.0)], state='draft')
        # set while it is a draft: an approved line is locked
        first.certificate_line_ids.billed_percent = 50.0
        first.action_submit()
        approve_certificate(first)
        second = self._certificate(contract, '2026-02-10', [(0, 3.0, 100.0)])
        rows, figures = self._rows(second)
        row = rows["Item A"]
        self.assertAlmostEqual(row['prev_qty'], 2.0, 4)
        self.assertAlmostEqual(row['prev_amount'], 200.0, 2)
        self.assertAlmostEqual(row['to_qty'], 5.0, 4)
        self.assertFalse(figures['show_percent'])

    def test_quantities_are_in_the_priced_unit(self):
        """Sectors counted in pieces: the columns stay in the item's unit,
        the unit of the contract quantity and of the rate."""
        contract = self._contract()
        request = self._certificate(
            contract, '2026-01-10', [(0, 8.0, 100.0)], state='draft')
        request.certificate_line_ids.pieces_per_unit = 4.0
        row = request._construction_print_figures()['rows'][0]
        self.assertAlmostEqual(row['this_qty'], 2.0, 4)
        self.assertAlmostEqual(row['this_amount'], 200.0, 2)
        self.assertEqual(row['contract_qty'], 10.0)

    def test_percent_column_only_when_a_line_is_not_whole(self):
        contract = self._contract()
        request = self._certificate(
            contract, '2026-01-10', [(0, 4.0, 100.0)], state='draft')
        self.assertFalse(request._construction_print_figures()['show_percent'])
        request.certificate_line_ids.billed_percent = 40.0
        figures = request._construction_print_figures()
        self.assertTrue(figures['show_percent'])
        self.assertAlmostEqual(figures['rows'][0]['this_qty'], 1.6, 4)
        self.assertEqual(figures['rows'][0]['percent'], 40.0)
        self.assertIn('<th rowspan="2" style="text-align: right;">%</th>',
                      self._html(request))

    def test_balance_of_contract(self):
        contract = self._contract()
        self._certificate(
            contract, '2026-01-10', [(0, 4.0, 100.0), (1, 2.0, 200.0)])
        second = self._certificate(contract, '2026-02-10', [(0, 3.0, 100.0)])
        figures = second._construction_print_figures()
        self.assertAlmostEqual(figures['contract_amount'], 2000.0, 2)
        self.assertAlmostEqual(figures['balance'], 2000.0 - 1100.0, 2)
        html = self._html(second)
        self.assertIn("Balance of Contract", html)
        self.assertIn("Contract Amount", html)
        self.assertIn("To Date", html)

    def test_balance_leaves_the_advance_out(self):
        """The advance drawn is money handed over, not work: the balance of
        the contract is what is left of the work."""
        contract = self._contract()
        request = self._certificate(
            contract, '2026-01-10', [(0, 3.0, 100.0), (1, 1.0, 500.0)],
            state='draft')
        request.certificate_line_ids[1].is_advance_payment = True
        self.assertAlmostEqual(request.certificate_gross, 800.0, 2)
        figures = request._construction_print_figures()
        self.assertAlmostEqual(figures['balance'], 2000.0 - 300.0, 2)

    def test_balance_on_a_progress_contract_is_not_grossed_up(self):
        """Paid on progress: the payable is grossed up for the tax invoice,
        the balance of the contract is the work at its rates."""
        contract = self._contract(on_progressive=True, progressive_percent=0.8)
        request = self._certificate(
            contract, '2026-01-10', [(0, 3.0, 100.0)], state='draft')
        self.assertAlmostEqual(request.certificate_payable, 375.0, 2)
        figures = request._construction_print_figures()
        self.assertAlmostEqual(figures['balance'], 2000.0 - 300.0, 2)

    def test_rate_only_has_no_balance(self):
        contract = self._contract('rate_only')
        request = self._certificate(contract, '2026-01-10', [(0, 4.0, 100.0)])
        figures = request._construction_print_figures()
        self.assertIsNone(figures['balance'])
        self.assertIsNone(figures['contract_amount'])
        self.assertIsNone(figures['rows'][0]['contract_qty'])
        html = self._html(request)
        self.assertNotIn("Balance of Contract", html)
        self.assertIn("NET PAYABLE", html)

    def test_advance_and_release_lines_are_amounts_only(self):
        contract = self._contract()
        request = self._certificate(
            contract, '2026-01-10', [(0, 1.0, 500.0)], state='draft')
        request.certificate_line_ids.is_advance_payment = True
        figures = request._construction_print_figures()
        row = figures['rows'][0]
        self.assertEqual(row['kind'], 'advance')
        self.assertFalse(row['show_qty'])
        self.assertIsNone(row['contract_qty'])
        self.assertAlmostEqual(row['this_amount'], 500.0, 2)
        self.assertTrue(self._html(request))

    def test_the_logo_is_on_the_page_not_in_a_header(self):
        """The landscape sheet has narrow margins: a layout header would print
        the logo over the first table, so the page carries the logo itself."""
        # a base64 string, as the browser sends it (Odoo 20 refuses bytes)
        logo = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1Pe"
                "AAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC")
        self.env.company.logo = logo
        contract = self._contract()
        request = self._certificate(
            contract, '2026-01-10', [(0, 4.0, 100.0)], state='draft')
        html = self._html(request)
        page = html[html.index('class="page"'):]
        self.assertIn('alt="Logo"', page)
        self.assertIn("SITE PAYMENT CERTIFICATE", page)
        self.assertNotIn('class="header', html)

    def test_the_report_is_landscape(self):
        report = self.env.ref('construction_requests_subcontract.action_report_certificate')
        paperformat = report.get_paperformat()
        self.assertEqual(paperformat.format, 'A4')
        self.assertEqual(paperformat.orientation, 'Landscape')
