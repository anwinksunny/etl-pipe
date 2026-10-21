"""Explicit schemas for the raw extracts.

Declaring schemas (instead of inferring them) keeps the pipeline deterministic
across nodes. Every column is read as a string so that *type* problems surface
as quarantined records rather than as a crashed Spark job.
"""

from __future__ import annotations

from pyspark.sql.types import StringType, StructField, StructType

CUSTOMERS_SCHEMA = StructType(
    [
        StructField("Customer_ID", StringType(), True),
        StructField("Name", StringType(), True),
        StructField("City", StringType(), True),
        StructField("Phone_Number", StringType(), True),
    ]
)

ACCOUNTS_SCHEMA = StructType(
    [
        StructField("Account_Number", StringType(), True),
        StructField("Customer_ID", StringType(), True),
        StructField("Account_Type", StringType(), True),
        StructField("Date_Opened", StringType(), True),
    ]
)

TRANSACTIONS_SCHEMA = StructType(
    [
        StructField("Transaction_ID", StringType(), True),
        StructField("Account_Number", StringType(), True),
        StructField("Amount", StringType(), True),
        StructField("Timestamp", StringType(), True),
        StructField("Transaction_Type", StringType(), True),
        StructField("Status", StringType(), True),
        StructField("Beneficiary_Account", StringType(), True),
        StructField("Merchant_Category", StringType(), True),
        StructField("Device_ID", StringType(), True),
        StructField("Location_City", StringType(), True),
    ]
)

#: Date/timestamp formats accepted by the cleaning stage. The list makes the
#: pipeline tolerant of the "swapped date format" corruption called out in the
#: proposal while still quarantining genuinely unparseable values.
TIMESTAMP_FORMATS = (
    "yyyy-MM-dd HH:mm:ss",
    "yyyy-MM-dd'T'HH:mm:ss",
    "dd-MM-yyyy HH:mm:ss",
    "MM/dd/yyyy HH:mm:ss",
    "yyyy/MM/dd HH:mm:ss",
)

DATE_FORMATS = ("yyyy-MM-dd", "dd-MM-yyyy", "MM/dd/yyyy", "yyyy/MM/dd")
