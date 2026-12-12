# The rule-only cases of NVIDIA/auto-ontology auto_ontology/pii_detection/tests/test_detector.py
# (Apache-2.0, see docs/project/third-party-licenses.md), checked through pii_mark.
import pytest

from enigram.domain.pii import pii_mark


@pytest.mark.parametrize(
    ("column", "table", "category"),
    [
        ("customer_email_address", "customers", "email_address"),
        ("email", "events", "email_address"),
        ("email_address", "events", "email_address"),
        ("ssn", "events", "government_id"),
        ("mobile", "events", "phone_number"),
        ("phone", "events", "phone_number"),
        ("password", "events", "credential"),
        ("user_email", "events", "email_address"),
        ("work_email", "events", "email_address"),
        ("home_phone", "events", "phone_number"),
        ("customer_ssn", "events", "government_id"),
        ("emailaddress", "people", "email_address"),
        ("fullname", "people", "person_name"),
        ("postaladdressline1", "customers", "postal_address"),
        ("customer_id", "customers", "identifier"),
        ("id", "customers", "identifier"),
        ("full_name", "employees", "person_name"),
        ("address", "employees", "postal_address"),
        ("salary", "employees", "financial"),
        ("name", "customers", "person_name"),
        # A table named with its database is judged by its own name.
        ("name", "crm.customers", "person_name"),
    ],
)
def test_pii_names_are_marked(column, table, category):
    assert pii_mark(table, column) == f"pii:{category}"


@pytest.mark.parametrize(
    ("column", "table"),
    [
        # Whole-name rules: flags, derived fields and lookalikes are not PII.
        ("email_domain", "customers"),
        ("email_sent_at", "customers"),
        ("password_reset_token", "customers"),
        ("no_email", "customers"),
        ("email_address_hash", "customers"),
        ("first_name_hash", "customers"),
        ("wallet_address", "customers"),
        ("customer_id_hash", "customers"),
        ("paid", "customers"),
        ("store_id", "customers"),
        ("username", "customers"),
        ("filename", "customers"),
        ("product_name", "products"),
        ("cityname", "customers"),
        # Conditional fields need a table of individuals.
        ("address", "customer_orders"),
        ("address", "user_sessions"),
        ("name", "website"),
        ("", "customers"),
    ],
)
def test_other_names_are_not_marked(column, table):
    assert pii_mark(table, column) is None
