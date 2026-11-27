"""CSV import validation tests."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from core.models import BankAccount, Customer, ImportBatch, Profile, Transaction
from core.services.import_service import import_csv


def csv_upload(name: str, content: str) -> SimpleUploadedFile:
    return SimpleUploadedFile(name, content.encode("utf-8"), content_type="text/csv")


CUSTOMER_HEADER = (
    "customer_id,customer_name,age,email,customer_since,kyc_status,"
    "kyc_last_verified,customer_risk_score\n"
)
ACCOUNT_HEADER = "account_id,customer_id,account_type,account_status,account_risk_score,currency\n"
TRANSACTION_HEADER = (
    "transaction_id,account_id,customer_id,transaction_timestamp,transaction_type,"
    "transaction_direction,amount,sender_account,receiver_account,device_id,channel,"
    "transaction_status\n"
)


class CustomerImportTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("importer", password="x")
        Profile.objects.create(user=self.user, role=Profile.Role.ADMIN)

    def test_valid_customers_are_imported(self):
        content = CUSTOMER_HEADER + (
            "C901,Asha Verma,34,asha@example.com,2021-04-18,VERIFIED,2025-11-02,24\n"
            "C902,Ravi Nair,41,ravi@example.com,2019-01-05,PENDING,,65\n"
        )
        result = import_csv("customer", csv_upload("customers.csv", content), user=self.user)
        self.assertEqual(result["total_rows"], 2)
        self.assertEqual(result["imported_rows"], 2)
        self.assertEqual(result["rejected_rows"], 0)
        self.assertEqual(Customer.objects.count(), 2)
        self.assertTrue(ImportBatch.objects.filter(kind="CUSTOMER").exists())
        self.assertEqual(Customer.objects.get(pk="C902").kyc_status, "PENDING")

    def test_invalid_rows_are_rejected_with_row_errors(self):
        content = CUSTOMER_HEADER + (
            "C901,Valid Person,34,valid@example.com,2021-04-18,VERIFIED,2025-11-02,24\n"
            "C902,Bad KYC,41,bad@example.com,2019-01-05,UNKNOWN,,30\n"
            "C903,Bad Risk,41,badrisk@example.com,2019-01-05,VERIFIED,,150\n"
            "C904,Bad Date,41,baddate@example.com,05-01-2019,VERIFIED,,30\n"
        )
        result = import_csv("customer", csv_upload("customers.csv", content), user=self.user)
        self.assertEqual(result["imported_rows"], 1)
        self.assertEqual(result["rejected_rows"], 3)
        self.assertGreaterEqual(len(result["errors"]), 3)
        self.assertTrue(all("row" in error for error in result["errors"]))

    def test_missing_required_columns_is_fatal(self):
        content = "customer_id,customer_name\nC901,No KYC\n"
        result = import_csv("customer", csv_upload("bad.csv", content), user=self.user)
        self.assertTrue(result["fatal_error"])
        self.assertIn("kyc_status", result["fatal_error"])
        self.assertEqual(Customer.objects.count(), 0)
        self.assertTrue(ImportBatch.objects.filter(status=ImportBatch.Status.FAILED).exists())

    def test_non_csv_file_is_rejected(self):
        result = import_csv("customer", csv_upload("data.txt", "hello"), user=self.user)
        self.assertTrue(result["fatal_error"])
        self.assertIn(".csv", result["fatal_error"])

    def test_reimport_is_idempotent(self):
        content = CUSTOMER_HEADER + "C901,Asha Verma,34,a@example.com,2021-04-18,VERIFIED,,24\n"
        first = import_csv("customer", csv_upload("customers.csv", content), user=self.user)
        second = import_csv("customer", csv_upload("customers.csv", content), user=self.user)
        self.assertEqual(first["imported_rows"], 1)
        self.assertEqual(second["imported_rows"], 0)
        self.assertEqual(second["duplicate_rows"], 1)
        self.assertEqual(Customer.objects.count(), 1)


class AccountAndTransactionImportTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("importer", password="x")
        Profile.objects.create(user=self.user, role=Profile.Role.ADMIN)
        Customer.objects.create(customer_id="C001", customer_name="Owner", kyc_status="VERIFIED")
        BankAccount.objects.create(
            account_id="A1001", customer_id="C001", account_type="SAVINGS",
            account_status="ACTIVE", account_risk_score=20,
        )

    def test_account_with_unknown_customer_is_rejected(self):
        content = ACCOUNT_HEADER + "A2001,C999,SAVINGS,ACTIVE,20,INR\n"
        result = import_csv("account", csv_upload("accounts.csv", content), user=self.user)
        self.assertEqual(result["imported_rows"], 0)
        self.assertGreaterEqual(result["rejected_rows"], 1)
        self.assertIn("Unknown customer_id", result["errors"][0]["message"])

    def test_valid_transaction_is_imported(self):
        content = TRANSACTION_HEADER + (
            "TXN1,A1001,C001,2026-09-05T10:15:00+05:30,UPI,DEBIT,1250.00,"
            "A1001,A1002,DEV-900001,MOBILE,SUCCESS\n"
        )
        result = import_csv("transaction", csv_upload("txns.csv", content), user=self.user)
        self.assertEqual(result["imported_rows"], 1)
        txn = Transaction.objects.get(pk="TXN1")
        self.assertEqual(str(txn.amount), "1250.00")
        self.assertIsNotNone(txn.transaction_timestamp.tzinfo)

    def test_transaction_relationship_and_timestamp_validation(self):
        content = TRANSACTION_HEADER + (
            "TXN1,A1001,C002,2026-09-05T10:15:00+05:30,UPI,DEBIT,100,A1001,A1002,DEV1,MOBILE,SUCCESS\n"
            "TXN2,A1001,C001,2026-09-05 10:15:00,UPI,DEBIT,100,A1001,A1002,DEV1,MOBILE,SUCCESS\n"
            "TXN3,A1001,C001,2026-09-05T10:15:00+05:30,UPI,DEBIT,-50,A1001,A1002,DEV1,MOBILE,SUCCESS\n"
        )
        result = import_csv("transaction", csv_upload("txns.csv", content), user=self.user)
        self.assertEqual(result["imported_rows"], 0)
        self.assertEqual(result["rejected_rows"], 3)
        messages = " ".join(error["message"] for error in result["errors"])
        self.assertIn("does not own account", messages)
        self.assertIn("timezone offset", messages)
        self.assertIn("greater than zero", messages)

    def test_duplicate_transaction_in_file_is_rejected(self):
        row = (
            "TXN1,A1001,C001,2026-09-05T10:15:00+05:30,UPI,DEBIT,100,"
            "A1001,A1002,DEV1,MOBILE,SUCCESS\n"
        )
        result = import_csv("transaction", csv_upload("txns.csv", TRANSACTION_HEADER + row + row), user=self.user)
        self.assertEqual(result["imported_rows"], 1)
        self.assertEqual(result["rejected_rows"], 1)
        self.assertIn("Duplicate transaction_id", result["errors"][0]["message"])
