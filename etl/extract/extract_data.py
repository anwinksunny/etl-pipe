import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from etl import config
from etl.spark_session import get_spark, stop_spark


def main():
    spark = get_spark("BankingETL-Extract")

    customers = spark.read.option("header", True).csv(str(config.CUSTOMERS_CSV))
    accounts = spark.read.option("header", True).csv(str(config.ACCOUNTS_CSV))
    transactions = spark.read.option("header", True).csv(str(config.TRANSACTIONS_CSV))

    print("\n===== CUSTOMERS =====")
    customers.printSchema()
    print("Rows:", customers.count())

    print("\n===== ACCOUNTS =====")
    accounts.printSchema()
    print("Rows:", accounts.count())

    print("\n===== TRANSACTIONS =====")
    transactions.printSchema()
    print("Rows:", transactions.count())

    stop_spark()


if __name__ == "__main__":
    main()
