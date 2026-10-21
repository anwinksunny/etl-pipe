from pyspark.sql import SparkSession
from pyspark.sql.functions import col


def analyze_quarantine(quarantine):
    results = []

    reason_counts = (
        quarantine
        .groupBy("Quarantine_Reason")
        .count()
        .collect()
    )

    for row in reason_counts:
        reason = row["Quarantine_Reason"]
        count = row["count"]

        if reason == "Missing Amount":
            root_cause = "Transaction amount is missing."
            recommendation = "Impute the amount only when a trusted source exists; otherwise keep the record quarantined."
            repair_action = "REVIEW_MISSING_AMOUNT"

        elif reason == "Negative Amount":
            root_cause = "Transaction contains a negative amount."
            recommendation = "Validate the transaction type and correct the amount only when the original value can be verified."
            repair_action = "VALIDATE_AMOUNT"

        elif reason == "Invalid Account Reference":
            root_cause = "Transaction references an account that does not exist in the Accounts dataset."
            recommendation = "Reject the account reference or map it to a verified account."
            repair_action = "REVIEW_ACCOUNT_REFERENCE"

        elif reason == "Future Transaction Timestamp":
            root_cause = "Transaction timestamp is later than the current processing time."
            recommendation = "Verify the source timestamp and correct it only when a trusted timestamp is available."
            repair_action = "VALIDATE_TIMESTAMP"

        elif reason == "Missing Location":
            root_cause = "Transaction location is missing."
            recommendation = "Recover the location from a trusted source; otherwise retain the missing value."
            repair_action = "REVIEW_LOCATION"

        elif reason == "Duplicate Transaction ID":
            root_cause = "Multiple records contain the same Transaction_ID."
            recommendation = "Retain one verified transaction and quarantine duplicate records."
            repair_action = "REMOVE_DUPLICATE"

        else:
            root_cause = "Unknown data-quality issue."
            recommendation = "Review the record manually."
            repair_action = "MANUAL_REVIEW"

        results.append({
            "issue": reason,
            "affected_records": count,
            "root_cause": root_cause,
            "recommendation": recommendation,
            "repair_action": repair_action
        })

    return results


def main():
    spark = (
        SparkSession.builder
        .appName("BankingETL-AIAdvisor")
        .master("local[*]")
        .getOrCreate()
    )

    quarantine = spark.read.parquet(
        "data/quarantine/transactions"
    )

    results = analyze_quarantine(quarantine)

    print("\n===== AI ETL ADVISOR =====")

    for result in results:
        print("\nIssue:", result["issue"])
        print("Affected Records:", result["affected_records"])
        print("Root Cause:", result["root_cause"])
        print("Recommendation:", result["recommendation"])
        print("Repair Action:", result["repair_action"])

    spark.stop()


if __name__ == "__main__":
    main()