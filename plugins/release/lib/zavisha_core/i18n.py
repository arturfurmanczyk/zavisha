"""Headings and terms. English comes from the templates; other languages from one dictionary each.

A language without a dictionary (basic support) gets the English headings and terms.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Iterable

import yaml

from .artifact import SECTION_RE
from .results import CheckResult, CheckStatus

EN_TERMS: dict[str, str] = {
    "assumption": "ASSUMPTION",
    "open_question": "OPEN QUESTION",
    "source": "Source",
    "when_data_is_missing": "When data is missing",
    "as_a": "As a",
    "i_want": "I want",
    "so_that": "So that",
    "given": "Given",
    "when": "When",
    "then": "Then",
    "epic": "Epic",
    "no_epic": "No epic",
    "outcome": "Outcome",
    "confirm_title": "Confirmation sheet",
    "confirm_intro": "Please read the points below and correct anything we got wrong.",
    "confirm_noted": "What we noted",
    "confirm_check": "Please confirm",
    "confirm_open": "Still open",
    "confirm_none": "none",
    "publish.priority": "Priority",
    "publish.epic": "Epic",
    "publish.acceptance_criteria": "Acceptance criteria",
    "publish.linked_stories": "Linked stories",
    "publish.verification": "Verification",
    "publish.category": "Category",
    "publish.measure": "Measure",
    "publish.applies_to": "Applies to",
    # generated diagram sections; `{files}`, `{rebuilt}` are filled in by the writers
    "diagram.generated_host": ("Generated from the tables by the check script{files}; do not edit by hand: change the "
                               "tables and run the check again."),
    "diagram.generated_render": "Generated from the tables by `diagram.py render` ({files}); do not edit by hand: {rebuilt}.",
    "diagram.render_placeholder": "Generated from the tables by `diagram.py render`; do not edit by hand.",
    "diagram.rebuilt": ("render rebuilds these files from the tables; positions moved in draw.io are kept, "
                        "other hand changes come back through /diagram:import"),
    "diagram.rebuilt_kept_nothing": ("render rebuilds these files from the tables; nothing changed in draw.io is kept, "
                                     "change the tables instead"),
    "diagram.no_data": "No data yet.",
    "diagram.not_rendered": "_Not rendered yet._",
    "diagram.not_drawn": "Not drawn: the tables do not make a valid diagram yet; see the check results.",
    "diagram.view.business": "Business view",
    "diagram.view.tech": "Technical view",
    # the visible name of a generated draw.io page: `<audience> <note>` in English, `<view title> <note>` otherwise
    "diagram.page.business": "business",
    "diagram.page.tech": "tech",
    "diagram.page.render": ("(generated from the tables: positions you move are kept; bring other edits back with "
                            "/diagram:import)"),
    "diagram.page.sequence": ("(generated from the tables: change the participants and messages tables and render "
                              "again; colours are kept, other hand edits are not)"),
    "diagram.page.export": ("(generated from the tables: positions you move are kept; change the tables for anything "
                            "else)"),
    "diagram.page.host_sequence": ("(generated from the tables: change the participants and flow tables and run the "
                                   "check again; colours are kept, other hand edits are not)"),
    # computed parts of a cost case; `{years}` is filled in
    "estimate.first_release": "First release",
    "estimate.whole_scope": "Whole scope",
    "estimate.do_nothing": "Do nothing",
    "estimate.one_off_cost": "One-off cost",
    "estimate.yearly_cost": "Yearly cost",
    "estimate.total_years": "Total for {years} years",
    "estimate.own_hours": "Hours of own people",
    "estimate.business_hours": "Hours of business people",
    "estimate.yearly_hours": "Yearly hours",
    "estimate.see_problem": "see the problem section",
    "estimate.unlikely": "All low or all high values together are unlikely.",
    "estimate.item_or_cost": "Item or cost",
    "estimate.why_uncertain": "Why it is uncertain",
    "estimate.who_settles": "Who can settle it",
    "estimate.no_data": "no data",
    "estimate.price_range": "the price is a range",
    "estimate.change": "Change",
    "estimate.difference": "Difference",
    "estimate.unit": "Unit",
    "estimate.cause": "Cause",
    "estimate.added": "added",
    "estimate.removed": "removed",
    "estimate.changed": "changed",
    "estimate.total": "total",
    "estimate.unit_hours": "h",
    "estimate.unit_price": "price",
    "estimate.changed_requirement": "changed requirement",
    "estimate.change_scope": "Change of the total from scope",
    "estimate.change_rates": "Change of the total from rates",
    "estimate.change_total": "Change of the total",
    # the Word file of a cost case; `{round}`, `{date}`, `{version}`, `{status}` are filled in
    "estimate.docx.title": "Cost case",
    "estimate.docx.draft": "DRAFT, not approved",
    "estimate.docx.status_line": "Round {round}, date {date}, version {version}, status {status}.",
    "estimate.docx.status_draft": "draft",
    "estimate.docx.status_approved": "approved",
    # the open-questions table of the Word file
    "estimate.docx.column_id": "ID",
    "estimate.docx.column_question": "Question",
    "estimate.docx.column_owner": "Owner",
    "estimate.docx.column_status": "Status",
    "estimate.docx.not_set": "not set",
    "estimate.docx.question_open": "open",
    "estimate.docx.question_closed": "closed",
    "estimate.docx.question_answered": "answered",
    # the Excel workbook of an estimate; sheet titles have at most 31 characters
    "estimate.xlsx.sheet_summary": "Summary",
    "estimate.xlsx.sheet_hours": "Hours",
    "estimate.xlsx.sheet_costs": "Other costs",
    "estimate.xlsx.sheet_rates": "Rates",
    "estimate.xlsx.sheet_changes": "Changes",
    "estimate.xlsx.estimated": "What is estimated",
    "estimate.xlsx.round": "Round",
    "estimate.xlsx.date": "Date",
    "estimate.xlsx.currency": "Currency",
    "estimate.xlsx.amounts": "Amounts",
    "estimate.xlsx.net": "net",
    "estimate.xlsx.gross": "gross",
    "estimate.xlsx.years": "Running years",
    "estimate.xlsx.hours_per_day": "Hours per day",
    "estimate.xlsx.input_note": "Cells in this colour are input values.",
    "estimate.xlsx.proposed_note": "Rows in this colour hold hours that are proposed, not confirmed.",
    "estimate.xlsx.scope": "Scope",
    "estimate.xlsx.first": "First release",
    "estimate.xlsx.later": "Later",
    "estimate.xlsx.all": "Whole scope",
    "estimate.xlsx.measure": "Value",
    "estimate.xlsx.one_off": "One-off cost",
    "estimate.xlsx.yearly": "Yearly cost",
    "estimate.xlsx.total": "Total cost for the running years",
    "estimate.xlsx.own_hours": "Hours of own people",
    "estimate.xlsx.business_hours": "Hours of business people",
    "estimate.xlsx.yearly_hours": "Yearly hours",
    "estimate.xlsx.low": "Low",
    "estimate.xlsx.likely": "Likely",
    "estimate.xlsx.high": "High",
    "estimate.xlsx.note": "Note",
    "estimate.xlsx.id": "ID",
    "estimate.xlsx.name": "Name",
    "estimate.xlsx.kind": "Kind",
    "estimate.xlsx.release": "Release",
    "estimate.xlsx.role": "Role",
    "estimate.xlsx.hours_low": "Hours low",
    "estimate.xlsx.hours_likely": "Hours likely",
    "estimate.xlsx.hours_high": "Hours high",
    "estimate.xlsx.status": "Status",
    "estimate.xlsx.rate": "Rate",
    "estimate.xlsx.cost_low": "Cost low",
    "estimate.xlsx.cost_likely": "Cost likely",
    "estimate.xlsx.cost_high": "Cost high",
    "estimate.xlsx.source": "Source",
    "estimate.xlsx.confirmed": "confirmed",
    "estimate.xlsx.proposed": "proposed, not confirmed",
    "estimate.xlsx.at_least": "at least",
    "estimate.xlsx.without": "without",
    "estimate.xlsx.by_program": "calculated by the program",
    # the summary of past work
    "estimate.xlsx.group": "Group",
    "estimate.xlsx.amount_low": "Amount low",
    "estimate.xlsx.amount_likely": "Amount likely",
    "estimate.xlsx.amount_high": "Amount high",
    "estimate.xlsx.without_rate": "Hours still without a rate",
    "estimate.xlsx.without_price": "Costs still without a price",
    "estimate.xlsx.total_row": "Total",
    "estimate.xlsx.covered": "Covered",
    "estimate.xlsx.covered_everything": "everything",
    "estimate.xlsx.covered_period": "period: {first} to {last}",
    "estimate.xlsx.last_commit": "Last commit covered",
    "estimate.xlsx.code": "Code",
    "estimate.xlsx.with_rate": "Hours with a rate",
    "estimate.xlsx.past_draft": "DRAFT, hours not confirmed",
    # modes and scenarios: the comparison sheet, the rate sheet and the cost case
    "estimate.modes": "Mode of each specialisation",
    "estimate.scenario": "scenario",
    "estimate.xlsx.sheet_comparison": "Comparison",
    "estimate.xlsx.rate_general": "General rate",
    "estimate.xlsx.rate_ai": "Own rate, with AI's help",
    "estimate.xlsx.rate_native": "Own rate, AI-Native",
    "estimate.xlsx.is_main": "main scenario",
    "estimate.xlsx.mode": "Mode",
    "estimate.xlsx.base_code": "Specialisation",
    "estimate.xlsx.total_hours": "Total hours",
    "estimate.xlsx.total_amount": "Total amount",
    "estimate.xlsx.incomplete": "incomplete",
    "estimate.xlsx.in_scenario": "In scenario",
    "estimate.xlsx.sheet_market": "Market rates",
    "estimate.xlsx.market_kind_used": "Kind of rate used for the amounts",
    "estimate.xlsx.market_kind_client-price": "client price",
    "estimate.xlsx.market_kind_staff-leasing": "staff leasing",
    "estimate.xlsx.market_kind_b2b": "B2B",
    "estimate.xlsx.market_kind_employment": "employment contract",
    "estimate.xlsx.market_country": "Country",
    "estimate.xlsx.market_note": ("A rate typed on the sheet of rates replaces the market rate. "
                                  "The totals then hold both: see the rows marked own rate."),
    "estimate.xlsx.market_kind": "Kind of rate",
    "estimate.xlsx.market_lowest": "Lowest",
    "estimate.xlsx.market_typical": "Typical",
    "estimate.xlsx.market_highest": "Highest",
    "estimate.xlsx.market_mean": "Mean",
    "estimate.xlsx.market_publishers": "Publishers",
    "estimate.xlsx.market_oldest": "Oldest date",
    "estimate.xlsx.market_of_base": "uses the rate of {code}",
    "estimate.xlsx.market_priced_hours": "Hours priced",
    "estimate.xlsx.rate_at_lowest": "Rate, lowest",
    "estimate.xlsx.rate_at_typical": "Rate, typical",
    "estimate.xlsx.rate_at_highest": "Rate, highest",
    "estimate.xlsx.amount_at_lowest": "Amount at lowest",
    "estimate.xlsx.amount_at_typical": "Amount at typical",
    "estimate.xlsx.amount_at_highest": "Amount at highest",
    "estimate.xlsx.market_rate_from": "Source of rate",
    "estimate.xlsx.market_own_rate": "own rate",
    "estimate.xlsx.market_market_rate": "market rate",
    "estimate.xlsx.market_unrated": "hours without a rate",
    "estimate.xlsx.market_unpriced": "costs without a price",
    "estimate.xlsx.market_publisher": "Publisher",
    "estimate.xlsx.market_link": "Link",
    "estimate.xlsx.market_published": "Published",
    "estimate.xlsx.market_read": "Read",
    "estimate.xlsx.market_place": "Place on the page",
    "estimate.xlsx.market_not_counted": "not counted",
    # kinds and releases as the sheets show them; English keeps the codes of the estimate
    "estimate.xlsx.code_build": "build",
    "estimate.xlsx.code_integration": "integration",
    "estimate.xlsx.code_data-migration": "data-migration",
    "estimate.xlsx.code_testing": "testing",
    "estimate.xlsx.code_security": "security",
    "estimate.xlsx.code_deployment": "deployment",
    "estimate.xlsx.code_training": "training",
    "estimate.xlsx.code_business-time": "business-time",
    "estimate.xlsx.code_management": "management",
    "estimate.xlsx.code_maintenance": "maintenance",
    "estimate.xlsx.code_one-off": "one-off",
    "estimate.xlsx.code_yearly": "yearly",
    "estimate.xlsx.code_first": "first",
    "estimate.xlsx.code_later": "later",
    # the Word report of a work log; `{period}`, `{date}`, `{work}`, `{kind}`, `{currency}`, `{names}` are filled in
    "work_report.title": "Report of work, period {period}",
    "work_report.draft": "DRAFT, the period is not closed",
    "work_report.total_hours": "Total hours",
    "work_report.earlier_hours": "Of which from an earlier period",
    "work_report.corrections_hours": "Of which corrections",
    "work_report.work_done": "Work done",
    "work_report.number": "No.",
    "work_report.date": "Date",
    "work_report.work": "Work",
    "work_report.specialisation": "Specialisation",
    "work_report.hours": "Hours",
    "work_report.correction_of": "Correction of {date}: {work}",
    "work_report.from_earlier": "from an earlier period",
    "work_report.not_billed": "not billed",
    "work_report.per_specialisation": "Totals per specialisation",
    "work_report.total": "Total",
    "work_report.rate": "Rate",
    "work_report.amount": "Amount",
    "work_report.amounts_are": "Amounts are {kind}, in {currency}.",
    "work_report.net": "net",
    "work_report.gross": "gross",
    "work_report.missing_rate": "There is no rate for: {names}. The total amount does not include these hours.",
    "work_report.pool": "Pool of hours",
    "work_report.agreed": "Agreed",
    "work_report.carried_over": "Carried over",
    "work_report.used": "Used",
    "work_report.above_pool": "Above the pool",
    "work_report.no_data": "no data",
    # the Excel workbook of the same report
    "work_report.sheet_work": "Work",
    "work_report.period_hours": "Of which work of this period",
    "work_report.kind_work": "work",
    "work_report.kind_correction": "correction of {date}",
    "work_report.kind_code": "Kind code",
    "work_report.left": "Left",
    # a request for proposal: codes of a request as the files show them
    "rfp.kind.build": "Building",
    "rfp.kind.integration": "Integration",
    "rfp.kind.data-migration": "Data migration",
    "rfp.kind.testing": "Testing",
    "rfp.kind.security": "Security",
    "rfp.kind.deployment": "Deployment",
    "rfp.kind.training": "Training",
    "rfp.kind.business-time": "Time of business people",
    "rfp.kind.management": "Project management",
    "rfp.kind.maintenance": "Maintenance",
    "rfp.payment.one-off": "one-off",
    "rfp.payment.yearly": "yearly",
    "rfp.release.first": "first release",
    "rfp.release.later": "later",
    "rfp.priority.must": "must",
    "rfp.priority.should": "should",
    "rfp.priority.could": "could",
    "rfp.our_side.our_side": "we do it ourselves",
    "rfp.our_side.not_needed": "not needed",
    "rfp.change.added": "added",
    "rfp.change.removed": "removed",
    "rfp.change.changed": "changed",
    "rfp.amounts.net": "net",
    "rfp.amounts.gross": "gross",
    # a request for proposal: the Word file of a request; `{round}`, `{date}`, `{currency}`, `{amounts}`, `{days}`,
    # `{years}` are filled in
    "rfp.docx.title": "Request for proposal",
    "rfp.docx.draft": "DRAFT, not approved",
    "rfp.docx.status_line": "Round {round}, date {date}.",
    "rfp.docx.section_context": "Basic information",
    "rfp.docx.section_background": "Background",
    "rfp.docx.section_scope": "Scope",
    "rfp.docx.section_parts": "Parts of the order",
    "rfp.docx.section_requirements": "Requirements",
    "rfp.docx.section_our_side": "What we do ourselves or leave out",
    "rfp.docx.section_terms": "Questions about terms",
    "rfp.docx.section_criteria": "How we will judge the offers",
    "rfp.docx.section_changes": "Changes since the previous round",
    "rfp.docx.section_answer": "How to answer",
    "rfp.docx.subject": "Subject",
    "rfp.docx.round": "Round",
    "rfp.docx.currency": "Currency",
    "rfp.docx.amounts": "Prices are",
    "rfp.docx.answer_by": "Answer by",
    "rfp.docx.valid_days": "The offer must hold for (days)",
    "rfp.docx.running_years": "Years of running costs compared",
    "rfp.docx.scope_in": "In",
    "rfp.docx.scope_out": "Out",
    "rfp.docx.column_id": "ID",
    "rfp.docx.column_part": "Part",
    "rfp.docx.column_includes": "What it includes",
    "rfp.docx.column_payment": "Payment",
    "rfp.docx.column_release": "Release",
    "rfp.docx.column_covers": "Requirements covered",
    "rfp.docx.column_requirement": "Requirement",
    "rfp.docx.column_priority": "Priority",
    "rfp.docx.column_measure": "Measure",
    "rfp.docx.column_subject": "Work or requirement",
    "rfp.docx.column_where": "Where it belongs",
    "rfp.docx.column_question": "Question",
    "rfp.docx.column_condition": "Our condition",
    "rfp.docx.column_criterion": "Criterion",
    "rfp.docx.column_change": "Change",
    "rfp.docx.column_item": "What",
    "rfp.docx.condition_open": "open, please propose",
    "rfp.docx.no_data": "no data",
    "rfp.docx.answer_form": (
        "Fill in the attached Excel form. It holds the prices, the answers to the requirements and the "
        "terms, and your assumptions and exclusions. You may add your own document."),
    "rfp.docx.answer_sender": "Send the answer to the person who sent you this request.",
    "rfp.docx.answer_deadline": "Please answer by {date}. The offer must hold for {days} days.",
    "rfp.docx.answer_prices": "Give all prices in {currency}, {amounts}.",
    # a request for proposal: the offer form; `{years}`, `{currency}`, `{amounts}` are filled in
    "rfp.form.sheet_how": "How to fill in",
    "rfp.form.sheet_prices": "Prices",
    "rfp.form.sheet_requirements": "Requirements",
    "rfp.form.sheet_terms": "Terms",
    "rfp.form.sheet_assumptions": "Assumptions and exclusions",
    "rfp.form.title": "Offer form",
    "rfp.form.draft": "DRAFT, not approved. Do not fill in.",
    "rfp.form.rule_yellow": "Write only in the yellow cells.",
    "rfp.form.rule_fixed": "Do not rename or delete sheets, rows or columns, and do not sort them.",
    "rfp.form.rule_empty": "An empty cell means that no answer was given, not zero.",
    "rfp.form.rule_price": "Write a price as a number only, without words, in {currency}, {amounts}.",
    "rfp.form.rule_exclusions": (
        "Everything the price rests on and everything it does not include goes on the last sheet."),
    "rfp.form.rule_save": "Save the file as .xlsx and send it back.",
    "rfp.form.firm_name": "Name of your company",
    "rfp.form.offer_date": "Date of the offer",
    "rfp.form.valid_until": "Offer valid until",
    "rfp.form.currency": "Currency",
    "rfp.form.amounts": "Prices are",
    "rfp.form.code": "Code of the form",
    "rfp.form.price_kind": "Kind of price",
    "rfp.form.price_fixed": "fixed",
    "rfp.form.price_estimate": "estimate",
    "rfp.form.price_time_and_materials": "time and materials",
    "rfp.form.column_id": "ID",
    "rfp.form.column_part": "Part",
    "rfp.form.column_payment": "Payment",
    "rfp.form.column_release": "Release",
    "rfp.form.column_included": "Included",
    "rfp.form.column_included_in": "In which part",
    "rfp.form.column_hours": "Hours (optional)",
    "rfp.form.column_price": "Price",
    "rfp.form.column_remark": "Remark",
    "rfp.form.column_requirement": "Requirement",
    "rfp.form.column_priority": "Priority",
    "rfp.form.column_measure": "Measure",
    "rfp.form.column_answer": "Met?",
    "rfp.form.column_question": "Question",
    "rfp.form.column_condition": "Our condition",
    "rfp.form.column_your_answer": "Your answer",
    "rfp.form.column_kind": "Assumption or exclusion",
    "rfp.form.column_text": "Text",
    "rfp.form.column_about_part": "About which part",
    "rfp.form.extra_costs": "Costs that we did not name",
    "rfp.form.column_cost": "Cost",
    "rfp.form.yes": "yes",
    "rfp.form.no": "no",
    "rfp.form.partly": "partly",
    "rfp.form.in_another_part": "in another part",
    "rfp.form.assumption": "assumption",
    "rfp.form.exclusion": "exclusion",
    "rfp.form.total_one_off_first": "One-off, first release",
    "rfp.form.total_one_off_later": "One-off, later",
    "rfp.form.total_one_off": "One-off, whole scope",
    "rfp.form.total_yearly": "Yearly",
    "rfp.form.total_years": "Total for {years} years",
    "rfp.form.your_total": "Your own total (optional)",
    # a request for proposal: the comparison of offers; `{value}`, `{parts}`, `{count}`, `{years}`, `{round}`,
    # `{version}`, `{by}`, `{day}`, `{part}` are filled in
    "rfp.compare.title": "Comparison of offers",
    "rfp.compare.confidential": "CONFIDENTIAL: prices and names of firms",
    "rfp.compare.draft": "DRAFT: some values are proposed, not confirmed",
    "rfp.compare.sheet_summary": "Summary",
    "rfp.compare.sheet_prices": "Prices",
    "rfp.compare.sheet_requirements": "Requirements",
    "rfp.compare.sheet_terms": "Terms",
    "rfp.compare.sheet_gaps": "Gaps and exclusions",
    "rfp.compare.sheet_points": "Points",
    "rfp.compare.offer": "Offer",
    "rfp.compare.firm": "Firm",
    "rfp.compare.version": "Version {version}",
    "rfp.compare.request_round": "Round of the request",
    "rfp.compare.currency": "Currency",
    "rfp.compare.amounts": "Amounts",
    "rfp.compare.one_off_first": "One-off, first release",
    "rfp.compare.one_off": "One-off, whole scope",
    "rfp.compare.yearly": "Yearly",
    "rfp.compare.total_years": "Total for {years} years",
    "rfp.compare.answers_yes": "Requirements met",
    "rfp.compare.answers_partly": "Requirements met partly",
    "rfp.compare.answers_no": "Requirements not met",
    "rfp.compare.answers_missing": "Requirements without an answer",
    "rfp.compare.answers_unclear": "Requirements with an unclear answer",
    "rfp.compare.gaps_count": "Number of gaps",
    "rfp.compare.valid_until": "Valid until",
    "rfp.compare.weighted": "Weighted points (at most 100)",
    "rfp.compare.incomplete": "incomplete",
    "rfp.compare.at_least": "at least {value}",
    "rfp.compare.at_least_without": "at least {value}, without: {parts}",
    "rfp.compare.with_exclusions": "with exclusions: {count}",
    "rfp.compare.not_fixed": "not a fixed price",
    "rfp.compare.price_kind_missing": "kind of price not given",
    "rfp.compare.price_kind": "Kind of price",
    "rfp.compare.answers_round": "answers round {round}",
    "rfp.compare.no_totals": "no totals, the firm is asked for the new form",
    "rfp.compare.weights_changed": "The weights changed after offers of an earlier round had been read.",
    "rfp.compare.confirmed_by_person": "Values confirmed by a person: {count}",
    "rfp.compare.changed_values": "Changed since the previous version",
    "rfp.compare.from_version": "from version {version}",
    "rfp.compare.confirmed_by": "confirmed: {by}, {day}",
    "rfp.compare.points_by": "given by: {by}, {day}",
    "rfp.compare.proposed": "proposed, not confirmed",
    "rfp.compare.read_from_form": "from the form",
    "rfp.compare.read_from_document": "from a document",
    "rfp.compare.state_price": "price",
    "rfp.compare.state_included": "included in {part}",
    "rfp.compare.state_not-offered": "not offered",
    "rfp.compare.state_missing": "missing",
    "rfp.compare.no_price": "no price",
    "rfp.compare.computed": "computed: {calc}",
    "rfp.compare.state_unclear": "unclear",
    "rfp.compare.answer_yes": "yes",
    "rfp.compare.answer_partly": "partly",
    "rfp.compare.answer_no": "no",
    "rfp.compare.answer_missing": "no answer",
    "rfp.compare.answer_unclear": "unclear",
    "rfp.compare.column_id": "ID",
    "rfp.compare.column_part": "Part",
    "rfp.compare.column_payment": "Payment",
    "rfp.compare.column_release": "Release",
    "rfp.compare.column_price": "Price",
    "rfp.compare.column_hours": "Hours",
    "rfp.compare.column_requirement": "Requirement",
    "rfp.compare.column_priority": "Priority",
    "rfp.compare.column_question": "Question",
    "rfp.compare.column_condition": "Our condition",
    "rfp.compare.column_remark": "Remark",
    "rfp.compare.column_place": "Place in the offer",
    "rfp.compare.column_words": "Words of the offer",
    "rfp.compare.column_what": "What",
    "rfp.compare.column_why": "Why it is a gap",
    "rfp.compare.column_question_written": "Question written",
    "rfp.compare.column_criterion": "Criterion",
    "rfp.compare.column_weight": "Weight",
    "rfp.compare.column_points": "Points (0 to 5)",
    "rfp.compare.column_fact": "What the offer says",
    "rfp.compare.extra_costs": "Costs named by the firms",
    "rfp.compare.assumptions": "Assumptions",
    "rfp.compare.exclusions": "Exclusions",
    "rfp.compare.unread": "Not read",
    "rfp.compare.question_yes": "yes",
    "rfp.compare.question_no": "no",
    "rfp.compare.points_note": "Points typed into the yellow cells are not read back by the program.",
    "rfp.compare.by_program": "calculated by the program",
    # a request for proposal: the own estimate beside the comparison
    "rfp.own.sheet": "Own estimate",
    "rfp.own.confidential": "CONFIDENTIAL: own cost and own hours. Never send to a firm.",
    "rfp.own.heading": "Own cost at own rates, not what a firm should charge",
    "rfp.own.column_hours": "Own hours",
    "rfp.own.column_cost": "Own cost",
    "rfp.own.column_low": "Low",
    "rfp.own.column_likely": "Likely",
    "rfp.own.column_high": "High",
    "rfp.own.column_offer_price": "Price of the offer",
    "rfp.own.difference": "Difference: offer minus own likely cost",
    "rfp.own.unmapped": "Work items in no part, in no sum",
    "rfp.own.hours_only": "There are no rates, so only hours are shown.",
    # a request for proposal: why a value is a gap, one per code of `gaps`
    "rfp.gap.missing": "nothing is said",
    "rfp.gap.unclear": "cannot be read as one value",
    "rfp.gap.differs": "the form and the document differ",
    "rfp.gap.zero": "the price is zero",
    "rfp.gap.partly-no-remark": "met partly, without a remark",
    "rfp.gap.total-differs": "the total of the firm differs from the sum of its prices",
    "rfp.gap.unread": "a part of the offer could not be read",
    "rfp.gap.no-price-kind": "the kind of price is not given",
    "rfp.gap.extra-no-release-or-kind": "an extra cost without release or payment",
    # a request for proposal: questions to one firm, one sentence per code of `gaps`; `{what}` is a part, requirement
    # or term, `{words}` the firm's own words
    "rfp.question.send_form_again": "Please fill in the whole form again with your answers and send it back.",
    "rfp.question.missing": "{what}: we found no information. Please give it.",
    "rfp.question.unclear": "{what}: please give one clear value.",
    "rfp.question.differs": "{what}: your form and your document differ. Which one holds?",
    "rfp.question.zero": "{what}: the price is zero. Is it included at no charge?",
    "rfp.question.partly-no-remark": "{what}: you answered partly. Which part is not met?",
    "rfp.question.total-differs": "Your total differs from the sum of the prices in your offer. Which one holds?",
    "rfp.question.unread": "{what}: we could not read it. Please put its content in the form.",
    "rfp.question.no-price-kind": "Is your price fixed, an estimate, or time and materials?",
    "rfp.question.extra-no-release-or-kind": (
        "{what}: is this cost one-off or yearly, and for the first release or later?"),
    "rfp.question.older_round": "Your offer answers an earlier round of the request. Please use the new form.",
    "rfp.question.your_words": "Your offer says: \"{words}\"",
    # a request for proposal: the Word file of questions to one firm; `{number}` is the version
    "rfp.questions.title": "Questions about your offer",
    "rfp.questions.draft": "DRAFT",
    "rfp.questions.intro": "Thank you for your offer. Please answer the questions below.",
    "rfp.questions.about_version": "Version of your offer: {number}",
    "rfp.questions.column_number": "No.",
    "rfp.questions.column_about": "About",
    "rfp.questions.column_question": "Question",
    "rfp.questions.answer_sender": "Send the answer to the person who sent you these questions.",
    # an offer to a client: files
    "offer.draft_prefix": "DRAFT-",
    # an offer: the Word file and the computed block of the offer file; `{number}`, `{old}`, `{date}`, `{name}`,
    # `{amounts}`, `{currency}` are filled in
    "offer.docx.title": "Offer",
    "offer.docx.draft": "DRAFT, not approved",
    "offer.docx.version": "Version {number}",
    "offer.docx.replaces": "Version {number}, replaces version {old} of {date}",
    "offer.docx.parties": "Parties",
    "offer.docx.seller": "Supplier",
    "offer.docx.client": "Client",
    "offer.docx.party_name": "Name",
    "offer.docx.address": "Address",
    "offer.docx.tax_number": "Tax number",
    "offer.docx.contact": "Contact",
    "offer.docx.offer_date": "Date of the offer",
    "offer.docx.valid_until": "Offer valid until",
    "offer.docx.amounts_line": "All prices are {amounts}, in {currency}.",
    "offer.docx.net": "net",
    "offer.docx.gross": "gross",
    "offer.docx.section_need": "What you need",
    "offer.docx.section_scope": "Scope",
    "offer.docx.section_price": "Price",
    "offer.docx.section_client_part": "What you provide",
    "offer.docx.section_excluded": "What the price does not include",
    "offer.docx.section_assumptions": "Assumptions",
    "offer.docx.section_terms": "Terms",
    "offer.docx.stage": "Stage {number}: {name}",
    "offer.docx.column_stage": "Stage",
    "offer.docx.column_result": "What you get",
    "offer.docx.column_price": "Price",
    "offer.docx.total": "Total",
    "offer.docx.total_yearly": "Total per year",
    "offer.docx.per_year": "per year",
    "offer.docx.one_off": "One-off work",
    "offer.docx.yearly": "Yearly work",
    "offer.docx.included": "included in the price",
    "offer.docx.to_be_filled": "to be filled in",
    "offer.docx.column_specialisation": "Who",
    "offer.docx.column_rate": "Rate per hour",
    "offer.docx.column_hours_from": "Hours from",
    "offer.docx.column_hours_to": "Hours to",
    "offer.docx.column_amount_from": "Amount from",
    "offer.docx.column_amount_to": "Amount to",
    "offer.docx.forecast": "This is a forecast. Hours really worked are billed.",
    "offer.docx.passed_on": "Forecast costs beside the price",
    "offer.docx.column_cost": "Cost",
    "offer.docx.column_forecast_amount": "Likely amount (forecast)",
    "offer.docx.client_buys": "What you buy yourselves",
    "offer.docx.client_hours": "Hours of your own people",
    "offer.docx.column_topic": "Topic",
    "offer.docx.column_text": "Terms",
    "offer.docx.topic_other": "Other",
    "offer.docx.ai": "Part of the work is done with AI tools. A person checks the result and answers for it.",
    # an offer: the texts a new offer proposes
    "offer.stage.first": "First release",
    "offer.stage.later": "Later",
    "offer.stage.yearly": "Yearly maintenance",
    "offer.reason.proposed_client": "proposed: client",
    # an offer: what changed since the previous version; `{item}`, `{number}`, `{topic}` are filled in
    "offer.change.title": "title",
    "offer.change.need": "what you need",
    "offer.change.client_part": "what you provide",
    "offer.change.excluded": "what the price does not include",
    "offer.change.assumptions": "assumptions",
    "offer.change.stage": "stage {number}",
    "offer.change.scope": "scope of stage {number}",
    "offer.change.treatment": "treatment of {item}",
    "offer.change.term": "term: {topic}",
    "offer.change.settings": "settings of the offer",
    "offer.change.price_changed": "the price changed",
    "offer.change.price_unchanged": "the price is unchanged",
    "offer.change.added": "added",
    "offer.change.removed": "removed",
    "offer.change.changed": "changed",
    # an offer: the private workbook; sheet titles have at most 31 characters; `{names}` is filled in
    "offer.xlsx.title": "Price and margin of the offer",
    "offer.xlsx.confidential": "CONFIDENTIAL: never send this file to the client",
    "offer.xlsx.draft": "DRAFT, not approved",
    "offer.xlsx.sheet_price": "Price",
    "offer.xlsx.sheet_margin": "Margin",
    "offer.xlsx.sheet_hours": "Hours",
    "offer.xlsx.sheet_rates": "Rates",
    "offer.xlsx.note_values": "Values typed here do not reach the offer.",
    "offer.xlsx.note_own_amounts": (
        "The offered prices are the amounts you set: a changed reserve changes only the computed price beside "
        "them."),
    "offer.xlsx.note_yellow": "Cells in yellow may be changed to try values.",
    "offer.xlsx.currency": "Currency",
    "offer.xlsx.amounts": "Amounts",
    "offer.xlsx.net": "net",
    "offer.xlsx.gross": "gross",
    "offer.xlsx.reserve": "Reserve, %",
    "offer.xlsx.step": "Rounding step",
    "offer.xlsx.column_stage": "Stage",
    "offer.xlsx.column_kind": "Kind",
    "offer.xlsx.kind_once": "one-off",
    "offer.xlsx.kind_yearly": "yearly",
    "offer.xlsx.column_hours": "Likely hours",
    "offer.xlsx.column_labour_low": "Labour, low",
    "offer.xlsx.column_labour_likely": "Labour, likely",
    "offer.xlsx.column_labour_high": "Labour, high",
    "offer.xlsx.column_included": "Costs in the price",
    "offer.xlsx.column_reserve": "Reserve",
    "offer.xlsx.column_computed": "Computed price",
    "offer.xlsx.column_offered": "Price in the offer",
    "offer.xlsx.column_highest": "Highest case, with costs",
    "offer.xlsx.sum_once": "Total, one-off",
    "offer.xlsx.sum_yearly": "Total, per year",
    "offer.xlsx.remarks": "Remarks",
    "offer.xlsx.column_code": "Code",
    "offer.xlsx.column_name": "Name",
    "offer.xlsx.column_rate": "Rate per hour",
    "offer.xlsx.column_client_rate": "Rate for the client",
    "offer.xlsx.column_own_rate": "Own cost per hour",
    "offer.xlsx.column_hours_low": "Hours, low",
    "offer.xlsx.column_hours_high": "Hours, high",
    "offer.xlsx.column_amount_low": "Amount, low",
    "offer.xlsx.column_amount_high": "Amount, high",
    "offer.xlsx.column_item": "Work item",
    "offer.xlsx.column_specialisation": "Specialisation or role",
    "offer.xlsx.column_low": "Low",
    "offer.xlsx.column_likely": "Likely",
    "offer.xlsx.column_high": "High",
    "offer.xlsx.column_case": "Case",
    "offer.xlsx.column_price": "Price",
    "offer.xlsx.column_cost": "Own cost",
    "offer.xlsx.column_margin": "Margin",
    "offer.xlsx.column_percent": "Margin, % of the price",
    "offer.xlsx.no_data": "no data",
    "offer.xlsx.missing": "Missing: {names}",
    # an offer: remarks on the price, without amounts; `{number}` is the stage
    "offer.remark.below-highest": "The price does not cover the highest estimate.",
    "offer.remark.below-likely": "The price is below the likely case.",
    "offer.remark.below-own-cost": "The price is below own cost.",
    "offer.remark.rough-stage": (
        "Stage {number} has work without requirements yet, so its fixed price rests on rough hours."),
    # an offer: words that the check of the finished file asks about (whole words, any case), separated by commas
    "offer.asked_words": (
        "margin, margins, markup, markups, mark-up, reserve, reserves, contingency, internal, internally"),
}

# template lines replaced whole by `localize_template` (the placeholders of generated sections)
_TEMPLATE_LINES = ("diagram.no_data", "diagram.not_rendered", "diagram.render_placeholder")

_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_TITLE_RE = re.compile(r"^#\s+(.+?)\s*$")
_LIST_RE = re.compile(r"^(\s*(?:[-*]|\d+\.)\s+(?:\[[ xX]\]\s+)?)(\S.*)$")  # a list marker, then the item text
_NOT_PROSE = ("#", "|", "<!--", "```")
_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.DOTALL)


def _template_headings(templates_dir: Path | Iterable[Path]) -> dict[str, str]:
    """Map section id -> English heading (first one found across templates, in directory order)."""
    dirs = [Path(templates_dir)] if isinstance(templates_dir, (str, Path)) else [Path(d) for d in templates_dir]
    found: dict[str, str] = {}
    for path in (p for d in dirs for p in sorted(d.glob("*.md"))):
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            m = SECTION_RE.search(line)
            if not m or m.group(1) in found:
                continue
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    continue
                h = _HEADING_RE.match(nxt)
                if h:
                    found[m.group(1)] = h.group(1)
                break
    return found


def _template_titles(templates_dir: Path | Iterable[Path]) -> list[str]:
    """The `# ` title of every template (the first line starting with `# ` after the frontmatter), in order."""
    dirs = [Path(templates_dir)] if isinstance(templates_dir, (str, Path)) else [Path(d) for d in templates_dir]
    found: list[str] = []
    for path in (p for d in dirs for p in sorted(d.glob("*.md"))):
        text = _FRONTMATTER_RE.sub("", path.read_text(encoding="utf-8"), count=1)
        title = next((m.group(1) for m in map(_TITLE_RE.match, text.splitlines()) if m), None)
        if title and title not in found:
            found.append(title)
    return found


def _load_dictionary(lang: str, i18n_dir: Path) -> dict:
    path = Path(i18n_dir) / f"{lang}.yml"
    if not path.is_file():
        raise KeyError(f"no dictionary for language '{lang}'")
    stat = path.stat()
    return _parsed_dictionary(path.resolve(), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=16)
def _parsed_dictionary(path: Path, mtime_ns: int, size: int) -> dict:
    """The dictionary of one state of the file: an export asks for hundreds of terms. Callers only read it."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _english(lang: str, i18n_dir: Path) -> bool:
    return lang == "en" or not (Path(i18n_dir) / f"{lang}.yml").is_file()


def _table(data: dict, name: str) -> dict:
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def heading(section_id: str, lang: str, i18n_dir: Path, templates_dir: Path | Iterable[Path]) -> str:
    if _english(lang, i18n_dir):
        headings = _template_headings(templates_dir)
        if section_id not in headings:
            raise KeyError(f"section '{section_id}' not found in templates")
        return headings[section_id]
    sections = _table(_load_dictionary(lang, i18n_dir), "sections")
    if section_id not in sections:
        raise KeyError(f"no '{lang}' translation for section '{section_id}'")
    return str(sections[section_id])


def term(term_id: str, lang: str, i18n_dir: Path) -> str:
    if _english(lang, i18n_dir):
        if term_id not in EN_TERMS:
            raise KeyError(f"unknown term '{term_id}'")
        return EN_TERMS[term_id]
    terms = _table(_load_dictionary(lang, i18n_dir), "terms")
    if term_id not in terms:
        raise KeyError(f"no '{lang}' translation for term '{term_id}'")
    return str(terms[term_id])


def localize_template(text: str, lang: str, i18n_dir: Path | None = None) -> str:
    """A template's text in the content language `lang`: the `# ` title (from the dictionary's `titles`), every `## `
    heading right after a `<!-- section: id -->` marker (from `sections`) and the placeholder lines of generated
    sections (from `terms`) and every hint paragraph (from `paragraphs`, keyed by the English paragraph, see
    `template_paragraphs`). Everything else stays: frontmatter, ids, column names, tables, fenced blocks, comments,
    other headings. English and a language without a dictionary give the text unchanged; a title, section or
    paragraph the dictionary lacks stays English."""
    from .paths import DEFAULT_I18N_DIR
    i18n_dir = Path(i18n_dir or DEFAULT_I18N_DIR)
    if _english(lang, i18n_dir):
        return text
    data = _load_dictionary(lang, i18n_dir)
    titles, sections, terms = _table(data, "titles"), _table(data, "sections"), _table(data, "terms")
    lines_map = {EN_TERMS[k]: str(terms[k]) for k in _TEMPLATE_LINES if k in terms}
    host = EN_TERMS["diagram.generated_host"].format(files="")
    if "diagram.generated_host" in terms:
        lines_map[host] = str(terms["diagram.generated_host"]).format(files="")
    front = _FRONTMATTER_RE.match(text)
    head, body = (text[:front.end()], text[front.end():]) if front else ("", text)
    lines = body.splitlines(keepends=True)
    section: str | None = None
    title_done = False
    for i, line in enumerate(lines):
        content = line.rstrip("\r\n")
        ending = line[len(content):]
        marker = SECTION_RE.search(content)
        if marker:
            section = marker.group(1)
            continue
        if not content.strip():
            continue
        heading_m = _HEADING_RE.match(content)
        if section is not None and heading_m and section in sections:
            lines[i] = f"## {sections[section]}{ending}"
        elif not title_done and (t := _TITLE_RE.match(content)) and t.group(1) in titles:
            lines[i] = f"# {titles[t.group(1)]}{ending}"
        elif content in lines_map:
            lines[i] = lines_map[content] + ending
        if _TITLE_RE.match(content):
            title_done = True
        section = None
    return head + "".join(_localize_paragraphs(lines, _table(data, "paragraphs")))


def text(term_id: str, lang: str, i18n_dir: Path | None = None) -> str:
    """`term` with the shipped dictionaries by default and English for a language without one or without the key:
    for the fixed texts writers put into project files, which must never fail on a missing translation."""
    from .paths import DEFAULT_I18N_DIR
    try:
        return term(term_id, lang, Path(i18n_dir or DEFAULT_I18N_DIR))
    except KeyError:
        return EN_TERMS[term_id]


def section_title(section_id: str, lang: str, default: str, i18n_dir: Path | None = None) -> str:
    """The heading of `section_id` in `lang` from its dictionary; `default` for English, a language without a
    dictionary or a section the dictionary lacks."""
    from .paths import DEFAULT_I18N_DIR
    i18n_dir = Path(i18n_dir or DEFAULT_I18N_DIR)
    if _english(lang, i18n_dir):
        return default
    return str(_table(_load_dictionary(lang, i18n_dir), "sections").get(section_id, default))


def languages(i18n_dir: Path | None = None) -> list[str]:
    """"en" and every language with a dictionary: the languages Zavisha may have written a fixed text in."""
    from .paths import DEFAULT_I18N_DIR
    return ["en", *sorted(p.stem for p in Path(i18n_dir or DEFAULT_I18N_DIR).glob("*.yml"))]


def with_translations(paragraphs: Iterable[str], i18n_dir: Path | None = None) -> frozenset[str]:
    """The English template paragraphs and their translation in every dictionary."""
    from .paths import DEFAULT_I18N_DIR
    i18n_dir = Path(i18n_dir or DEFAULT_I18N_DIR)
    english = tuple(paragraphs)
    found = set(english)
    for lang in languages(i18n_dir)[1:]:
        translated = _table(_load_dictionary(lang, i18n_dir), "paragraphs")
        found.update(str(translated[p]) for p in english if p in translated)
    return frozenset(found)


def _paragraph_spans(lines: list[str]) -> list[tuple[int, int, str, str]]:
    """(first line, last line + 1, list marker or "", English text) of every hint paragraph: consecutive prose lines
    (not a heading, table row, HTML comment or fenced block), joined by single spaces; a list item starts a new
    paragraph and its marker is kept apart. `lines` are without their line endings."""
    spans: list[tuple[int, int, str, str]] = []
    fenced = False
    current: list | None = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
        prose = bool(stripped) and not fenced and not stripped.startswith(_NOT_PROSE)
        item = _LIST_RE.match(line) if prose else None
        if not prose or item or current is None:
            if current is not None:
                spans.append((current[0], i, current[1], " ".join(current[2])))
                current = None
            if prose:
                current = [i, item.group(1) if item else "", [item.group(2).strip() if item else stripped]]
            continue
        current[2].append(stripped)
    if current is not None:
        spans.append((current[0], len(lines), current[1], " ".join(current[2])))
    return spans


def template_paragraphs(text: str) -> list[str]:
    """The English hint paragraphs of a template (frontmatter left out), in order: what `paragraphs` translates."""
    front = _FRONTMATTER_RE.match(text)
    body = text[front.end():] if front else text
    return [span[3] for span in _paragraph_spans(body.splitlines())]


def _term_lines() -> set[str]:
    """Template lines that are terms (placeholders of generated sections), never paragraphs to translate."""
    return {EN_TERMS[k] for k in _TEMPLATE_LINES} | {EN_TERMS["diagram.generated_host"].format(files="")}


def _localize_paragraphs(lines: list[str], paragraphs: dict) -> list[str]:
    """`lines` (with their endings) with every hint paragraph the dictionary has replaced by its translation, kept on
    one line with the paragraph's list marker and the line ending of its last line."""
    bare = [line.rstrip("\r\n") for line in lines]
    for start, end, marker, english in reversed(_paragraph_spans(bare)):
        if english in paragraphs:
            ending = lines[end - 1][len(bare[end - 1]):]
            lines[start:end] = [f"{marker}{paragraphs[english]}{ending}"]
    return lines


def lint_i18n(templates_dir: Path | Iterable[Path], i18n_dir: Path) -> list[CheckResult]:
    section_ids = list(_template_headings(templates_dir))
    title_texts = _template_titles(templates_dir)
    dirs = [Path(templates_dir)] if isinstance(templates_dir, (str, Path)) else [Path(d) for d in templates_dir]
    paragraph_texts = list(dict.fromkeys(
        p for d in dirs for path in sorted(d.glob("*.md"))
        for p in template_paragraphs(path.read_text(encoding="utf-8")) if p not in _term_lines()))
    results: list[CheckResult] = []

    def add(check_id: str, ok: bool, ok_msg: str, fail_msg: str, loc: str) -> None:
        results.append(CheckResult(check_id, CheckStatus.PASSED if ok else CheckStatus.FAILED,
                                   ok_msg if ok else fail_msg, loc))

    for dict_path in sorted(Path(i18n_dir).glob("*.yml")):
        lang = dict_path.stem
        loc = str(dict_path)
        data = _load_dictionary(lang, i18n_dir)
        sections, terms, titles = _table(data, "sections"), _table(data, "terms"), _table(data, "titles")
        for sid in section_ids:
            add(f"i18n.{lang}.{sid}", sid in sections, f"section '{sid}' translated",
                f"missing '{lang}' translation for section '{sid}'", loc)
        for title in title_texts:
            add(f"i18n.{lang}.title.{title}", title in titles, f"title '{title}' translated",
                f"missing '{lang}' translation for title '{title}'", loc)
        for title in titles:
            if title not in title_texts:
                add(f"i18n.{lang}.title.{title}.stale", False, "", f"stale title key '{title}': no template uses it",
                    loc)
        paragraphs = _table(data, "paragraphs")
        missing = [p for p in paragraph_texts if p not in paragraphs]
        for p in missing:
            add(f"i18n.{lang}.paragraph", False, "", f"missing '{lang}' translation for paragraph: {p}", loc)
        if not missing:
            add(f"i18n.{lang}.paragraph", True, f"{len(paragraph_texts)} paragraphs translated", "", loc)
        for p in paragraphs:
            if p not in paragraph_texts:
                add(f"i18n.{lang}.paragraph.stale", False, "", f"stale paragraph key: no template has it: {p}", loc)
        for tid in EN_TERMS:
            add(f"i18n.{lang}.term.{tid}", tid in terms, f"term '{tid}' translated",
                f"missing '{lang}' translation for term '{tid}'", loc)
        for sid in sections:
            if sid not in section_ids:
                add(f"i18n.{lang}.{sid}.stale", False, "", f"stale section key '{sid}': no template uses it", loc)
        for tid in terms:
            if tid not in EN_TERMS:
                add(f"i18n.{lang}.term.{tid}.stale", False, "", f"stale term key '{tid}': not a known term", loc)
    return results
