"""Run from the repository root with python3 -m unittest discover -s lambda-code."""

import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


def field(kind, value):
    return {"Type": {"Text": kind}, "ValueDetection": {"Text": value}}


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        clients = {name: Mock() for name in ("s3", "textract", "ses")}
        self.s3 = clients["s3"]
        self.textract = clients["textract"]
        self.ses = clients["ses"]
        sdk = Mock()
        sdk.client.side_effect = clients.__getitem__
        self.table = sdk.resource.return_value.Table.return_value
        with patch.dict(sys.modules, {"boto3": sdk}):
            self.module = runpy.run_path(str(Path(__file__).with_name("lambda.py")))
        self.event = {"Records": [{"s3": {
            "bucket": {"name": "receipts"},
            "object": {"key": "May+1%2B2.pdf"},
        }}]}

    def test_extracts_summary_and_skips_items_without_names(self):
        self.textract.analyze_expense.return_value = {"ExpenseDocuments": [{
            "SummaryFields": [
                field("VENDOR_NAME", "Cafe"),
                field("TOTAL", "6.00"),
                field("INVOICE_RECEIPT_DATE", "2025-05-01"),
            ],
            "LineItemGroups": [{"LineItems": [
                {"LineItemExpenseFields": [
                    field("ITEM", "Tea"), field("PRICE", "3.00"), field("QUANTITY", "2")
                ]},
                {"LineItemExpenseFields": [field("PRICE", "6.00")]},
            ]}],
        }]}
        result = self.module["process_receipt_with_textract"]("receipts", "tea.pdf")
        self.assertEqual(result["vendor"], "Cafe")
        self.assertEqual(result["total"], "6.00")
        self.assertEqual(result["date"], "2025-05-01")
        self.assertEqual(result["items"], [{"name": "Tea", "price": "3.00", "quantity": "2"}])

    def test_empty_analysis_uses_defaults(self):
        self.textract.analyze_expense.return_value = {"ExpenseDocuments": []}
        result = self.module["process_receipt_with_textract"]("receipts", "blank.pdf")
        self.assertEqual(result["vendor"], "Unknown")
        self.assertEqual(result["total"], "0.00")
        self.assertEqual(result["items"], [])

    def test_inaccessible_object_stops_processing(self):
        self.s3.head_object.side_effect = RuntimeError("unavailable")
        result = self.module["lambda_handler"](self.event, None)
        self.s3.head_object.assert_called_once_with(Bucket="receipts", Key="May 1+2.pdf")
        self.assertEqual(result["statusCode"], 500)
        self.textract.analyze_expense.assert_not_called()
        self.table.put_item.assert_not_called()
        self.ses.send_email.assert_not_called()
